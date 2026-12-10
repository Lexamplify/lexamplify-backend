"""
celery_app.py
Strict Flask Application Factory integration (per Flask's official Celery
guide): FlaskTask wraps every task execution in app.app_context() so tasks
can use current_app, the DB, extensions, etc. exactly like a request would.
"""
import os

from celery import Celery, Task
from celery.signals import worker_process_init


@worker_process_init.connect
def _reset_db_pool_after_fork(**_kwargs):
    """Fork safety for the shared Postgres pool.

    Each Celery prefork worker must rebuild its OWN DB connections — a connection
    opened by the master and inherited across the fork corrupts the shared SSL
    stream ("decryption failed or bad record mac") and intermittently fails DB
    reads/writes (ai_events metering, contract job-ownership checks, etc.).
    utils.pg_compat already registers os.register_at_fork; this makes the Celery
    path explicit and independent of register_at_fork support.
    """
    try:
        from utils import pg_compat
        pg_compat.reset_pool()
    except Exception:
        pass


def celery_init_app(app):
    _hard_limit = int(os.getenv("ANALYSIS_HARD_LIMIT_SECONDS", "1200"))
    class FlaskTask(Task):
        def __call__(self, *args, **kwargs):
            with app.app_context():
                return self.run(*args, **kwargs)

        def on_failure(self, exc, task_id, args, kwargs, einfo):
            # Dead-letter a terminally-failed task so it isn't lost silently.
            # METADATA ONLY — never pass args/kwargs (they carry contract text).
            try:
                from utils import dead_letter
                dead_letter.record(task_name=self.name, task_id=task_id, exc=exc)
            except Exception:
                pass
            return super().on_failure(exc, task_id, args, kwargs, einfo)

    celery_app = Celery(app.name, task_cls=FlaskTask)
    celery_app.config_from_object(dict(
        broker_url=app.config["CELERY_BROKER_URL"],
        result_backend=app.config["CELERY_RESULT_BACKEND"],
        task_ignore_result=False,
        result_expires=3600,
        task_track_started=True,
        broker_connection_retry_on_startup=True,
        # ── Durability: survive a worker restart (deploy / OOM / crash) ──
        # Without this, Celery acks a task the moment a worker PICKS it up, so
        # a restart mid-analysis loses the job silently (the exact P0 risk:
        # "contract jobs lost on restart"). acks_late defers the ack until the
        # task finishes, and reject_on_worker_lost re-queues a task whose worker
        # process died — so an in-flight analysis resumes on the next worker
        # instead of vanishing. A task that merely FAILS or hits its time limit
        # is acked normally (no poison redelivery loop).
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        # One task at a time per worker process: with acks_late this avoids a
        # worker hoarding prefetched tasks it would drop on restart, and suits
        # the CPU-bound OCR/LLM work (one heavy job already saturates the cores).
        worker_prefetch_multiplier=1,
        # Redis broker: how long an unacked (in-flight) task may run before the
        # broker assumes the worker is gone and redelivers it. Must exceed the
        # longest legitimate analysis (ANALYSIS_HARD_LIMIT_SECONDS defaults to
        # 1200s) so a slow-but-alive job is never double-dispatched.
        broker_transport_options={"visibility_timeout": 3600},
        # Hard-bound a runaway task so a stuck job fails cleanly instead of
        # pinning a worker forever. Soft limit lets the task clean up first.
        task_soft_time_limit=_hard_limit,
        task_time_limit=_hard_limit + 120,
    ))
    celery_app.set_default()
    app.extensions["celery"] = celery_app
    return celery_app
