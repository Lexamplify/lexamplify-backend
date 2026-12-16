"""The Agent Engine: a deterministic state machine that owns the task
lifecycle. The LLM plans (and later helps recover); the engine executes,
checkpoints, retries within bounds, verifies, and persists every move.
"""
import traceback

from agent import context, planner, recovery, store
from agent.tools import registry
from agent.tools.registry import VERIFIED_SUCCESS, PARTIALLY_VERIFIED

MAX_ATTEMPTS_PER_STEP = 2


def _clip(s, n=400):
    """Trim to <= n chars on a word boundary with an ellipsis — never mid-word."""
    s = str(s or "").strip()
    if len(s) <= n:
        return s
    cut = s[:n]
    sp = cut.rfind(" ")
    return (cut[:sp] if sp > n * 0.6 else cut).rstrip() + "…"


def _tokens():
    from agent import providers as _p
    return getattr(_p.get_provider(), "total_tokens", 0)


def submit_task(db_path, user_id, workspace_id, instruction):
    """Create -> plan -> execute (synchronously for v1). Returns the full task dict."""
    task_id = store.create_task(db_path, user_id, workspace_id, instruction)
    store.add_message(db_path, task_id, "you", instruction)
    ctx = {"db_path": db_path, "user_id": user_id, "workspace_id": workspace_id,
           "tokens_start": _tokens()}

    store.set_task_state(db_path, task_id, "PLANNING")
    try:
        ctx_note = context.fetch(db_path, user_id, workspace_id)["note"]
        kind, payload, reply = planner.make_plan(instruction, context_note=ctx_note)
    except planner.PlanError as e:
        store.set_task_state(db_path, task_id, "FAILED", error={"code": e.code, "message": str(e)})
        store.add_message(db_path, task_id, "ai", f"I couldn't plan that: {e}")
        return store.get_task(db_path, task_id)
    except Exception as e:  # provider/network problems — fail cleanly, never crash the route
        store.set_task_state(db_path, task_id, "FAILED",
                             error={"code": "EXTERNAL_SERVICE_UNAVAILABLE", "message": str(e)})
        store.add_message(db_path, task_id, "ai", f"The AI service is unavailable: {e}")
        return store.get_task(db_path, task_id)

    if kind == "question":
        store.set_task_state(db_path, task_id, "WAITING_FOR_USER")
        store.add_message(db_path, task_id, "ai", payload)
        return store.get_task(db_path, task_id)

    store.save_plan(db_path, task_id, payload)
    store.add_message(db_path, task_id, "ai", reply)
    return _execute(ctx, task_id)


def resume_with_answer(db_path, user_id, workspace_id, task_id, answer):
    """User answered a WAITING_FOR_USER question: re-plan with the original
    instruction + the answer as added context."""
    task = store.get_task(db_path, task_id)
    if not task or task["state"] != "WAITING_FOR_USER":
        return task
    store.add_message(db_path, task_id, "you", answer)
    combined = f"{task['instruction']}\n\nAdditional details from the user: {answer}"
    ctx = {"db_path": db_path, "user_id": user_id, "workspace_id": workspace_id,
           "tokens_start": _tokens()}

    store.set_task_state(db_path, task_id, "PLANNING")
    try:
        ctx_note = context.fetch(db_path, user_id, workspace_id)["note"]
        kind, payload, reply = planner.make_plan(combined, context_note=ctx_note)
    except Exception as e:
        store.set_task_state(db_path, task_id, "FAILED", error={"code": "VALIDATION_FAILED", "message": str(e)})
        store.add_message(db_path, task_id, "ai", f"I couldn't plan that: {e}")
        return store.get_task(db_path, task_id)

    if kind == "question":
        store.set_task_state(db_path, task_id, "WAITING_FOR_USER")
        store.add_message(db_path, task_id, "ai", payload)
        return store.get_task(db_path, task_id)

    store.save_plan(db_path, task_id, payload)
    store.add_message(db_path, task_id, "ai", reply)
    return _execute(ctx, task_id)


