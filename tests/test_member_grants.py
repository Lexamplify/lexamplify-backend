"""Org-portal grant endpoints (routes/lpms_core.py) + end-to-end widening.

Exercises the HTTP surface a Senior Advocate uses to hand a teammate granular,
per-resource access, and proves the grant actually widens can_access for a
resource the teammate's ROLE cannot reach (a restricted/confidential case).

Safety assertions that must hold:
  * only manage_team (senior/owner) may grant — a junior is refused;
  * a grant can only name a resource in the caller's own firm — a foreign
    case id is a 404, never a cross-firm leak;
  * revoke actually closes the widened access.
Uses the shared `firm` fixture (Asha senior, Ravi junior, …).
"""
from utils.access import can_access, LPMS_CASE, VIEW, EDIT, DELETE


def _wire(firm):
    # Prod (app.py) sets this extension; the mini test harness does not, so
    # utils.access / utils.resource_grants would otherwise fall back to
    # instance/database.db. Point them at the harness DB (where ensure_schema
    # created resource_grants) so both the endpoints and can_access agree.
    firm.app.extensions["lpms_db_path"] = firm.db_path


def _mk_restricted_case(asha):
    # Senior creates a confidential case assigned to herself → a junior has no
    # role path to it (lpms_case_role denies), isolating the grant as the sole
    # way in.
    return asha.ok(asha.post("/cases", {"case_no": "CS 99/2026", "court": "Saket District Court",
                                        "title": "Confidential v. Matter", "case_type": "Civil",
                                        "restricted": True}), 201)["case"]


def _uid_of(asha, member_id):
    members = asha.ok(asha.get("/members"))["members"]
    return next(m["user_id"] for m in members if m["id"] == member_id)


def test_senior_grants_view_and_it_widens_access(firm):
    _wire(firm)
    asha, ravi = firm.team["asha"], firm.team["ravi"]
    case = _mk_restricted_case(asha)
    cid, ravi_uid = case["id"], _uid_of(asha, ravi.member_id)

    # Precondition: Ravi's role cannot see a restricted case he doesn't lead.
    with firm.app.app_context():
        assert can_access(ravi_uid, LPMS_CASE, cid, VIEW) is False

    # Asha grants Ravi a view-grant on that one case.
    g = asha.ok(asha.post(f"/members/{ravi.member_id}/grants",
                          {"resource_type": "lpms_case", "resource_id": cid, "level": "view"}), 201)
    assert g["grant"]["level"] == "view" and g["grant"]["resource_title"] == "Confidential v. Matter"

    with firm.app.app_context():
        assert can_access(ravi_uid, LPMS_CASE, cid, VIEW) is True      # widened
        assert can_access(ravi_uid, LPMS_CASE, cid, EDIT) is False     # view-grant ≠ edit
        assert can_access(ravi_uid, LPMS_CASE, cid, DELETE) is False   # never grantable

    # It shows up in the member's grant list with a human title.
    listed = asha.ok(asha.get(f"/members/{ravi.member_id}/grants"))["grants"]
    assert any(x["resource_type"] == "lpms_case" and str(x["resource_id"]) == str(cid)
               and x["resource_title"] == "Confidential v. Matter" for x in listed)

    # Revoke closes it again (DELETE carries a JSON body through the harness).
    r = asha.ok(asha._req("delete", f"/members/{ravi.member_id}/grants",
                          json={"resource_type": "lpms_case", "resource_id": cid}), 200)
    assert r["removed"] is True
    with firm.app.app_context():
        assert can_access(ravi_uid, LPMS_CASE, cid, VIEW) is False


def test_edit_grant_confers_edit(firm):
    _wire(firm)
    asha, ravi = firm.team["asha"], firm.team["ravi"]
    case = _mk_restricted_case(asha)
    cid, ravi_uid = case["id"], _uid_of(asha, ravi.member_id)
    asha.ok(asha.post(f"/members/{ravi.member_id}/grants",
                      {"resource_type": "lpms_case", "resource_id": cid, "level": "edit"}), 201)
    with firm.app.app_context():
        assert can_access(ravi_uid, LPMS_CASE, cid, VIEW) is True
        assert can_access(ravi_uid, LPMS_CASE, cid, EDIT) is True
        assert can_access(ravi_uid, LPMS_CASE, cid, DELETE) is False


def test_junior_cannot_grant(firm):
    _wire(firm)
    asha, ravi, kiran = firm.team["asha"], firm.team["ravi"], firm.team["kiran"]
    case = _mk_restricted_case(asha)
    r = ravi.post(f"/members/{kiran.member_id}/grants",
                  {"resource_type": "lpms_case", "resource_id": case["id"], "level": "view"})
    assert r.status_code == 403 and r.get_json()["code"] == "FORBIDDEN"


def test_bad_level_rejected(firm):
    _wire(firm)
    asha, ravi = firm.team["asha"], firm.team["ravi"]
    case = _mk_restricted_case(asha)
    r = asha.post(f"/members/{ravi.member_id}/grants",
                  {"resource_type": "lpms_case", "resource_id": case["id"], "level": "admin"})
    assert r.status_code == 400 and r.get_json()["code"] == "BAD_LEVEL"


def test_cross_firm_resource_rejected(firm, practice):
    """Asha (firm 1) cannot grant on a case that belongs to another practice —
    the write-side firm-ownership check 404s it, so grants never cross firms."""
    _wire(firm)
    asha, ravi = firm.team["asha"], firm.team["ravi"]
    # Build a separate firm with its own case.
    bela = practice.person("Bela Sen", "bela@example.com")
    bela.ok(bela.post("/firm", {"name": "Sen Chambers"}), 201)
    foreign = bela.ok(bela.post("/cases", {"case_no": "CS 1/2026", "court": "X", "title": "Foreign", "case_type": "Civil"}), 201)["case"]
    r = asha.post(f"/members/{ravi.member_id}/grants",
                  {"resource_type": "lpms_case", "resource_id": foreign["id"], "level": "view"})
    assert r.status_code == 404
