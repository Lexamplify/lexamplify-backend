# LexAmplify — gevent async-worker rollout & safety audit

This document answers one question honestly: **can LexAmplify safely run the
gevent async worker today to lift the SSE/streaming concurrency ceiling?**

Short answer: **NO-GO today** on any process that also runs the in-process
contract-analysis threads (which includes the live shared box). The mechanism
to flip it is built, pinned, and **inert by default** — but enabling it now
would make concurrency *worse*, not better. The exact blocker is in §3.

This complements `SCALE_READINESS.md` §3 step 2 ("get SSE off the sync
workers"). gevent is the right tool for that step, but only *after* step 3
(push all heavy work to Celery) is actually done.

---

## 1. Why gevent was considered

Today's model (`gunicorn.conf.py`): **1 process × 6 gthread threads**. Every
open Server-Sent-Events stream (notification bell, `/api/contract/stream/<id>`)
**pins one of those 6 OS threads for its whole lifetime** — it loops, sleeps
0.5s, polls job state, yields a frame, repeats. ~6 users with the app open =
all threads consumed = server wedged. That is the true ceiling (SCALE_READINESS
§1, blocker #1).

gevent replaces OS threads with **greenlets** (cooperative, userspace). A
sleeping/polling SSE stream costs a few KB of greenlet stack instead of a whole
OS thread, so one gevent worker can hold **thousands** of idle streams. That is
exactly the win we want for SSE.

The catch: greenlets are **cooperative**. They only switch at yield points
(patched I/O, `gevent.sleep`). Any greenlet that does CPU-bound work without
yielding **blocks the entire worker process** — every other stream and request
freezes until it returns. There is no GIL time-slicing or OS preemption to save
you, unlike the current gthread model.

---

## 2. Per-dependency audit

Driver / mechanism confirmed by reading the source in this repo.

| Component | Used in request path? | gevent-safe? | Mitigation needed |
|---|---|---|---|
| **SSE loops** `routes/contract_routes.py` `stream_job` (local + Celery branches); any notification stream | Yes — the whole point | **Safe & improved.** Both loops are pure `while True: poll; yield; time.sleep(0.5/0.6)`. `time.sleep` is patched to `gevent.sleep` → yields. Streams stop pinning threads. | None. This is the intended win. |
| **psycopg2** (`utils/pg_compat.py` shim **and** SQLAlchemy — both use psycopg2; confirmed sole driver, `psycopg2-binary` in requirements) | Yes — nearly every request | **UNSAFE by default.** Plain psycopg2 is a C extension that blocks the OS thread inside `recv()`; under gevent that blocks *all* greenlets for the query's duration. | **Mandatory:** `psycogreen.gevent.patch_psycopg()`. Installed + wired in `post_fork` (gevent-only). |
| **`requests`** (`utils/llm_client.py`, `utils/ai_helper.py`, Kanoon/ZenRows fetches in `tasks/contract_tasks.py`) | Yes — all LLM + web calls | **Safe after `monkey.patch_all()`** — `requests` → urllib3 → stdlib `socket`, which gevent patches. Network waits yield cooperatively. | `monkey.patch_all()` (applied). |
| **`redis`** (redis-py; `utils/scale_cache.py`, limiter, Celery broker probe) | Yes | **Safe after patch** — socket-based, patched. Short socket timeouts (0.25s) already set. | `monkey.patch_all()`. |
| **`time.sleep`** (SSE loops, `llm_client` retry backoff, task heartbeats) | Yes | **Safe** — patched to `gevent.sleep`, yields. | `monkey.patch_all()`. |
| **file I/O** (`utils/job_store` JSON reads/writes; upload buffers) | Yes | **Partially blocking.** gevent does *not* make local-disk reads non-blocking. Small JSON files → sub-ms, acceptable. | None (accept); avoid large synchronous disk reads on the loop. |
| **`subprocess`** (`utils/dms_bundle.py`, `utils/docx_preview.py` — LibreOffice docx→pdf, 60–150s timeouts) | Yes (doc bundle / preview) | `subprocess` is patched so *waiting* on the child yields, but the LibreOffice conversion is heavy external CPU work. Running it on the web worker is already questionable and stays so under gevent. | Push to Celery (same as analysis). |
| **In-process analysis** `ThreadPoolExecutor` + `threading.Thread` (`contract_routes.py`, `tasks/contract_tasks.py`) | **Yes — default for `/analyze-file`; fallback for `/analyze`** | **THE BLOCKER — see §3.** | Must move entirely to Celery before gevent is safe. |

---

## 3. The blocker: in-process analysis threads (THE verdict driver)

**Does `monkey.patch_all()` break the background analysis threads?**

Not by crashing — this is the subtle part. Under `monkey.patch_all()`,
`threading.Thread` and `concurrent.futures.ThreadPoolExecutor` are patched so
their "threads" become **greenlets** on the single gevent OS thread. The
threading primitives the task relies on (`Event`, `wait(...)`,
`future.result(timeout=...)` in `tasks/contract_tasks.py`) are patched and keep
working. So the code *runs*.

The problem is **what that execution does to everyone else**:

1. **`/api/contract/analyze-file` always runs the analysis in-process** (it
   spawns `threading.Thread(target=_run)` directly — it never uses Celery).
   `/analyze` uses Celery only when a worker answers, and **falls back to the
   same in-process thread** otherwise. On the live single-process box, contract
   analysis is therefore running **inside the web process right now**.

2. That work is heavily **CPU-bound and does not yield**:
   - OCR of scanned PDFs (RapidOCR / indra-ocr) — "saturates every CPU core"
     per the code's own comment; tens of seconds to minutes.
   - `fitz` / `pdfplumber` text extraction, `_pdf_is_scanned` probe.
   - `_get_squashed` over a 1M-char document, `locate_quote`, overlap dedup,
     `difflib` diffs, regex grounding, JSON parsing of every chunk.

   Under gevent, a CPU-bound greenlet holds the single OS thread until it
   finishes or hits a patched I/O call. The LLM calls (`requests`) *do* yield,
   so the parallel-chunk fan-out still overlaps its network waits — but every
   OCR page, every squash, every diff pass runs with **no yield point**, so it
   **freezes every SSE stream and every other HTTP request in the process** for
   its entire duration.

**Net effect of flipping gevent today:** today's gthread model gives the
analysis its own OS thread, and the GIL time-slices it against the request
threads, so SSE bells and progress streams for *other* users keep getting CPU.
A single gevent worker removes that — one scanned-PDF OCR would **stall the
whole box** (every other user's streams and requests) until it completes.
That is strictly worse than today. The current `_OCR_GATE` semaphore, which
assumes real threads, does not help: it serializes OCR but the serialized OCR
still monopolizes the one event-loop thread.

### Verdict

| Scenario | Verdict |
|---|---|
| Flip `GUNICORN_WORKER_CLASS=gevent` on the **current process** (web + in-process analysis + doc-gen) | **NO-GO.** CPU-bound OCR/extraction/grounding/LibreOffice on the greenlet loop would freeze all concurrent streams and requests. Worse than gthread. |
| gevent on a web tier that does **only** fast request/response + SSE relay, with **all** heavy work on Celery | **GO**, and it is the correct fix for the SSE ceiling — *provided* `psycogreen` is applied and `monkey.patch_all()` precedes app import (both wired here). |

### What must be true before the GO case holds

1. **No contract analysis runs in-process on the web tier.** Progress:
   - **`/analyze` (text) — DONE, flag-gated.** Setting **`ANALYSIS_REQUIRE_CELERY=1`**
     removes the in-process fallback: with no Celery worker answering, the route
     returns `503 WORKER_UNAVAILABLE` (document saved; user retries) instead of
     running the CPU-bound pipeline on the web process. Default OFF = unchanged.
     See `routes/contract_routes.py::_analysis_requires_celery`.
   - **`/analyze-file` (upload) — DONE, flag-gated.** The extract→analyze→persist
     body is factored into `routes.contract_routes._run_analyze_file_pipeline`
     and now runs in a Celery task (`tasks.contract_tasks.analyze_file_task`):
     the web tier stages the uploaded bytes to a shared file (bytes never cross
     the broker — only small metadata as args), dispatches with the same
     broker-socket + worker-alive probe `/analyze` uses, and the worker runs OCR
     + analysis, streams progress through `utils.job_store.update_job`, and
     persists worker-side via `_save_contract_analysis` (given an explicit
     `workspace_id` since the worker has no request context) under the
     `celery_app.FlaskTask` app context. With **`ANALYSIS_REQUIRE_CELERY=1`** and
     no worker it fails soft (`503 WORKER_UNAVAILABLE`); without the flag it still
     falls back to the in-process thread (unchanged default). Remaining box-side:
     ensure the worker has the OCR deps and validate on the real box.
2. **Doc generation** (`dms_bundle`/`docx_preview` LibreOffice) runs the heavy
   work in an **external `soffice` process**; under gevent the `subprocess` wait
   yields, so it does not block the event loop (unlike in-process OCR). Lower
   priority than (1).
3. Then `psycogreen` (mandatory) and `monkey.patch_all()` — already built into
   `gunicorn.conf.py`.

With `ANALYSIS_REQUIRE_CELERY=1` **and** a guaranteed-up Celery worker, both
`/analyze` and `/analyze-file` are gevent-safe: all contract OCR/analysis now
runs on the worker, so no CPU-bound work remains on the web tier (item 1
complete). The remaining gate is operational, not code: a worker with the OCR
deps, validated on the real box. The mechanism is shipped inert so the box can
flip the moment that is confirmed. Prove the win with the `streams` scenario in
`deploy/aws/loadtest/loadtest.js`.

---

## 4. What shipped here (inert by default)

- `requirements.txt`: pinned `gevent==24.11.1`, `psycogreen==1.0.2`. Installed
  but never imported unless the gevent worker is selected.
- `gunicorn.conf.py`: a `post_fork` hook that, **only when
  `GUNICORN_WORKER_CLASS=gevent`**, runs `gevent.monkey.patch_all()` then
  `psycogreen.gevent.patch_psycopg()`. With the default `gthread` the hook
  returns immediately and **nothing imports gevent** — the gthread path is
  byte-for-byte unchanged.

`post_fork` runs in each worker *before* it imports the WSGI app, so the patch
precedes `import app` — **as long as gunicorn is not started with `--preload`**
(with `--preload` the app is imported in the master before any fork, which is
too late; see §6).

---

## 5. How to enable (after the §3 prerequisites are met)

```bash
# /etc/lexamplify/backend.env
GUNICORN_WORKER_CLASS=gevent
GUNICORN_WORKER_CONNECTIONS=1000      # max concurrent connections/streams per worker
# Do NOT add --preload to ExecStart.
```

```bash
sudo systemctl restart lexamplify-backend
journalctl -u lexamplify-backend -f   # expect: "gevent worker: monkey.patch_all + psycopg green applied"
```

Verify psycopg is actually cooperating (not silently blocking):

```python
import psycopg2.extensions
assert psycopg2.extensions.get_wait_callback() is not None  # psycogreen is active
```

## 6. Rollback (instant, no code change)

```bash
# remove or set back in backend.env:
GUNICORN_WORKER_CLASS=gthread     # (or just delete the line — gthread is the default)
sudo systemctl restart lexamplify-backend
```

The hook is a pure function of the env var: unset it and the worker is plain
gthread again with nothing patched. No deploy, no revert, no rebuild needed.

### Caveats to keep in mind
- **Never combine the gevent worker with `--preload`** (patch would land after
  app import).
- With `WEB_CONCURRENCY` > 1, each gevent worker is still a single OS thread —
  a CPU-bound greenlet freezes only *its* worker, but the whole point is that
  the web tier should have no CPU-bound greenlets left (see §3).
- `worker_connections` is the real backpressure knob under gevent; size it
  against RAM.