def continue_task(db_path, user_id, workspace_id, task_id, message):
    """A follow-up message in an existing conversation thread. Unlike a fresh
    task, this carries the whole conversation so the assistant stays on-thread —
    'draft a note about that', 'and the next hearing?', etc. Re-plans against the
    conversation history, runs, and appends the answer to the same thread so the
    chat is genuinely multi-turn."""
    task = store.get_task(db_path, task_id)
    if not task:
        return None
    store.add_message(db_path, task_id, "you", message)

    convo = task.get("messages") or []
    history = "\n".join(f"{m.get('who')}: {m.get('text')}" for m in convo if m.get("text"))
    combined = (
        "You are continuing an ongoing conversation. Here is the conversation so far:\n"
        f"{history}\n\n"
        f"The user's latest message is: {message}\n\n"
        "Answer the latest message in the context of the whole conversation. "
        "If it is a question or a request for information, answer it directly. "
        "If it asks you to perform an action, plan and do it."
    )
    ctx = {"db_path": db_path, "user_id": user_id, "workspace_id": workspace_id, "tokens_start": _tokens()}
    store.set_task_state(db_path, task_id, "PLANNING")
    try:
        ctx_note = context.fetch(db_path, user_id, workspace_id)["note"]
        kind, payload, reply = planner.make_plan(combined, context_note=ctx_note)
    except Exception as e:
        store.set_task_state(db_path, task_id, "FAILED", error={"code": "VALIDATION_FAILED", "message": str(e)})
        store.add_message(db_path, task_id, "ai", f"I couldn't process that: {e}")
        return store.get_task(db_path, task_id)

    if kind == "question":
        store.set_task_state(db_path, task_id, "WAITING_FOR_USER")
        store.add_message(db_path, task_id, "ai", payload)
        return store.get_task(db_path, task_id)

    store.save_plan(db_path, task_id, payload)
    store.add_message(db_path, task_id, "ai", reply)
    return _execute(ctx, task_id)


def approve_step(db_path, user_id, workspace_id, task_id, step_idx, decision):
    """Resolve a WAITING_FOR_APPROVAL task: approve executes the held step,
    reject skips it and fails the task."""
    task = store.get_task(db_path, task_id)
    if not task or task["state"] != "WAITING_FOR_APPROVAL":
        return task
    ctx = {"db_path": db_path, "user_id": user_id, "workspace_id": workspace_id}
    if decision != "approve":
        store.set_step(db_path, task_id, step_idx, state="SKIPPED")
        store.set_task_state(db_path, task_id, "CANCELLED")
        store.add_message(db_path, task_id, "ai", "Okay — I won't do that. Task cancelled.")
        return store.get_task(db_path, task_id)
    store.add_message(db_path, task_id, "you", "Approved.")
    return _execute(ctx, task_id, approved_idx=step_idx)


def resume_task(db_path, user_id, workspace_id, task_id):
    """Level 1 after a restart: a task left EXECUTING/RECOVERING/VERIFYING
    picks up from its last checkpoint — DONE steps are never redone."""
    task = store.get_task(db_path, task_id)
    if not task or task["state"] not in ("EXECUTING", "RECOVERING", "VERIFYING"):
        return task
    ctx = {"db_path": db_path, "user_id": user_id, "workspace_id": workspace_id}
    store.add_message(db_path, task_id, "ai", "Resuming from the last checkpoint.")
    return _execute(ctx, task_id)


def _run_step_once(ctx, task_id, tool, step_inputs, idx):
    store.set_step(ctx["db_path"], task_id, idx, state="RUNNING", bump_attempts=True)
    return tool.run(ctx, step_inputs)


def _fail_task(db_path, task_id, idx, code, message, say):
    store.set_step(db_path, task_id, idx, state="FAILED", output={"error": message})
    store.set_task_state(db_path, task_id, "FAILED", error={"code": code, "message": message, "step": idx})
    store.add_message(db_path, task_id, "ai", say)
    return store.get_task(db_path, task_id)


