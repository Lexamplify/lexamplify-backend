"""
gunicorn.conf.py: read automatically by `gunicorn "app:create_app()"` when it starts in this folder (Render's start command needs no change).

Why this file exists: gunicorn's default worker handles one request at a time and is killed after 30 seconds without a
heartbeat. A single slow request (a live progress stream, a contract upload, an AI call that takes a minute) made the
arbiter kill the worker, and the contract analysis that was running in a background thread of that worker died with it:
the screen then waited for a result that could never come. Threaded workers keep their heartbeat while requests run, so
slow requests no longer take the whole server (and every running job) down with them.
"""
import os

# Worker class is env-selectable so the box can move the SSE/streaming endpoints
# onto an async worker (the real concurrency ceiling — see SCALE_READINESS.md)
# WITHOUT a code change, while keeping gthread as the safe default. 'gevent'
# needs `pip install gevent`; it serves thousands of long-lived connections per
# process instead of pinning one OS thread each. Default is unchanged.
worker_class = os.getenv("GUNICORN_WORKER_CLASS", "gthread")
workers = int(os.getenv("WEB_CONCURRENCY", "1"))     # one process: analysis jobs live inside it, and the free plan has little memory
threads = int(os.getenv("GUNICORN_THREADS", "6"))
# Only consulted by async workers (gevent/eventlet); ignored by gthread. Caps
# concurrent connections per worker so a flood of open SSE streams can't exhaust
# memory unbounded.
worker_connections = int(os.getenv("GUNICORN_WORKER_CONNECTIONS", "1000"))
timeout = int(os.getenv("GUNICORN_TIMEOUT", "120"))
graceful_timeout = int(os.getenv("GUNICORN_GRACEFUL_TIMEOUT", "30"))
keepalive = int(os.getenv("GUNICORN_KEEPALIVE", "5"))
accesslog = None


# ── gevent async-worker support (INERT unless GUNICORN_WORKER_CLASS=gevent) ───
# Everything below is a NO-OP when the default gthread worker is selected: the
# gevent/psycogreen imports live INSIDE the hook body, so with gthread nothing
# imports gevent at config-load time and the gthread path is byte-for-byte
# unchanged. See deploy/aws/GEVENT_ROLLOUT.md for the safety audit and the
# GO/NO-GO verdict BEFORE enabling this — in particular, gevent is NOT safe
# while the in-process contract-analysis threads run on this process.
def _async_worker_selected():
    """True only when an async (gevent) worker class is explicitly requested."""
    return worker_class.strip().lower() in ("gevent", "egg:gunicorn#gevent")


def post_fork(server, worker):
    """Runs in each worker right after fork, BEFORE the worker loads the WSGI
    app (so the patch precedes `import app`) — PROVIDED gunicorn is NOT started
    with --preload (with --preload the app is imported in the master before any
    fork, which is too late; do not combine --preload with the gevent worker).

    Two patches, applied ONLY for the gevent worker:
      1. gevent.monkey.patch_all() — cooperative sockets/threading/time.sleep so
         SSE streams and `requests`-based LLM calls yield instead of pinning a
         thread. (gunicorn's own GeventWorker also calls this; re-calling is
         idempotent and makes the psycopg patch's dependency explicit.)
      2. psycogreen.gevent.patch_psycopg() — WITHOUT this, every psycopg2 query
         blocks the entire event loop (all greenlets, all other requests) for
         the query's duration, silently destroying the concurrency gevent is
         meant to provide. This is mandatory, not optional, for this app.

    A missing dependency here is a hard, loud failure on purpose: running the
    gevent worker with blocking psycopg2 is a silent performance catastrophe, so
    fail fast instead of degrading quietly.
    """
    if not _async_worker_selected():
        return  # gthread (default): nothing imported, nothing patched.
    from gevent import monkey
    monkey.patch_all()
    from psycogreen.gevent import patch_psycopg
    patch_psycopg()
    try:
        server.log.info("gevent worker: monkey.patch_all + psycogreen applied (pid %s)", worker.pid)
    except Exception:
        pass
