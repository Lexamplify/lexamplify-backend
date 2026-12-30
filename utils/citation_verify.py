"""
utils/citation_verify.py
Two-step citation verifier for the Virtual Courtroom.

The anti-hallucination rule for legal AI is simple: a case citation MUST be
grounded in a real public source before it leaves our system. We do that with
two independent lookups and only trust a citation when BOTH agree on the parties.

  Step A: India Kanoon            — the Indian-law database
  Step B: DuckDuckGo web search   — the open web
  (both are free, no key required)

Verdict matrix:
  kanoon_match AND web_match           -> VERIFIED   (safe to cite)
  kanoon_match OR  web_match           -> PARTIAL    (one source confirms)
  hits returned but no party match     -> UNVERIFIED (likely hallucinated)
  no hits anywhere                     -> NOT_FOUND  (very likely hallucinated)

Each verdict comes with a `source_url` the lawyer can click to read the actual
judgment. If no reliable source is found, the citation should be stripped from
the drafter's output rather than shown with a URL that might be wrong.
"""
from __future__ import annotations

import re
from typing import Any

# ── Citation extraction ────────────────────────────────────────────────────
# Matches  "<X> v. <Y>" or "<X> vs. <Y>" with an optional reporter string.
# A party name is a sequence of capitalized tokens, optionally joined by the
# small connectors legal citations use ("of", "the", "and", "&"). This greedy
# match stops at punctuation (comma, newline, ".") so a cite doesn't swallow
# the next sentence.
# A reporter abbreviation is not part of a party's name. Without this guard the
# greedy party match swallows it: "Sharma v. Gupta AIR 1975 SC 1331" extracted as
# "Sharma v. Gupta AIR", which both shows the advocate a truncated cite and hides
# the reporter reference from reporter_tuple, so the corroboration check below
# could never run on an AIR citation - one of the commonest Indian forms.
_REP_GUARD = r"(?!(?:AIR|SCC|SCR|SCW|A\.I\.R)\b)"
_PARTY = (
    rf"(?:{_REP_GUARD}[A-Z][A-Za-z.&\-]+)"
    rf"(?:\s+(?:{_REP_GUARD}[A-Z][A-Za-z.&\-]+|of|the|and|&))*"
)
# The reporter tail comes in two orders and both must be matched:
#   (2000) 4 SCC 168   - (year) volume REPORTER page
#   AIR 1975 SC 1331   - REPORTER year court page
_TAIL_YEAR_FIRST = (
    r"\s*,?\s*(?:Supp\s+)?\(?\d{4}\)?(?:\s+Supp)?\s*(?:\(\d+\))?\s*\d*\s*"
    r"(?:AIR|SCC|SCR|SCW|Cri\.?\s?LJ|Bom|Del|Mad|Cal|Ker)\s*[0-9 ]*"
)
_TAIL_REP_FIRST = (
    r"\s*,?\s*(?:A\.?\s?I\.?\s?R\.?|SCC\s+OnLine|Cri\.?\s?L\.?J\.?)"
    r"\s+\d{4}(?:\s+[A-Z][A-Za-z]{1,4})?(?:\s+\d{1,5})?"
)
_CITE_RE = re.compile(
    rf"({_PARTY})"
    r"\s+v(?:\.|s\.?|ersus)?\s+"
    rf"({_PARTY})"
    rf"(?:{_TAIL_REP_FIRST}|{_TAIL_YEAR_FIRST})?",
    re.MULTILINE,
)


def extract_citations(text: str, limit: int = 10) -> list[str]:
    """Extract unique 'X v. Y' citation strings from text (longest first)."""
    seen: set[str] = set()
    out: list[str] = []
    for m in _CITE_RE.finditer(text or ""):
        cite = m.group(0).strip().rstrip(",;.")
        key = re.sub(r"\s+", " ", cite.lower())
        if key in seen or len(cite) < 10:
            continue
        seen.add(key)
        out.append(cite)
        if len(out) >= limit:
            break
    return out


def _party_tokens(cite: str) -> list[str]:
    """Return the two party names as lowercase strings for match-checking."""
    parts = re.split(r"\s+v(?:\.|s\.?|ersus)?\s+", cite, maxsplit=1)
    parts = [p.strip().lower() for p in parts]
    # Strip trailing reporter clause from the second party ("Bihar (2000) 4 SCC 168" -> "bihar").
    if len(parts) == 2:
        parts[1] = re.split(r"\s*(?:\(|\d{4}|AIR|SCC|SCR)", parts[1], maxsplit=1)[0].strip()
    return [p for p in parts if len(p) >= 3][:2]


