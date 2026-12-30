"""Virtual Courtroom - the hearing spine.

The previous build was a one-shot pipeline (extract -> search -> draft ->
red-team) followed by a stateless chat box: every exchange started from
nothing, so opposing counsel could not remember what it had put to you a turn
earlier, and nothing was persisted. This module replaces that with a hearing
that has a record and an order of business.

Three ideas carry the design:

1. **The court master is code, not a model.** `next_actor()` is a pure function
   of the stored state. A model that picks its own turn order produces a
   conversation; a state machine produces a hearing.
2. **The transcript is the memory.** Every agent reads the same append-only
   record, so a concession made in the opening is still on the record at
   rejoinder and can be put to you.
3. **An unanswered question is a fact, not a vibe.** The issue ledger records
   what the bench asked and whether it was answered, which is what lets the
   bench say "you have not answered me on limitation" and what makes the
   rehearsal scoreable afterwards.

No prompt or response text leaves this module except through
`utils.llm_client.completion`, so every call stays metered.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime, timezone
from typing import Any, Optional

# ──────────────────────────────────────────────────────────────────
# Roles
# ──────────────────────────────────────────────────────────────────
ADVOCATE = "advocate"      # the user
BENCH = "bench"            # the judge - the participant the old build omitted
OPPOSING = "opposing"      # opposing counsel
CLERK = "clerk"            # procedural notes written by this module, never a model

SPEAKING_ROLES = (ADVOCATE, BENCH, OPPOSING)


# ──────────────────────────────────────────────────────────────────
# Phases - the order of business
# ──────────────────────────────────────────────────────────────────
# `primary`      whose turn it normally is
# `interruptible` the bench may cut in mid-phase; this is the whole product
# `gate`         the phase cannot close while the ledger holds an unanswered
#                question put by the bench
PHASES: list[dict[str, Any]] = [
    {"id": "appearance", "label": "Appearances", "primary": CLERK, "interruptible": False, "gate": False},
    {"id": "framing", "label": "Framing of issues", "primary": BENCH, "interruptible": False, "gate": False},
    {"id": "opening", "label": "Opening - appellant", "primary": ADVOCATE, "interruptible": True, "gate": True},
    {"id": "reply", "label": "Reply - respondent", "primary": OPPOSING, "interruptible": True, "gate": False},
    {"id": "rejoinder", "label": "Rejoinder", "primary": ADVOCATE, "interruptible": True, "gate": True},
    {"id": "closing", "label": "Closing submissions", "primary": ADVOCATE, "interruptible": True, "gate": True},
    {"id": "order", "label": "Order", "primary": BENCH, "interruptible": False, "gate": False},
    {"id": "closed", "label": "Hearing concluded", "primary": None, "interruptible": False, "gate": False},
]
PHASE_IDS = [p["id"] for p in PHASES]


def phase_spec(phase_id: str) -> dict[str, Any]:
    for p in PHASES:
        if p["id"] == phase_id:
            return p
    return PHASES[-1]


def next_phase(phase_id: str) -> str:
    try:
        return PHASE_IDS[min(PHASE_IDS.index(phase_id) + 1, len(PHASE_IDS) - 1)]
    except ValueError:
        return "closed"


# ──────────────────────────────────────────────────────────────────
# Difficulty - how hard the bench presses
# ──────────────────────────────────────────────────────────────────
# `budget` is interruptions allowed per speaking phase. A bench that cuts in on
# every sentence is noise; one that never cuts in is a transcript. `probe` is
# how far it pushes a weak answer before letting it go.
DIFFICULTY = {
    "patient": {"budget": 1, "probe": 1, "label": "A patient bench"},
    "standard": {"budget": 2, "probe": 2, "label": "A bench that has read the file"},
    "hot": {"budget": 4, "probe": 3, "label": "A hot bench, impatient with you"},
}
DEFAULT_DIFFICULTY = "standard"


# ──────────────────────────────────────────────────────────────────
# Issue ledger states
# ──────────────────────────────────────────────────────────────────
OPEN = "open"              # framed, not yet argued
ARGUED = "argued"          # counsel has addressed it
PRESSED = "pressed"        # the bench has put a question on it
UNANSWERED = "unanswered"  # that question has not been answered
CONCEDED = "conceded"      # counsel gave it up on the record
RULED = "ruled"            # the order dealt with it

LEDGER_STATES = (OPEN, ARGUED, PRESSED, UNANSWERED, CONCEDED, RULED)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _seed_of(hearing_id: str, salt: str = "") -> int:
    """Deterministic per-hearing randomness.

    Replay has to be comparable: the same hearing re-run after a revised
    submission must not differ because the bench felt differently today. Any
    choice this module makes is a hash of the hearing id, so a replay changes
    only because the argument changed.
    """
    h = hashlib.sha256(f"{hearing_id}:{salt}".encode()).hexdigest()
    return int(h[:8], 16)


# ──────────────────────────────────────────────────────────────────
# The court master
# ──────────────────────────────────────────────────────────────────
def next_actor(hearing: dict, turns: list[dict], issues: list[dict]) -> dict:
    """Who speaks next, and why. Pure: no I/O, no model.

    Returns {role, phase, reason, issue_id?, advance_phase?}. `reason` is shown
    to the user, so it says the real ground - "the bench has not been answered
    on issue 2", not "AI is thinking".
    """
    phase = hearing.get("phase") or PHASE_IDS[0]
    spec = phase_spec(phase)

    if phase == "closed":
        return {"role": None, "phase": phase, "reason": "The hearing has concluded."}

    in_phase = [t for t in turns if t.get("phase") == phase]

    # Nobody has spoken in this phase yet: the primary opens it.
    if not in_phase:
        return {"role": spec["primary"], "phase": phase,
                "reason": f"{spec['label']} - {_role_name(spec['primary'])} to begin."}

    last = in_phase[-1]

    # The order disposes of the matter: counsel does not reply to it.
    if phase == "order" and any(t.get("role") == BENCH for t in in_phase):
        return {"role": None, "phase": "closed", "advance_phase": True,
                "reason": "The order has been delivered. The hearing has concluded."}

    # A question from the bench is answered before anything else happens.
    if last.get("role") == BENCH and last.get("expects_answer"):
        return {"role": ADVOCATE, "phase": phase, "issue_id": last.get("issue_id"),
                "reason": "The bench has put a question to you."}

    # The bench may cut in while counsel is on their feet.
    if spec["interruptible"] and last.get("role") in (ADVOCATE, OPPOSING):
        used = sum(1 for t in in_phase if t.get("role") == BENCH)
        budget = DIFFICULTY.get(hearing.get("difficulty") or DEFAULT_DIFFICULTY, DIFFICULTY[DEFAULT_DIFFICULTY])["budget"]
        unanswered = [i for i in issues if i.get("status") == UNANSWERED]
        if unanswered:
            pick = issue_to_press(turns, issues) or unanswered[0]
            return {"role": BENCH, "phase": phase, "issue_id": pick.get("id"),
                    "reason": f"The bench returns to issue {pick.get('idx')}, which is unanswered."}
        if used < budget:
            # Deterministic, so a replay is comparable.
            if (_seed_of(str(hearing.get("id")), f"{phase}:{len(in_phase)}") % 100) < 55:
                return {"role": BENCH, "phase": phase,
                        "reason": "The bench interjects."}

    # The phase wants to close. A gated phase cannot while the bench is owed
    # an answer.
    if spec["gate"]:
        owed = [i for i in issues if i.get("status") in (UNANSWERED, PRESSED)]
        if owed:
            pick = issue_to_press(turns, issues) or owed[0]
            return {"role": BENCH, "phase": phase, "issue_id": pick.get("id"),
                    "reason": f"The bench presses issue {pick.get('idx')} before moving on."}

    nxt = next_phase(phase)
    return {"role": phase_spec(nxt)["primary"], "phase": nxt, "advance_phase": True,
            "reason": f"Moving to {phase_spec(nxt)['label'].lower()}."}


def _role_name(role: Optional[str]) -> str:
    return {ADVOCATE: "counsel for the appellant", BENCH: "the bench",
            OPPOSING: "counsel for the respondent", CLERK: "the court"}.get(role or "", "the court")


# ──────────────────────────────────────────────────────────────────
# Ledger maintenance - derived from the record, never guessed
# ──────────────────────────────────────────────────────────────────
def apply_turn_to_ledger(turn: dict, issues: list[dict]) -> list[dict]:
    """Update issue states from a turn. Returns the issues that changed.

    A turn only moves the issue it is actually about. An earlier version marked
    "the first matching issue" when a turn named none, which quietly parked
    every untargeted submission on issue 1 and left the rest of the ledger
    untouched - so a hearing could end with limitation still `open` after an
    hour of argument. Silence about an issue is now recorded as silence.
    """
    changed = []
    iid = turn.get("issue_id")
    role = turn.get("role")
    phase = turn.get("phase")

    # The order disposes of the whole matter, issue by issue.
    if role == BENCH and phase == "order":
        for issue in issues:
            if issue.get("status") != CONCEDED:
                issue["status"] = RULED
                issue["last_turn_seq"] = turn.get("seq")
                changed.append(issue)
        return changed

    if not iid:
        return changed

    for issue in issues:
        if issue.get("id") != iid:
            continue
        before = issue.get("status")
        if role == BENCH and turn.get("expects_answer"):
            issue["status"] = UNANSWERED
        elif role == ADVOCATE and before in (UNANSWERED, PRESSED, OPEN):
            issue["status"] = ARGUED
        if issue.get("status") != before:
            issue["last_turn_seq"] = turn.get("seq")
            changed.append(issue)
    return changed


def issue_to_press(turns: list[dict], issues: list[dict]) -> Optional[dict]:
    """Which issue the bench takes up next.

    Always picking the lowest open issue means a bench that asks its whole
    budget about issue 1 while limitation is never put to counsel at all. The
    bench takes up whatever it has pressed least, so a rehearsal covers the
    case rather than its first paragraph.
    """
    live = [i for i in issues if i.get("status") not in (CONCEDED, RULED)]
    if not live:
        return None
    owed = [i for i in live if i.get("status") == UNANSWERED]
    pool = owed or live
    asked = {}
    for t in turns:
        if t.get("role") == BENCH and t.get("issue_id"):
            asked[t["issue_id"]] = asked.get(t["issue_id"], 0) + 1
    return sorted(pool, key=lambda i: (asked.get(i.get("id"), 0), int(i.get("idx") or 0)))[0]


_CONCESSION = re.compile(
    r"\b(i concede|we concede|i do not press|we do not press|i give up|not pressing|i accept that)\b",
    re.IGNORECASE,
)


_ORDINALS = {"first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3,
             "fourth": 4, "4th": 4, "fifth": 5, "5th": 5, "sixth": 6, "6th": 6}


def detect_concession(text: str, issues: Optional[list[dict]] = None) -> tuple[bool, Optional[int]]:
    """Is this a concession, and of which issue?

    A concession binds counsel for the rest of the hearing, so attaching it to
    the wrong issue is worse than not noticing it. The issue is read off the
    words - an ordinal ("the third issue"), an explicit number, or words from
    the issue's own label. When none of those is present the concession is
    reported with no issue, and the caller records it on the transcript for the
    advocate to attribute, rather than guessing.
    """
    if not _CONCESSION.search(text or ""):
        return False, None
    low = (text or "").lower()
    for word, n in _ORDINALS.items():
        if re.search(rf"\b{word}\b[^.]{{0,20}}\bissue\b", low) or re.search(rf"\bissue\b[^.]{{0,12}}\b{word}\b", low):
            match = next((i for i in (issues or []) if int(i.get("idx") or 0) == n), None)
            if match:
                return True, match.get("id")
    m = re.search(r"\bissue\s*(?:no\.?\s*)?(\d+)", low)
    if m:
        match = next((i for i in (issues or []) if int(i.get("idx") or 0) == int(m.group(1))), None)
        if match:
            return True, match.get("id")
    best, best_hits = None, 0
    for i in (issues or []):
        words = {w for w in re.findall(r"[a-z]{5,}", str(i.get("label") or "").lower())}
        hits = len([w for w in words if w in low])
        if hits > best_hits:
            best, best_hits = i, hits
    if best is not None and best_hits >= 1:
        return True, best.get("id")
    return True, None


# ──────────────────────────────────────────────────────────────────
# Authorities
# ──────────────────────────────────────────────────────────────────
def extract_authorities(text: str, limit: int = 8) -> list[str]:
    try:
        from utils.citation_verify import extract_citations
        return extract_citations(text or "", limit=limit) or []
    except Exception:
        return []


# ──────────────────────────────────────────────────────────────────
# Agent briefs
# ──────────────────────────────────────────────────────────────────
_COMMON = (
    "This is a rehearsal for a hearing before an Indian court. Everything said "
    "is on the record and may be put to counsel later. Be concise: speak as "
    "people speak in court, not in essays. Never invent a citation; if you do "
    "not have an authority, argue without one and say so."
)

BENCH_BRIEF = _COMMON + (
    "\n\nYou are the BENCH. You have read the file and you are not here to be "
    "persuaded by volume. Your job is to find the weak joint in counsel's case "
    "and put it to them directly, in one or two sentences. Ask ONE question at "
    "a time and stop. If counsel conceded something earlier in the transcript, "
    "hold them to it. If counsel has dodged your previous question, say so and "
    "put it again, more sharply. Do not summarise counsel's argument back to "
    "them. Do not be polite at length."
    "\n\nNever tell counsel they conceded something they did not say. A dodge is "
    "not a concession: if counsel failed to answer, say that they have not "
    "answered and put the question again. Only treat something as conceded when "
    "the transcript shows counsel saying it in terms - a concession binds them "
    "for the rest of the hearing, so putting words in their mouth makes the "
    "whole rehearsal worthless."
)

OPPOSING_BRIEF = _COMMON + (
    "\n\nYou are counsel for the RESPONDENT. Argue your client's case, do not "
    "merely critique the appellant's. Use what the appellant has already said "
    "in the transcript against them - especially anything conceded. Keep each "
    "submission to a few sentences and address the issue before the court."
)

ORDER_BRIEF = _COMMON + (
    "\n\nYou are the BENCH delivering a short order. Deal with each framed "
    "issue in turn: say who you find for and in one sentence why, on the "
    "arguments actually made in this transcript - not on the merits as you "
    "imagine them. Where an issue was left unanswered, say that it was "
    "unanswered and that it tells against the party who failed to answer."
)


JUNIOR_BRIEF = (
    "You are the junior in this matter, leaning over to your senior while they "
    "are on their feet. The court or the respondent has just put something to "
    "them and they have seconds to answer.\n\n"
    "Tell them how to meet it. Be specific to THIS record, not general advice. "
    "Return JSON with exactly these keys:\n"
    "- 'the_point': in one sentence, what is actually being put and why it bites.\n"
    "- 'answers': 2 to 3 ways to meet it, each a short object with 'line' (what "
    "to say, in the words counsel would use standing up) and 'basis' (what on "
    "the record or in law it rests on). Order them strongest first.\n"
    "- 'do_not_concede': the one thing counsel must not give away while "
    "answering, because conceding it loses more than the point itself.\n"
    "- 'if_pressed': what to say if the court will not let it go - including "
    "when the honest answer is to take the point on instructions rather than "
    "argue it badly.\n\n"
    "Never invent an authority, a document or a date. If the record does not "
    "support an answer, say so in 'basis' and give the answer that is open on "
    "the material there actually is. A confident answer built on something that "
    "is not in the file will be taken apart in the real hearing."
)


def advise(hearing: dict, turns: list[dict], issues: list[dict],
           case_record: dict, user_id: Optional[int] = None) -> dict:
    """How to meet what has just been put to you.

    This is a note from your junior, not a submission: it never joins the
    transcript, so nothing here can be quoted back at counsel later. The
    rehearsal is worth little if it only attacks - an advocate needs to leave
    knowing how the hard question is answered, not just that it was asked.
    """
    put = next((t for t in reversed(turns) if t.get("role") in (BENCH, OPPOSING)), None)
    if not put:
        return {"the_point": "Nothing has been put to you yet.", "answers": [],
                "do_not_concede": "", "if_pressed": "", "simulated": True}

    if dry_run_enabled():
        return {
            "the_point": "[rehearsal without AI] " + (put.get("text") or "")[:160],
            "answers": [{"line": "[rehearsal without AI] Take the court to the document.",
                         "basis": "The record as filed."}],
            "do_not_concede": "[rehearsal without AI] Do not concede the date.",
            "if_pressed": "[rehearsal without AI] Ask for time to take instructions.",
            "simulated": False,
        }

    from utils.llm_client import completion
    from utils import model_config
    resp = completion(
        model=model_config.simulate_model(),
        messages=[
            {"role": "system", "content": JUNIOR_BRIEF},
            {"role": "user", "content": transcript_for_prompt(turns, issues, case_record)
             + "\n\nWhat has just been put to your senior:\n"
             + (put.get("text") or "")
             + "\n\nAdvise them."},
        ],
        _feature="courtroom.junior", _user_id=user_id, timeout=60, temperature=0.3,
        response_format={"type": "json_object"},
    )
    try:
        out = json.loads(resp.choices[0].message.content or "{}")
    except Exception:
        out = {}
    out["simulated"] = True
    out["answering_seq"] = put.get("seq")
    return out


def transcript_for_prompt(turns: list[dict], issues: list[dict], case_record: dict, limit: int = 40) -> str:
    """The shared record every agent reads. This is the memory the old build lacked."""
    lines = [
        f"CASE: {case_record.get('title') or 'Untitled matter'}",
        f"FORUM: {case_record.get('forum') or 'not stated'}",
        f"FACTS: {(case_record.get('facts') or '')[:1500]}",
        "",
        "ISSUES AS FRAMED:",
    ]
    for i in issues:
        lines.append(f"  {i.get('idx')}. {i.get('label')} [{i.get('status')}]")
    lines.append("")
    lines.append("TRANSCRIPT:")
    for t in turns[-limit:]:
        who = {ADVOCATE: "COUNSEL (APPELLANT)", BENCH: "COURT",
               OPPOSING: "COUNSEL (RESPONDENT)", CLERK: "COURT MASTER"}.get(t.get("role"), "SPEAKER")
        lines.append(f"  {who}: {t.get('text')}")
    return "\n".join(lines)


# ──────────────────────────────────────────────────────────────────
# Speaking
# ──────────────────────────────────────────────────────────────────
def dry_run_enabled() -> bool:
    """Exercise the whole machine without a model.

    Set COURTROOM_DRY_RUN=1 to have the agents return deterministic scripted
    lines. Every such turn is stored with `simulated=False` and the UI labels
    it, so a rehearsal can never be mistaken for the real thing.
    """
    return str(os.environ.get("COURTROOM_DRY_RUN", "")).strip() in ("1", "true", "yes")


def _dry_line(role: str, phase: str, issues: list[dict], seq: int,
              turns: Optional[list[dict]] = None) -> dict:
    issue = issue_to_press(turns or [], issues)
    label = (issue or {}).get("label", "the matter")
    if role == BENCH:
        if phase == "framing":
            return {"text": "[rehearsal without AI] The issues are as framed. Counsel for the appellant.",
                    "expects_answer": False, "issue_id": None}
        if phase == "order":
            return {"text": "[rehearsal without AI] Order reserved on the issues as argued.",
                    "expects_answer": False, "issue_id": None}
        probes = ["what is your authority for that proposition?",
                  "how do you meet the respondent's case on that?",
                  "you have not taken me to the document - where is it?",
                  "that was not your pleaded case; explain the shift."]
        return {"text": f"[rehearsal without AI] On {label} - {probes[seq % len(probes)]}",
                "expects_answer": True, "issue_id": (issue or {}).get("id")}
    if role == OPPOSING:
        return {"text": f"[rehearsal without AI] On {label}, my learned friend's submission does not meet the point.",
                "expects_answer": False, "issue_id": (issue or {}).get("id")}
    return {"text": "[rehearsal without AI] The court notes the appearance.",
            "expects_answer": False, "issue_id": None}


def speak(role: str, phase: str, hearing: dict, turns: list[dict], issues: list[dict],
          case_record: dict, user_id: Optional[int] = None) -> dict:
    """Produce one turn for `role`. Raises on model failure; the caller decides."""
    if role == CLERK:
        appearances = (f"{case_record.get('plaintiff') or 'the appellant'} and "
                       f"{case_record.get('defendant') or 'the respondent'}")
        return {"text": f"Matter called on. Appearances: {appearances}.",
                "expects_answer": False, "issue_id": None, "simulated": True}

    if dry_run_enabled():
        out = _dry_line(role, phase, issues, len(turns) + 1, turns)
        out["simulated"] = False
        return out

    brief = {BENCH: BENCH_BRIEF, OPPOSING: OPPOSING_BRIEF}.get(role, BENCH_BRIEF)
    if phase == "order":
        brief = ORDER_BRIEF
    if phase == "framing" and role == BENCH:
        brief = _COMMON + (
            "\n\nYou are the BENCH. Frame the issues that actually fall for "
            "decision, in the order you will hear them. One line each, no "
            "preamble."
        )

    diff = DIFFICULTY.get(hearing.get("difficulty") or DEFAULT_DIFFICULTY, DIFFICULTY[DEFAULT_DIFFICULTY])
    record = transcript_for_prompt(turns, issues, case_record)

    from utils.llm_client import completion
    from utils import model_config
    resp = completion(
        model=model_config.simulate_model(),
        messages=[
            {"role": "system", "content": brief + f"\n\nBearing: {diff['label']}."},
            {"role": "user", "content": record + f"\n\nYou are {_role_name(role)}. It is your turn in the {phase_spec(phase)['label'].lower()}. Speak."},
        ],
        _feature=f"courtroom.{role}",
        _user_id=user_id,
        timeout=60,
        temperature=0.4,
    )
    text = (resp.choices[0].message.content or "").strip()
    # The bench asks only where an answer can follow. In framing it states the
    # issues and in the order it disposes of them; treating either as a question
    # puts counsel on their feet when the court is not asking.
    expects = role == BENCH and ("?" in text) and phase not in ("framing", "order")
    issue = issue_to_press(turns, issues)
    return {"text": text, "expects_answer": expects,
            "issue_id": (issue or {}).get("id") if expects else None, "simulated": True}


# ──────────────────────────────────────────────────────────────────
# Assessment - computed from the record, not asked for
# ──────────────────────────────────────────────────────────────────
def assess(hearing: dict, turns: list[dict], issues: list[dict], authorities: list[dict]) -> dict:
    """What the advocate takes away. The counts come from the ledger, so they
    are facts about the hearing rather than a model's impression of it."""
    by_issue = []
    for i in issues:
        asked = [t for t in turns if t.get("issue_id") == i.get("id") and t.get("role") == BENCH]
        answered = [t for t in turns if t.get("issue_id") == i.get("id") and t.get("role") == ADVOCATE]
        by_issue.append({
            "idx": i.get("idx"),
            "label": i.get("label"),
            "status": i.get("status"),
            "questions_put": len(asked),
            "answers_given": len(answered),
            "left_unanswered": i.get("status") == UNANSWERED,
            "conceded": i.get("status") == CONCEDED,
        })
    spoken = [t for t in turns if t.get("role") == ADVOCATE]
    return {
        "issues": by_issue,
        "turns": len(turns),
        "your_turns": len(spoken),
        "questions_from_the_bench": len([t for t in turns if t.get("role") == BENCH and t.get("expects_answer")]),
        "unanswered": len([i for i in issues if i.get("status") == UNANSWERED]),
        "conceded": len([i for i in issues if i.get("status") == CONCEDED]),
        "authorities_offered": len(authorities),
        "authorities_unverified": len([a for a in authorities if a.get("verify_state") not in ("verified",)]),
        "phase_reached": hearing.get("phase"),
    }