def _execute(ctx, task_id, approved_idx=None):
    db_path = ctx["db_path"]
    tokens_at_start = ctx.get("tokens_start", _tokens())
    store.set_task_state(db_path, task_id, "EXECUTING")
    task = store.get_task(db_path, task_id)
    supervisor = recovery.Supervisor()
    results = {}

    i = 0
    while True:
        task = store.get_task(db_path, task_id)
        steps = task["steps"]
        if i >= len(steps):
            break
        step = steps[i]
        idx = step["idx"]
        if step["state"] in ("DONE", "SKIPPED"):
            results[idx] = step["output"]
            i += 1
            continue
        tool = registry.get_tool(step["tool"])

        # Category C holds for human approval unless this exact step was just approved.
        if tool.risk == "C" and approved_idx != idx:
            store.set_task_state(db_path, task_id, "WAITING_FOR_APPROVAL")
            store.add_message(db_path, task_id, "ai",
                              f"Step {idx + 1} ({tool.name}) is consequential and needs your approval before I run it.")
            return store.get_task(db_path, task_id)

        output, last_err = None, None
        inputs = step["inputs"]
        for attempt in range(MAX_ATTEMPTS_PER_STEP):
            try:
                output = _run_step_once(ctx, task_id, tool, inputs, idx)
                last_err = None
                break
            except Exception as e:
                last_err = e
                code = recovery.classify(e)
                store.record_failure(db_path, code, tool.name, f"{type(e).__name__}: {e}",
                                     {"traceback": traceback.format_exc()[-800:]})
                if code not in recovery.RETRYABLE:
                    break                       # retrying the same bad input is pointless

        if last_err is not None:
            code = recovery.classify(last_err)
            err_text = f"{type(last_err).__name__}: {last_err}"

            # Supervisor decides IF recovery may act; the LLM only proposes WHAT.
            if not supervisor.allow(tool.name, code, err_text):
                return _fail_task(db_path, task_id, idx, code, err_text,
                                  f"Step {idx + 1} ({tool.name}) failed and the recovery budget is spent: {last_err}")

            store.set_task_state(db_path, task_id, "RECOVERING")
            fix = recovery.propose_fix(steps, idx, err_text, task["instruction"])

            if fix[0] == "ask_user":
                store.set_task_state(db_path, task_id, "WAITING_FOR_USER")
                store.add_message(db_path, task_id, "ai", fix[1])
                return store.get_task(db_path, task_id)

            if fix[0] == "fix":
                _, fix_idx, new_inputs = fix
                store.update_step_inputs(db_path, task_id, fix_idx, new_inputs)
                if fix_idx < idx:               # Level 2: backward fix, cascade forward
                    store.reset_steps_from(db_path, task_id, fix_idx)
                    store.add_message(db_path, task_id, "ai",
                                      f"Step {idx + 1} failed because step {fix_idx + 1} was wrong — fixing that and redoing the affected steps.")
                    i = fix_idx
                else:
                    store.add_message(db_path, task_id, "ai",
                                      f"Step {idx + 1} hit a problem ({code}); retrying with corrected details.")
                store.set_task_state(db_path, task_id, "EXECUTING")
                continue                        # re-enter loop at i (same or earlier step)

            return _fail_task(db_path, task_id, idx, code, err_text,
                              f"Step {idx + 1} ({tool.name}) failed and I could not recover: {last_err} ({fix[1]})")

        store.set_task_state(db_path, task_id, "VERIFYING")
        classification, evidence = tool.verify(ctx, inputs, output)
        store.set_step(db_path, task_id, idx, state="DONE", output=output,
                       verification=f"{classification}: {evidence}")
        store.save_checkpoint(db_path, task_id, idx, {"output": output, "verification": classification})

        if classification not in (VERIFIED_SUCCESS, PARTIALLY_VERIFIED):
            store.set_task_state(db_path, task_id, "FAILED",
                                 error={"code": "VALIDATION_FAILED",
                                        "message": f"verification failed at step {idx}: {evidence}", "step": idx})
            store.add_message(db_path, task_id, "ai",
                              f"I ran step {idx + 1} but could not verify it worked ({evidence}), so I'm not marking this done.")
            return store.get_task(db_path, task_id)

        results[idx] = output
        store.set_task_state(db_path, task_id, "EXECUTING")
        i += 1

    task = store.get_task(db_path, task_id)
    evidence = [{"step": s["idx"], "tool": s["tool"],
                 "confidence": _confidence(s["verification"]),
                 "evidence": (s["verification"] or "").split(": ", 1)[-1]}
                for s in task["steps"] if s["state"] == "DONE"]
    summary = _localize(_summarize(results), task.get("instruction"))
    store.set_task_state(db_path, task_id, "COMPLETED",
                         result={"steps": results, "evidence": evidence,
                                 "tokens_used": max(0, _tokens() - tokens_at_start)})
    store.add_message(db_path, task_id, "ai", summary)
    return store.get_task(db_path, task_id)


