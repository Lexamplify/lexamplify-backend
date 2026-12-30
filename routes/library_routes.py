"""
routes/library_routes.py
Blueprint: /api/library
  GET  /api/library/search                    — local hybrid (vector + BM25) search, zero LLM/cloud calls
  POST /api/library/<id>/verify-status         — deterministic (non-LLM) validity re-check

Intentionally NOT workspace-scoped. The firm's precedent library is
shared knowledge across every client — the same Supreme Court judgment
is relevant to Client A and Client B. See project_scoping_backlog.
  POST /api/library/<id>/generate-headnote     — dispatches the async Celery headnote job
  GET  /api/library/headnote/stream/<job_id>   — SSE progress for the headnote job
"""
import json
import os
import sqlite3
import time

from flask import Blueprint, request, jsonify, current_app, Response, stream_with_context
from flask_jwt_extended import get_jwt_identity

from utils.local_search import hybrid_search
from utils.citation_verifier import verify_citation_status

library_bp = Blueprint("library", __name__, url_prefix="/api/library")
DB_PATH = os.path.join("instance", "database.db")


def _get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _uid():
    try:
        return int(get_jwt_identity())
    except (TypeError, ValueError):
        return None


@library_bp.route("/search", methods=["GET", "OPTIONS"])
def search_library():
    if request.method == "OPTIONS":
        return jsonify({}), 200

    query = (request.args.get("query") or "").strip()
    if not query:
        return jsonify({"error": True, "message": "Query cannot be empty."}), 400

    conn = None
    try:
        conn = _get_db()
        rows = conn.execute(
            "SELECT id, case_id, title, content FROM case_vault WHERE user_id = ? ORDER BY created_at DESC LIMIT 500",
            (_uid(),)
        ).fetchall()
        candidates = [
            {"id": r["id"], "title": r["title"] or r["case_id"] or "", "content": r["content"] or ""}
            for r in rows
        ]
        results = hybrid_search(query, candidates, top_k=10)
        return jsonify({"status": "success", "results": results, "data": results}), 200
    except Exception as e:
        # Local search unavailable (e.g. embedding model failed to load)
        # degrades to an empty-but-labeled result, not a 500 — the Firm
        # Library table still renders, it just has nothing to show.
        print(f"[library_search] error: {e}")
        return jsonify({"status": "error", "message": "Local search unavailable.", "results": []}), 200
    finally:
        if conn:
            conn.close()


@library_bp.route("/<int:doc_id>/verify-status", methods=["POST"])
def verify_status(doc_id):
    conn = None
    try:
        conn = _get_db()
        row = conn.execute("SELECT id, title, case_id FROM case_vault WHERE id = ? AND user_id = ?", (doc_id, _uid())).fetchone()
        if not row:
            return jsonify({"error": True, "message": "Document not found."}), 404

        citation_string = row["title"] or row["case_id"] or ""
        # verify_citation_status no longer invents a verdict; it reports
        # "Unknown" because no citator is wired up. Persisting that is the
        # point - it replaces a hash-derived "Green"/"Red" an advocate could
        # have relied on in court.
        status = verify_citation_status(citation_string)

        conn.execute("UPDATE case_vault SET validity_status = ? WHERE id = ? AND user_id = ?", (status, doc_id, _uid()))
        conn.commit()
        return jsonify({
            "id": doc_id,
            "validity_status": status,
            "good_law_checked": False,
            "message": "Subsequent history is not available in LexAmplify yet, so whether this "
                       "authority is still good law has not been checked. Confirm it on SCC "
                       "Online, Manupatra or India Kanoon before relying on it.",
        }), 200
    except Exception as e:
        print(f"[verify_status] {e}")
        return jsonify({"error": True, "message": "The check could not be completed. Please try again.", "code": "INTERNAL_ERROR"}), 500
    finally:
        if conn:
            conn.close()


def _worker_reachable():
    """The headnote job needs the Celery worker (Redis). Without this check the request waits for the broker to answer,
    which can take minutes, so the advocate sees a spinner and then a timeout."""
    import os
    import socket
    from urllib.parse import urlparse
    url = os.getenv("CELERY_BROKER_URL") or os.getenv("REDIS_URL") or current_app.config.get("CELERY_BROKER_URL") or "redis://localhost:6379/0"
    parsed = urlparse(url)
    try:
        with socket.create_connection((parsed.hostname or "localhost", parsed.port or 6379), timeout=0.5):
            return True
    except OSError:
        return False


