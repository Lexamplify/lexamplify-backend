"""Natural language -> executable plan.

The LLM proposes the plan as JSON; the planner VALIDATES it against the tool
registry (unknown tools and missing inputs are rejected here, before anything
executes). The LLM may instead ask one clarifying question when the
instruction lacks a required input.
"""
from agent import providers
from agent.tools import registry

_SYSTEM = """You are the task planner for LexAmplify, a legal practice app.
Convert the user's instruction into a JSON plan using ONLY these tools:

{tools}

Reply with ONE JSON object, nothing else:
{{"plan": [{{"tool": "<name>", "inputs": {{...}}, "depends_on": []}}], "reply": "<one-line summary for the user>"}}

Rules:
- Use the fewest steps that complete the instruction.
- PREFER ACTING OVER ASKING. For a read-only or informational request — list,
  show, summarise, "what/which/when/how many", "tell me about" — pick the
  matching tool and run it. Do NOT ask a clarifying question for these; the
  user can always follow up after seeing the result.
- Only reply with {{"question": "..."}} when a STATE-CHANGING action (create,
  update, schedule, send) is missing a required input that cannot be inferred
  from the instruction or the known context. Keep it to ONE short question.
- For DRAFTING/WRITING tools (e.g. save_draft), YOU compose the full text
  yourself from the instruction, the conversation and the known context, and
  pass it in the tool inputs. NEVER ask the user "what should it say?" — write a
  complete, professional draft and leave only genuinely unknown specifics (a
  figure, a date, a name you were not given) as [bracketed placeholders].
- Resolve references like "the first one", "that matter", "it" from the
  conversation context and the known context rather than asking.
- Never invent tools, never guess required values like titles or names."""


class PlanError(Exception):
    def __init__(self, message, code="VALIDATION_FAILED"):
        super().__init__(message)
        self.code = code


def make_plan(instruction, context_note=""):
    """Returns ("plan", [steps], reply) or ("question", text, None)."""
    tools_desc = "\n".join(
        f"- {t.name} (risk {t.risk}): {t.description} required inputs: {t.required_inputs or 'none'}"
        for t in registry.all_tools())
    messages = [
        {"role": "system", "content": _SYSTEM.format(tools=tools_desc)},
        {"role": "user", "content": (context_note + "\n\n" if context_note else "") + instruction},
    ]
    data = providers.get_provider().complete_json(messages)

    if data.get("question"):
        return ("question", str(data["question"]).strip(), None)

    plan = data.get("plan")
    if not isinstance(plan, list) or not plan:
        raise PlanError("model returned no usable plan")

    validated = []
    for step in plan:
        name = (step or {}).get("tool")
        tool = registry.get_tool(name)
        if not tool:
            # The model sometimes emits a stray or null-tool step. Drop it and
            # keep the valid steps rather than failing the whole task.
            continue
        inputs = step.get("inputs") or {}
        missing = tool.validate_inputs(inputs)
        if missing:
            return ("question", f"I need {', '.join(missing)} for {tool.name.replace('_', ' ')} — what should it be?", None)
        deps = [int(d) for d in (step.get("depends_on") or []) if isinstance(d, (int, float, str)) and str(d).isdigit()]
        # Keep only dependencies on steps we've already validated (indices shift
        # when stray steps are dropped); a stale/forward dep is simply ignored.
        deps = [d for d in deps if 0 <= d < len(validated)]
        validated.append({"tool": name, "inputs": inputs, "depends_on": deps, "risk": tool.risk})

    if not validated:
        raise PlanError("model returned no usable plan")

    return ("plan", validated, str(data.get("reply") or "Working on it."))