def _confidence(verification):
    """Map verification classification to a confidence label the UI shows:
    VERIFIED (authoritative evidence) / UNCERTAIN (plausible, not confirmed)."""
    v = verification or ""
    if v.startswith(VERIFIED_SUCCESS):
        return "VERIFIED"
    if v.startswith(PARTIALLY_VERIFIED):
        return "UNCERTAIN"
    return "UNKNOWN"


def _localize(summary, instruction):
    """The tool summaries in _summarize are templated in English. When the user
    wrote in another language, render the FINAL reply in that same language so the
    whole answer is coherent (the conversational narration already localises, but
    the structured lists/counts did not). Best-effort: on ANY error, return the
    English summary unchanged — localisation must never break a completed task.
    Data (case numbers, party/firm names, emails, Markdown) is preserved verbatim
    by instruction, so figures are never mangled.
    """
    try:
        text = (summary or "").strip()
        instr = (instruction or "").strip()
        if not text or not instr:
            return summary
        # Pure-ASCII instruction => English (or an un-accented Latin phrasing the
        # LLM already answered in English for). Skip the call — no cost, no risk.
        if all(ord(ch) < 128 for ch in instr):
            return summary
        from agent import providers
        msgs = [
            {"role": "system", "content":
                "You are a translator for a legal assistant. Translate the assistant's "
                "reply into the SAME language the user's message is written in. Preserve "
                "EXACTLY and unchanged: all Markdown, line breaks, bullet characters, "
                "numbers, dates, case numbers, statute/section references, party and firm "
                "names, and email addresses. Translate ONLY the natural-language words. If "
                "the user's message is already in English, return the reply verbatim. "
                "Output ONLY the translated reply — no preamble, no explanation."},
            {"role": "user", "content":
                f"User's message:\n{instr}\n\nAssistant reply to translate:\n{text}"},
        ]
        out = (providers.get_provider().complete(msgs, temperature=0, max_tokens=2200) or "").strip()
        return out or summary
    except Exception:
        return summary


