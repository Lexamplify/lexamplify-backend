# Virtual Courtroom - assessment and refined architecture

## What exists today

Route `/war-room` -> `pages/WarRoom.jsx` (599 lines) + `components/WarRoomView.jsx`
(1,577 lines), backed by two endpoints: `POST /api/ai/simulate` and
`POST /api/ai/chat`.

`/api/ai/simulate` is a one-shot pipeline, four model calls and a web search:

1. Extract case metadata, facts, three issues and a search query.
2. Fetch citations - Tavily if `TAVILY_API_KEY` is set, DuckDuckGo otherwise,
   plus authorities the advocate already named in the brief.
3. Draft an opening argument.
4. Red-team it as opposing counsel, returning a list of counter-questions.

It returns one JSON payload and ends. After that the page offers a chat box
that posts to `/api/ai/chat`.

## What is actually wrong

Three findings, in order of how badly they undermine the feature.

### 1. There is no bench

The simulation has opposing counsel and nothing else. `ai_routes.py` stage 4
instructs the model to "Act as opposing counsel" and return
`opposing_counter_questions`. No judge, no interjection, no ruling.

In a real hearing the bench is the audience that matters. An advocate does not
rehearse to defeat the other side's written list of questions; they rehearse for
the question from the bench they did not anticipate, asked in the middle of a
sentence. A tool that models only the opponent has left out the part the
advocate is actually afraid of.

### 2. The hearing has no memory

`WarRoomView.jsx` posts to `/api/ai/chat` with a single field:

```js
body: JSON.stringify({
  message: `[Virtual Courtroom - ...]\n\nCase context:\n${context.substring(0, 1200)}\n\n...\n\nAdvocate says: ${query}`,
})
```

No transcript, no history, no session id - and `context` is a 1,200-character
slice of `extracted_issues`. Every exchange starts from nothing.

The consequence is not cosmetic. Opposing counsel cannot remember what it put
to you two turns ago, cannot hold you to a concession, and cannot build a line
of questioning - which is the entire mechanism by which cross-examination and
judicial questioning do their work. Each turn is a fresh stranger asking a
fresh question.

Nothing is persisted either: there is no hearing or simulation table anywhere in
`models/`. Close the tab and the rehearsal is gone, so there is no way to re-run
a hearing after revising an argument and see whether the revision helped.

### 3. The progress indicator is fabricated

`WarRoomView.jsx` renders "Initializing 5-Stage AI Pipeline" with five labelled
stages. They advance on a fixed timer, started before the request goes out:

```js
PIPELINE_STAGES.slice(1).forEach((stage, i) => {
  const t = setTimeout(() => setCurrentStage(stage.num), (i + 1) * 7000);
  stageTimers.current.push(t);
});
```

Seven seconds per stage, regardless of what the server is doing. If the backend
answers in four seconds the UI still claims it is "Searching Indian Kanoon for
live precedents". If it takes ninety, the UI claims the package was compiled at
thirty-five and then sits there. "Red-teaming with opposing counsel AI" is shown
whether or not stage 4 ran - and stage 4 silently falls back to an empty list
when it fails.

This is a loading animation presented as telemetry. It should either report the
real thing or stop claiming to.

## The shape of the fix

A hearing is adversarial, sequential and binding. The current design is a
report generator plus a stateless chatbot. The refinement is to make the hearing
a first-class object with a state machine, a record, and more than one voice.

### Roles, each with its own brief

| Role | Sees | Instructed to |
|---|---|---|
| **Bench** | Case record, full transcript, issue ledger | Frame issues, interrupt, press the unanswered question, rule |
| **Opposing counsel** | Case record, full transcript | Argue the other side, exploit concessions on the record |
| **Court master** (code, not a model) | State machine | Decide whose turn it is, enforce the order |
| **Junior** (optional, later) | Your side only | Pass you a note when an authority is being misread |

Turn order is decided in code, not by a model. A model that chooses its own
turn order produces a conversation; a state machine produces a hearing.

### Phases

```
appearance -> framing of issues -> appellant opening -> bench intervention
  -> respondent reply -> bench intervention -> rejoinder -> closing -> order
```

The bench may interject inside any speaking phase; it does not wait for a turn.
That interruption is the product.

### State

Four persisted objects, one hearing:

- **`case_record`** - extracted once, then immutable: parties, forum, facts,
  issues, relief. Everything downstream cites it rather than re-deriving it,
  so the facts cannot drift mid-hearing.
- **`transcript`** - append-only turns `{seq, role, phase, issue_id, text, cites[]}`.
  This is the memory the current build lacks. Every agent reads it.
- **`issue_ledger`** - per issue: `open | argued | conceded | unanswered | ruled`,
  with the turn that changed it. This is what makes the rehearsal scoreable, and
  what lets the bench ask "you have not answered me on limitation".
- **`authority_table`** - every citation offered, by whom, and its verification
  state from the existing `utils/citation_verify`. When counsel cites a case the
  bench can legitimately ask which paragraph, and an unverifiable citation is
  recorded as such rather than passing silently.

### Pressure, modelled rather than scripted

Replace the fixed list of counter-questions with:

- an **interruption budget** per phase (a bench that interrupts every sentence
  is noise; one that never interrupts is a transcript),
- a **follow-up rule**: any question the ledger marks `unanswered` is re-put,
  harder, before the phase can close,
- a **difficulty setting**: a patient bench, a hot bench, or a bench that has
  read the file and is impatient with you.

### Outcome

The hearing ends in an order and an assessment, per issue: what was put to you,
what you answered, what you left hanging, which authorities survived, and where
you conceded. That is the artefact an advocate takes away. Today the session
ends with a chat log.

### Replay

Because the record is persisted, a hearing can be re-run from any turn with a
revised submission, and the two outcomes diffed. Rehearsal without replay is
just a conversation you had once.

## Proposed surface

```
POST   /api/courtroom/hearings                 -> create from a document or matter; returns case_record + issues
POST   /api/courtroom/hearings/<id>/turns      -> advocate speaks; returns the turns that follow
GET    /api/courtroom/hearings/<id>/stream     -> SSE: real phase and turn events
GET    /api/courtroom/hearings/<id>            -> record, transcript, ledger, authorities
POST   /api/courtroom/hearings/<id>/replay     -> fork from a turn with a revised submission
GET    /api/courtroom/hearings/<id>/assessment -> per-issue outcome
```

The SSE stream is what replaces the seven-second timer: the UI shows a phase
because the server said so.

## Build order

1. **Honest progress.** Stop fabricating stages. No model needed - can ship now.
2. **Persistence + transcript.** Hearing tables, every turn recorded, chat carries
   a `hearing_id` instead of a 1,200-character slice. Unlocks everything else.
3. **The bench.** A third agent and the interruption rule. This is the change
   that makes it feel like a courtroom.
4. **Issue ledger + assessment.** Turns the rehearsal into something scoreable.
5. **SSE streaming.** Real progress, turn by turn.
6. **Replay and diff.**
7. Authority discipline wired to `citation_verify`; difficulty settings; junior.

Steps 2 and 4 are mostly schema and plumbing and are testable without the model.
Steps 3, 5 and 6 need the AI account funded.
