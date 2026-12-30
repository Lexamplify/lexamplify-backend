"""
utils/citation_verifier.py
Deterministic citation-validity check — completely bypasses LLMs. Scaffolds
what a real citator scrape (SCC Online / Manupatra / Indian Kanoon "cited
by") would return, as a stable hash-bucketed mock: the SAME citation string
always yields the SAME status, with no network call and no model
inference, so it's reproducible in tests and instant in the UI.
"""
# WITHDRAWN 2026-12-30. This returned a sha256 bucket of the citation string
# as an authority's good-law status: "Green" (good law), "Yellow"
# (distinguished) or "Red" (overruled). It was never a check. Live on the
# production box it rated the nonsense string "asdfghjkl qwertyuiop" as Green
# and the real Hridaya Ranjan Prasad Verma v. State of Bihar as Red, and
# routes/library_routes.py persisted the result to case_vault.validity_status
# behind an endpoint named /verify-status.
#
# Telling an advocate that an overruled judgment is good law is worse than
# telling them nothing, so this now reports that the status is unknown. A real
# citator needs subsequent-history data (SCC Online, Manupatra, or India
# Kanoon's "cited by"), which is a licensing decision, not a coding one.

UNKNOWN = "Unknown"


def verify_citation_status(citation_string: str) -> str:
    """Good-law status is not implemented. Always returns "Unknown".

    The signature is kept so existing callers keep working; it deliberately no
    longer invents a verdict.
    """
    return UNKNOWN