def _summarize(results):
    """Turn the tools' structured outputs into a real, readable answer (Markdown)
    — not just "Done, verified". The UI renders this as the assistant's reply, so
    read-only queries (summaries, lists, calendar) must surface their content."""
    notes = []
    for idx in sorted(results):
        out = results[idx] or {}
        if not isinstance(out, dict):
            continue
        if out.get("duplicate"):
            notes.append(out.get("note", "Skipped a duplicate."))
        elif "matter_id" in out:
            notes.append(f"Created matter #{out['matter_id']} — “{out.get('title', '')}”.")
        elif "event_id" in out:
            notes.append(f"Added “{out.get('title', '')}” to the calendar for {out.get('event_date', '')}.")
        elif "conflict" in out:
            notes.append(out.get("note", ""))
        # A drafted document — SHOW it (and where to open it) so the user can find it.
        elif "draft_text" in out or ("draft_id" in out and out.get("title")):
            title = out.get("title", "your draft")
            body = (out.get("draft_text") or "").strip()
            notes.append(f"I've drafted **{title}**:\n\n{body}\n\n_Saved — open it in **Auto-Draft Studio** to edit, print or share._")
        # A matter note — show the note text so it isn't filed invisibly.
        elif "note_text" in out:
            body = (out.get("note_text") or "").strip()
            mt = out.get("matter_title", "the matter")
            notes.append(f"I've added this note to **{mt}**:\n\n> " + body.replace("\n", "\n> "))
        elif "navigate_to" in out:
            notes.append(f"Opening {out['navigate_to']} for you.")
        # Workspace summary — the whole point is the content, so render it.
        elif "counts" in out and ("recent_matters" in out or "upcoming_events" in out):
            c = out.get("counts") or {}
            lines = ["Here is a summary of this workspace:", "",
                     f"- **Open matters:** {c.get('open_matters', 0)}",
                     f"- **Upcoming hearings:** {c.get('upcoming_events', 0)}",
                     f"- **Documents:** {c.get('vault_documents', 0)}"]
            rm = out.get("recent_matters") or []
            if rm:
                lines += ["", "**Matters**"] + [f"- {m.get('title', '')} ({m.get('status', '')})" for m in rm[:8]]
            ev = out.get("upcoming_events") or []
            if ev:
                lines += ["", "**Upcoming hearings**"] + [f"- {e.get('event_date', '')} — {e.get('title', '')}" for e in ev[:8]]
            notes.append("\n".join(lines))
        # Calendar events listing.
        elif "events" in out and isinstance(out.get("events"), list):
            ev = out["events"]
            if ev:
                lines = [f"You have **{len(ev)}** event(s):"]
                lines += [f"- {e.get('event_date', '')} — {e.get('title', '')}" + (f" ({e.get('location')})" if e.get('location') else "") for e in ev[:25]]
                notes.append("\n".join(lines))
            else:
                notes.append("Nothing is scheduled in that window.")
        # Matters listing.
        elif "matters" in out and isinstance(out.get("matters"), list):
            ms = out["matters"]
            if ms:
                lines = [f"You have **{out.get('count', len(ms))}** matter(s):"]
                lines += [f"- {m.get('title', '')}" + (f" — {m.get('case_no')}" if m.get('case_no') else "") for m in ms[:25]]
                notes.append("\n".join(lines))
            else:
                notes.append("No matters found in this workspace yet.")
        # One matter's full detail.
        elif "matter" in out and isinstance(out.get("matter"), dict):
            mt = out["matter"]
            lines = [f"**{mt.get('title', 'Matter')}**",
                     f"- Case no: {mt.get('case_no') or '—'}",
                     f"- Court: {mt.get('court') or '—'}",
                     f"- Status: {mt.get('status') or '—'}"]
            if mt.get("opposite_party"):
                lines.append(f"- Opposite party: {mt['opposite_party']}")
            if mt.get("next_action"):
                lines.append(f"- Next action: {mt['next_action']}" + (f" (due {mt['next_action_due']})" if mt.get('next_action_due') else ""))
            hr = out.get("hearings") or []
            if hr:
                lines += ["", "**Recent hearings**"] + [f"- {h.get('hearing_date', '')} — {h.get('purpose', '')} ({h.get('status', '')})" for h in hr[:6]]
            nt = out.get("notes") or []
            if nt:
                lines += ["", "**Notes**"] + [f"- {_clip(n.get('body', ''), 400)}" for n in nt[:5]]
            dc = out.get("documents") or []
            if dc:
                lines += ["", "**Documents on this matter**"] + [f"- {d.get('title', 'Untitled')}" for d in dc[:8]]
            notes.append("\n".join(lines))
        elif "documents" in out:
            notes.append(f"Found {out.get('count', 0)} document(s) in the vault.")
        # Clients listing.
        elif "clients" in out and isinstance(out.get("clients"), list):
            cs = out["clients"]
            notes.append((f"You have **{len(cs)}** client(s):\n" + "\n".join(f"- {c.get('name', '')}" for c in cs[:25])) if cs else "No clients on record yet.")
        # Generic text/answer field some tools return.
        elif out.get("answer") or out.get("text") or out.get("summary"):
            body = str(out.get("answer") or out.get("text") or out.get("summary") or "").strip()
            # Legal research cites sources by [S1], [S2]… which only resolve on the Research
            # page's source cards. In chat those markers are orphaned, so append a Sources
            # list mapping each ref to its case — surfacing the grounding instead of noise.
            srcs = out.get("sources") or []
            if body and srcs:
                src_lines = ["", "**Sources**"]
                for s in srcs:
                    ref = s.get("ref") or ""
                    title = s.get("title") or s.get("case_id") or "source"
                    yr = f" ({s['year']})" if s.get("year") else ""
                    src_lines.append(f"- {('[' + ref + '] ') if ref else ''}{title}{yr}")
                body = body + "\n" + "\n".join(src_lines)
            notes.append(body)
    return "\n\n".join(n for n in notes if n) or "Done. All steps completed and verified."
