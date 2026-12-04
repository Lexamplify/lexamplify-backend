"""A signed-in user must not read another user's background-job result by its
job id. This covers the contract-analysis endpoints (/api/contract/stream and
/analysis-status) and the library headnote stream — all of which take an opaque
job id (a `local_*` id or a Celery task UUID), so the cross-tenant walk (which
probes integer ids 1..6) never reaches them.

Pins the FAIL-CLOSED behaviour added in the P0 hardening: a job id whose
ownership record is missing or owner-less is denied (404), not leaked, and a
job owned by user A returns 404 to user B.
"""
import base64
import json
import time
import uuid

import pytest

from tests.helpers_app import make_app, register


def _uid_of(signed):
    """Read the user id from the JWT access-token cookie (claim 'sub'), so the
    test does not depend on any /me endpoint's response shape."""
    ck = signed.c.get_cookie("access_token_cookie")
    assert ck, "no access_token_cookie after register — register should sign the user in"
    payload = ck.value.split(".")[1]
    payload += "=" * (-len(payload) % 4)
    claims = json.loads(base64.urlsafe_b64decode(payload))
    return int(claims.get("sub", claims.get("identity")))


@pytest.fixture()
def world(tmp_path, monkeypatch):
    # Make the Celery branches of the contract endpoints reachable so their
    # ownership gate is actually exercised. The deny path returns at the gate,
    # so no Redis is contacted (the URL need not point at a live server).
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")
    app = make_app(tmp_path, monkeypatch)
    a = register(app, "owner@example.com")
    b = register(app, "intruder@example.com")
    assert _uid_of(a) != _uid_of(b)
    return app, a, b


def _seed_job(job_id, owner_id, **extra):
    from utils.job_store import save_local_job
    data = {"job_id": job_id, "user_id": owner_id}
    data.update(extra)
    assert save_local_job(job_id, data), "could not seed job store"


def test_contract_celery_job_is_not_readable_by_another_user(world):
    app, a, b = world
    jid = "celery-" + uuid.uuid4().hex          # no local_ prefix → Celery branch
    _seed_job(jid, _uid_of(a), status="processing", celery=True)
    for path in (f"/api/contract/analysis-status/{jid}",
                 f"/api/contract/stream/{jid}"):
        r = b.get(path)
        assert r.status_code == 404, (path, r.status_code, r.get_data(as_text=True)[:200])


def test_contract_unknown_celery_job_fails_closed(world):
    app, a, b = world
    # No ownership record exists → must be denied even to a signed-in user.
    # (This is the _not_my_job(None) fail-open that _owns_tracked_job closes.)
    jid = "ghost-" + uuid.uuid4().hex
    for path in (f"/api/contract/analysis-status/{jid}",
                 f"/api/contract/stream/{jid}"):
        r = a.get(path)
        assert r.status_code == 404, (path, r.status_code)


def test_contract_local_job_is_not_readable_by_another_user(world):
    app, a, b = world
    jid = "local_" + uuid.uuid4().hex
    now = time.time()
    _seed_job(jid, _uid_of(a), status="processing", progress=50,
              created_at=now, updated_at=now, worker_pid=-1)
    for path in (f"/api/contract/analysis-status/{jid}",
                 f"/api/contract/stream/{jid}"):
        r = b.get(path)
        assert r.status_code == 404, (path, r.status_code, r.get_data(as_text=True)[:200])


def test_library_headnote_stream_is_not_readable_by_another_user(world):
    app, a, b = world
    jid = "headnote-" + uuid.uuid4().hex
    _seed_job(jid, _uid_of(a), kind="headnote")
    # B is denied — the ownership gate runs before the worker-reachable check.
    r = b.get(f"/api/library/headnote/stream/{jid}")
    assert r.status_code == 404, (r.status_code, r.get_data(as_text=True)[:200])
    # An unknown id is also denied (fail closed), not surfaced as a 503/200.
    r2 = a.get(f"/api/library/headnote/stream/no-such-{uuid.uuid4().hex}")
    assert r2.status_code == 404, r2.status_code