def _title_matches(parties: list[str], title: str) -> bool:
    """A hit counts as a match when the title/snippet contains a strong signal
    of BOTH parties: either the full party string, or a 4+ character distinctive
    token from each party. Lets 'Hridaya Rangan Pd. Verma vs State of Bihar'
    match 'Hridaya Ranjan Prasad Verma v. State of Bihar'."""
    if not parties:
        return False
    t = (title or "").lower()
    hits = 0
    for p in parties:
        if p in t:
            hits += 1
            continue
        # Distinctive multi-char tokens (surname / state / party name) — need at least one
        tokens = [w for w in re.split(r"\W+", p) if len(w) >= 4 and w not in {"state", "union", "india", "govt", "others", "versus", "and"}]
        if any(w in t for w in tokens):
            hits += 1
    return hits >= min(2, len(parties))


# ── Reporter tuple ─────────────────────────────────────────────────────────
# Party names are the part a language model gets right; the year, volume,
# reporter and page are the part it invents. _party_tokens strips that clause
# before matching, so without this an authority whose parties exist but whose
# citation was fabricated reads as VERIFIED - the single most dangerous
# outcome this module can produce, because the advocate is personally
# answerable to the court for the cite.
# Indian citations put the pieces in two different orders, and only handling
# one of them silently drops the other:
#   (2000) 4 SCC 168      - (year) volume REPORTER page
#   AIR 1975 SC 1331      - REPORTER year court page
_REPORTER_YEAR_FIRST = re.compile(
    r"\(?(?P<year>(?:18|19|20)\d{2})\)?"
    r"(?:\s*\(\d+\))?"
    r"(?:\s+(?P<vol>\d{1,3}))?"
    r"\s*(?P<rep>SCC\s+OnLine|AIR|SCC|SCR|SCW|Cri\.?\s?LJ|Bom|Del|Mad|Cal|Ker)"
    r"(?:\s+(?:SC|HC|[A-Z][a-z]{1,3}))?"
    r"(?:\s+(?P<page>\d{1,5}))?",
    re.IGNORECASE,
)
_REPORTER_REP_FIRST = re.compile(
    r"(?P<rep>A\.?\s?I\.?\s?R\.?|SCC\s+OnLine|Cri\.?\s?L\.?J\.?)"
    r"\s+(?P<year>(?:18|19|20)\d{2})"
    r"(?:\s+(?:SC|HC|[A-Z][A-Za-z]{1,4}))?"
    r"(?:\s+(?P<page>\d{1,5}))?",
    re.IGNORECASE,
)


def reporter_tuple(cite: str) -> dict[str, str] | None:
    """The reporter reference carried by a citation, or None if it has none.

    A citation with no reporter clause ("Kesavananda Bharati v. State of
    Kerala") is not suspect - there is simply nothing extra to corroborate.
    """
    for rx in (_REPORTER_REP_FIRST, _REPORTER_YEAR_FIRST):
        m = rx.search(cite or "")
        if not m:
            continue
        got = {k: (v or "").strip() for k, v in m.groupdict().items()}
        got.setdefault("vol", "")
        if got.get("year") and got.get("rep"):
            return got
    return None


def _reporter_corroborated(rt: dict[str, str] | None, haystack: str) -> bool:
    """Whether a source actually shows this citation's reporter reference.

    Requires the year and the reporter series, plus the page where the cite
    gives one. Deliberately strict: a near-miss on the page number is how a
    real judgment gets attached to an invented pin cite.
    """
    if not rt:
        return False
    h = (haystack or "").lower()
    rep = re.sub(r"[.\s]+", "", rt.get("rep", "")).lower()
    if not rep or rt["year"] not in h:
        return False
    # "A.I.R." and "AIR" are the same reporter; compare with punctuation and
    # spacing removed on both sides.
    if rep not in re.sub(r"[.\s]+", "", h):
        return False
    page = rt.get("page")
    if page and page not in h:
        return False
    return True


# ── Step A: India Kanoon (API if token, else public search) ───────────────
def _kanoon_lookup(cite: str) -> list[dict[str, str]]:
    try:
        from utils.kanoon_helper import search_kanoon_api, search_kanoon_web
    except Exception:
        return []
    try:
        hits = search_kanoon_api(cite, max_results=3) or []
        if not hits:
            hits = search_kanoon_web(cite, max_results=3) or []
    except Exception:
        hits = []
    return [{"title": (h.get("title") or ""), "url": (h.get("url") or ""), "source": "India Kanoon"} for h in hits]


# ── Step B: DuckDuckGo (free, no key) ─────────────────────────────────────
def _ddg_lookup(cite: str) -> list[dict[str, str]]:
    # The project installed `ddgs` (the renamed successor of duckduckgo-search).
    # Fall back to the old import name so this still runs on older envs.
    DDGS = None
    try:
        from ddgs import DDGS as _D
        DDGS = _D
    except Exception:
        try:
            from duckduckgo_search import DDGS as _D
            DDGS = _D
        except Exception:
            return []
    hits: list[dict[str, str]] = []
    # Unquoted + plus-stripped query gives DDG the best chance of a party match;
    # the quoted form is far too strict and often returns 0 results.
    import re as _re
    bare = _re.sub(r"[\",;]+", " ", cite)
    bare = _re.sub(r"\s+v(?:\.|s\.?|ersus)?\s+", " v ", bare)
    bare = _re.sub(r"\s*\(\d{4}\)\s*\d+\s*(?:AIR|SCC|SCR|SCW)[\w .]*", "", bare).strip()
    q = f"{bare} judgment India"
    try:
        with DDGS() as ddg:
            for r in (ddg.text(q, max_results=5, region="in-en") or []):
                hits.append({
                    "title": (r.get("title", "") or "")[:200],
                    "url": r.get("href", "") or r.get("url", "") or r.get("link", ""),
                    "snippet": (r.get("body", "") or r.get("snippet", "") or "")[:240],
                    "source": "DuckDuckGo",
                })
    except Exception as e:
        # Signal the failure instead of returning it as data: a search that
        # errored is not a search that found nothing.
        return [{"error": str(e)[:160]}]
    return hits


# ── Verdict ────────────────────────────────────────────────────────────────
def verify_citation(cite: str) -> dict[str, Any]:
    """Run both lookups and compute the verdict for a single citation."""
    parties = _party_tokens(cite)
    kanoon_hits = _kanoon_lookup(cite)
    ddg_hits = _ddg_lookup(cite)

    # A lookup that errored is not evidence about the citation. Separate the
    # two before judging anything.
    ddg_failed = any("error" in h for h in ddg_hits)
    ddg_hits = [h for h in ddg_hits if "error" not in h]

    kanoon_match = next((h for h in kanoon_hits if _title_matches(parties, h.get("title", ""))), None)
    web_match = next((h for h in ddg_hits if _title_matches(parties, h.get("title", "") + " " + h.get("snippet", ""))), None)

    # Does any source actually show the reporter reference the cite claims?
    rt = reporter_tuple(cite)
    _hay = " ".join(
        (h.get("title", "") + " " + h.get("snippet", "") + " " + h.get("url", ""))
        for h in (kanoon_hits + ddg_hits)
    )
    reporter_ok = _reporter_corroborated(rt, _hay)

    if kanoon_match and web_match:
        verdict = "VERIFIED"
    elif kanoon_match or web_match:
        verdict = "PARTIAL"
    elif not kanoon_hits and not ddg_hits:
        # Nothing came back from EITHER source. We cannot tell a blocked or
        # broken lookup apart from a citation that genuinely does not exist,
        # and the two call for opposite responses from an advocate, so we say
        # so rather than guess. The old code called this NOT_FOUND, which the
        # module documented as "very likely hallucinated" - an inference drawn
        # from our own outage and shown to someone who is personally
        # answerable to the court for the cite.
        verdict = "COULD_NOT_CHECK"
    else:
        verdict = "UNVERIFIED"

    # The parties checked out but the citation they are attached to did not.
    # That is the fabricated-pin-cite case, so it must not read as VERIFIED.
    reporter_note = ""
    if verdict == "VERIFIED" and rt and not reporter_ok:
        verdict = "PARTIAL"
        reporter_note = (
            "The parties match a real judgment, but no source shows the citation "
            f"\"{' '.join(v for v in (rt.get('year'), rt.get('vol'), rt.get('rep'), rt.get('page')) if v)}\" "
            "attached to it. Check the reporter reference before citing it."
        )

    # Pick the best clickable source: India Kanoon match → DDG match → first Kanoon hit → first DDG hit
    primary = kanoon_match or web_match or (kanoon_hits[0] if kanoon_hits else None) or (ddg_hits[0] if ddg_hits else None)

    return {
        "citation": cite,
        "verdict": verdict,
        "source_url": (primary or {}).get("url", ""),
        "source_title": (primary or {}).get("title", ""),
        "source_name": (primary or {}).get("source", ""),
        "kanoon_match": bool(kanoon_match),
        "web_match": bool(web_match),
        "kanoon_hits": kanoon_hits[:3],
        "ddg_hits": ddg_hits[:3],
        # What was actually compared. Only the party names are matched - the
        # year, volume, reporter and page are stripped before comparison
        # (_party_tokens), so a real case carrying an invented reporter cite
        # still reads as VERIFIED. Callers and the UI must not present this
        # as a full citation check.
        "checked": "parties_and_reporter" if rt else "parties_only",
        "has_reporter_cite": bool(rt),
        "reporter_verified": bool(reporter_ok),
        "reporter_note": reporter_note,
        "lookup_failed": bool(ddg_failed or not kanoon_hits),
    }


def verify_text(text: str, limit: int = 10) -> list[dict[str, Any]]:
    """Extract every citation from text and verify each one."""
    return [verify_citation(c) for c in extract_citations(text, limit=limit)]