@library_bp.route("/<int:doc_id>/generate-headnote", methods=["POST"])
def generate_headnote(doc_id):
    conn = _get_db()
    try:
        mine = conn.execute("SELECT 1 FROM case_vault WHERE id = ? AND user_id = ?", (doc_id, _uid())).fetchone()
    finally:
        conn.close()
    if not mine:
        return jsonify({"error": True, "message": "Document not found.", "code": "NOT_FOUND"}), 404
    if not _worker_reachable():
        return jsonify({"error": True, "code": "WORKER_OFFLINE",
                        "message": "Summaries are not available right now because the background service is not running. Please try again later."}), 503
    try:
        from tasks.library_tasks import generate_headnote_task
        task = generate_headnote_task.delay(doc_id)
        # Record ownership so /headnote/stream/<job_id> can reject another user's
        # task id (the result is the generated headnote text). This write is NOT
        # best-effort: the stream gate is fail-closed (no ownership record -> 404),
        # so if we can't record ownership we must NOT hand back a job_id the owner
        # would then be unable to stream. Fail loud instead; the client retries.
        try:
            from utils.job_store import save_local_job
            _recorded = bool(save_local_job(task.id, {"job_id": task.id, "user_id": _uid(), "kind": "headnote"}))
        except Exception as _se:
            print(f"[generate_headnote] ownership record failed: {_se}")
            _recorded = False
        if not _recorded:
            return jsonify({"error": True, "code": "JOB_DISPATCH_ERROR",
                            "message": "The summary could not be started. Please try again."}), 503
        return jsonify({"job_id": task.id, "status_url": f"/api/library/headnote/stream/{task.id}"}), 202
    except Exception as e:
        print(f"[generate_headnote] Failed to dispatch Celery task: {e}")
        return jsonify({"error": True, "message": "The summary could not be started. Please try again later.", "code": "JOB_DISPATCH_ERROR"}), 503


@library_bp.route("/headnote/stream/<job_id>", methods=["GET"])
def stream_headnote_job(job_id):
    """Same polling-SSE shape as /api/contract/stream/<job_id> — kept as a
    direct sibling rather than a shared abstraction so this endpoint can't
    be destabilized by a future change aimed at the contract-analysis job
    stream, or vice versa."""
    from celery.result import AsyncResult

    # Ownership gate (FAIL CLOSED), checked BEFORE anything else so it never
    # leaks existence via a 503 timing difference: a headnote job's result is
    # streamed only to the user who dispatched it. A task id with no ownership
    # record on file (guessed, or from before this gate) is denied.
    from utils.job_store import get_local_job
    _rec = get_local_job(job_id)
    _me = _uid()
    if not _rec or _rec.get("user_id") is None or _me is None or int(_rec["user_id"]) != _me:
        return jsonify({"error": True, "code": "NOT_FOUND", "message": "Summary not found."}), 404

    celery_app = current_app.extensions.get("celery")
    if celery_app is None or not _worker_reachable():
        return jsonify({"error": True, "code": "WORKER_OFFLINE", "message": "Summaries are not available right now. Please try again later."}), 503
    app_ctx = current_app._get_current_object()

    def event_stream():
        with app_ctx.app_context():
            result = AsyncResult(job_id, app=celery_app)
            last_payload = None
            while True:
                if result.state == 'PROGRESS':
                    meta = result.info if isinstance(result.info, dict) else {}
                    payload = {
                        "state": "PROGRESS",
                        "status": meta.get("status", "Working..."),
                        "progress": meta.get("progress", 0),
                    }
                elif result.state == 'PENDING':
                    payload = {"state": "PENDING", "status": "Queued...", "progress": 0}
                elif result.state == 'SUCCESS':
                    payload = {"state": "SUCCESS", "status": "Complete", "progress": 100, "result": result.result}
                elif result.state == 'FAILURE':
                    payload = {"state": "FAILURE", "status": "Headnote generation failed.", "error": "The summary could not be completed. Please try again."}
                else:
                    payload = {"state": result.state, "status": result.state, "progress": 0}

                if payload != last_payload:
                    yield f"data: {json.dumps(payload)}\n\n"
                    last_payload = payload

                if result.ready():
                    break
                time.sleep(0.6)

    return Response(
        stream_with_context(event_stream()),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )
