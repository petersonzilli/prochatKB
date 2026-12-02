# Spec · Trail and replay

The trail is the permanent record of what happened: executions, agency, conversations and station custody. Replay reapplies an execution's logic over that record without contacting the world. Modules: `trail`, `replay`. Requirements: AUD-01 to AUD-10, EXE-05, EXE-06, AGT-07, CNV-05.

## 1. Principles

1. **Append-only.** No event is changed or deleted; triggers refuse `UPDATE` and `DELETE` on every trail table.
2. **Sufficient.** With the trail and the evidence, an execution can be resumed and replayed without the Git repositories and without contacting anything.
3. **Large content outside the database.** Screenshots, pages, documents, model inputs and outputs, and turn texts are evidence files named by content hash; the database stores the hash.

## 2. Storage

- Database `trilha.sqlite` in WAL mode (one writer, many readers).
- Evidence in `evidencias/<first 2 characters>/<sha256>`; a file is never rewritten; the same content has the same name.

| Table | Content | Key |
|---|---|---|
| `runs` | One row per execution: AOP, version, inputs, actor, channel, data mode, supervision mode, conversation, test flag, time. | `run_id` (`E-0001`; test runs and regression cases `T-0001`, numbered apart) |
| `calls` | One row per call: run, parent call, AOP, version (including `inst/...`), step, iteration and item position that created it. | `run_id`, `call_id` (`C-01`) |
| `events` | All events, in order. | increasing `event_id` |
| `revisions` | Canonical text and blueprint of every effective revision, by hash; origin `publicada`, `ajuste_local`, `extensao` or `candidata`; for ephemeral AOPs, the instance record. | `revision_id` (SHA-256 of the blueprint YAML) |
| `evidence` | Hash, type, size, class, originating event. | `sha256` |
| `conversations` | One row per conversation: customer identity, channel, start, state changes. | `conversation_id` (`CV-0001`) |
| `custody` | Station backups and restorations. | increasing `seq` |

Proposals and the registry index have their own append-only tables in the same database ([learning.md](learning.md), [registry.md](registry.md)). Run and call states are not stored; they are computed from events by pure functions in `core.history`. The trail generates identifiers; a call identifier is unique within its run.

## 3. Events

Every event has: `event_id`, `run_id`, `call_id`, `conversation_id`, `step_id`, `iteration` (the path of `loop` iterations: empty, `2`, `2.1`), `line`, `revision_id`, `type`, `at` (UTC), `actor` (user and role, customer identity, `executor` or `agente`), `data` (JSON) and `evidence` (list). Evidence enters in the same transaction as its event.

### 3.1 Execution

| Type | When | Main data |
|---|---|---|
| `run_started` | Trigger. | Inputs, actor, channel, modes, compatible-call resolutions, catalog contract snapshot hash (as evidence), code version (package, commit, uncommitted changes, formats read). |
| `call_started` | A call starts. | Inputs with metadata, call route, guardrails in force. |
| `step_started` / `step_finished` | Step boundaries. | Fields read with values; fields written with values and metadata; partial marks; outcome when the step ends the call. |
| `attempt_started` / `attempt_finished` | External attempts. | Attempt number, integration, resource, inputs, timeout, idempotency key; result, reason, observation, evidence, duration, characters, tokens, guardrail verdicts. A lost attempt has `falha` with `tentativa_perdida`. |
| `value_refreshed` | A value was refreshed or a quote was checked. | Field, old and new values, producing step and observation. For a quote, the opening identity and check phase. |
| `branch_taken` | `if` or `switch`. | Branch and condition values; for a switch, the expression, value and case (null for `otherwise`). |
| `checkpoint` | Checkpoint step. | Name and full call state. |
| `condition_failed` | Pre/postcondition or invariant failed. | Condition, values read. |
| `interrupt_opened`, `answer_submitted`, `answer_rejected`, `answer_accepted`, `interrupt_expired` | Interrupts. | Question, fields, choices, level, deadline; actor and values; reason; handling. |
| `confirmation_requested`, `confirmation_given`, `confirmation_refused`, `confirmation_closed`, `confirmation_invalidated` | Confirmations. | Opening identity, shown parameters, quote reference and authentication result. An invalidation records the changed fields and the replacement presentation. |
| `gate_opened`, `gate_released` | Supervision. | Step, line, what it reads and does; actor, range. |
| `supervision_changed` | Mode change. | From, to, actor. |
| `step_paused`, `retry_requested` | Pauses and retries. | Reason; actor. |
| `assistance_requested`, `assistance_finished`, `cua_action` | Browser. | Reason and address; actor; layer, action, target, address, superseded-script record. |
| `local_adjustment` | Adjustment recorded by `studio`. | Revisions, step from which it applies, actor, level, justification, both instructions. |
| `call_finished`, `run_finished`, `run_failed` | Ends. | Outcome and outputs; totals of time, model calls and tokens; error and, when inputs were refused before `call_started`, the call and its revision. |

### 3.2 Agency

| Type | Main data |
|---|---|
| `failure_classified` | Class, recognizing rule, evidence. |
| `gap_detected` | Call, step, class, evidence. |
| `diagnosis_started`, `diagnosis_finished` | Objective or gap, budget; `Diagnostico`, investigation revision. |
| `investigation_action_proposed`, `investigation_action_checked`, `investigation_action_executed` | Action and tier; verdict and reason; observation and evidence. |
| `plan_requested`, `plan_generated`, `plan_compiled`, `plan_revision_requested`, `plan_presented` | Request; generated text; compilation result and signature; the operator's request; the presentation. |
| `authorization_granted`, `authorization_refused` | Actor, role, level, justification, agreement reference, plan revision. |
| `extension_applied` | Ephemeral AOP, new effective revision, splice point, replaced step or call. |

### 3.3 Conversation

| Type | Main data |
|---|---|
| `conversation_started`, `conversation_state_changed` | Identity, channel; new state. |
| `turn_received`, `turn_redelivered`, `command_applied` | The turn's number and the channel's identity of the message, with its text as evidence; a turn delivered again with an identity already received; each accepted command once applied. |
| `turn_rendered` | Rendering mode and source (template, or answer and version); for a rewording, the reworded text, each check's verdict and what was delivered (`reformulado` or `literal`). |
| `dialogue_routed` | Router run, the pending item as the router saw it, the proposed commands, the validation verdict and its reason, and the accepted command IDs (`T<turn>.<n>`); at a choice, `escolha_descrita` says whether the customer described the option instead of naming its number or position. |
| `clarification_requested`, `clarification_resolved` | Of a task: the candidate AOPs and the values given with them. Of a reference: the field, the candidate entries and the command waiting for the choice. Then the AOP or entry chosen, or the cancellation. |
| `context_entry_added` | Entry, origin, validity. |
| `derivation_computed` | Derivation, entry, result. |
| `focus_changed` | Instance pushed, suspended, resumed or popped. |
| `input_values_held` | Values the customer gave for a deferred-input question still incomplete. |
| `goal_recovery_offered`, `goal_recovery_chosen`, `goal_recovery_closed` | Options (each a list of calls with resolved inputs) and the ones the guardrail refused; choice; closing. |
| `circumvention_refused` | A request to redo the refused AOP while options are open. |
| `confirmation_code_sent`, `confirmation_code_checked`, `confirmation_code_dropped` | Strong confirmation linked to the pending item and challenge. A successful check records the act it authorized. The numeric code is omitted from turn evidence. |
| `terms_question_answered` | The quote reference, opening and values used to answer a question about the pending terms. |
| `handoff_requested`, `attendant_message` | Reason; attendant and text. |
| `notice_given` | A one-time notice (the attendant wait, a pause) was given. |
| `context_value_used`, `confirmation_ignored` | A pending field answered from the context (and from which entry); a confirmation act that came with small talk or with another command. |

#### 3.3.1 Conversation evolution [1d]

Extend the preceding records with these distinctions. Record each decision and transition with the IDs needed to reconstruct it after restart.

| Record | Main data |
|---|---|
| Turn and command sequence | Stable turn ID, accepted text evidence, ordered proposed commands, validation verdict and reason, accepted command IDs, target execution or pending item, catalog or policy versions used when relevant. |
| Admission and conduction | Originating turn and command, selected execution, identity, revision and contract snapshot, agenda link and first conduction. A duplicate command resolves to its prior result. An admitted run with no first step is recoverable as such. |
| Agenda and context | Transition with old and new focus, relation to the suspended or resumed run, supersession or cancellation, exported entry and typed reference, source execution and version, observed time and validity. |
| Presentation | Message ID, related task and pending item, text or evidence reference, and a delivery receipt recording the reported portion and whether presentation completed or was interrupted. Record an unknown position explicitly. Audio stays with the channel adapter. |
| Acknowledgment and progress | `task_acknowledged` (run, AOP, text) once per long task before its first step; `progress_reported` (run, milestone, the checkpoint event that supports it, text); `status_reported` (run or none, the run's state, the loop's finished and total items when it is in one, text). A running run's abandonment is `run_abandoned` with `ponto_seguro`. Revising one status message in place belongs to the channel adapters (CNV-16). |
| Acts | Every answer, confirmation, refusal and abandonment recorded by a harness carries `aberto`, the identity of the item it answers (its call, step and iteration and how many items that address opened before it, which replay reproduces), and, in a conversation, `comando`, the command that produced it. |
| Authorization | Material values and applicable quote reference, presentation ID, pending item and its opening event, authentication challenge reference and result, explicit act and disposition. Keep credentials and challenge codes out of evidence and event payloads. |

These records are part of the 1d trail format. Under the single-format rule ([station.md](station.md#5-formats)), a station whose trail predates them is refused and replaced by a new station; code never reads both formats.

The text and voice adapters record `presentation_started`, then `presentation_delivered` or `presentation_interrupted`. An interrupted receipt carries a character count, an audio position in seconds or `desconhecido`. A run records `presentation_required` with the opening and presentation IDs and `presentation_receipt` for a complete delivery. The confirmation act cites that receipt. Replay verifies the receipt against the conversation and replays confirmation enforcement. `channel_measurement` records the channel, measured interval and milliseconds.

Charge investigations preserve the transaction identity and date, source passage and version, and the testimony as findings with distinct origins. The supplied testimony also has its own `answer_accepted` and value metadata in the execution trail.

### 3.4 Learning

`learning_event_captured` records the capture of an intervention, extension or conversation event for the learning engine; proposals themselves live in their own tables.

## 4. Observations and evidence

An **observation** is the recorded result of a contact with the world, stored in `attempt_finished` or `investigation_action_executed`, with the typed output and its evidence.

| Effect | Evidence |
|---|---|
| API, file | Gateway request and response, source address and time; for files, hash, page and line. |
| Browser | Per action: address, time, screenshot and page content. |
| Model and agentic | Instruction, data sent, guardrails in force, raw output, validated output, model and resource. |
| Retrieval | Query, results with source, passage, date and authority. Under the conversation evolution, record the applied source scope and selected passage identifiers and versions for retrieval relied on by the AOP. |
| Skill | Skill version, inputs, outputs, sandbox log. |

Third parties' personal data outside an integration's contract are never stored in its typed output.

## 5. Effective revisions

Every step event points to a `revision_id`. A published revision enters the table the first time it is used; a local adjustment or an extension creates a new revision linked to the published one; a test run uses a `candidata` revision, recorded under its own identifier even when its content equals the version later published; investigations and plans are revisions of ephemeral AOPs. The `line` of every event refers to the canonical text of **that** revision, so the auditor opens the exact text of every step without Git.

## 6. Conduction

Only one command conducts a run at a time. Conduction is a file lock (`conducao/<run>.lock`) released by the OS when the process ends; it is not a record, never enters the database or replay, and recording an event does not need it.

## 7. Chain of custody

| Type | When | Data |
|---|---|---|
| `backup` | After writing a backup. | File name, manifest hash, secrets included, counts. |
| `restore` | After restoring. | File name, manifest hash, backup date and machine, restore machine, secrets restored, checks. |

A restored station receives the origin's custody table and appends its `restore`.

## 8. Queries

Events of a run in order; recorded result of a step by `(call, step, iteration)`; waiting calls with reason and who must act; interventions and authorizations of a run; timeline of a call with lines; revisions used and their steps; totals of time, attempts, model calls and tokens; a conversation with its instances; masked past-case summaries for knowledge search.

The execution view and audit summary use the same interpretation of a run. Each audit summary derives state, calls, revisions and interventions from one read of that run's events.

## 9. Replay

Replay reapplies an execution's logic over what was recorded (AUD-04).

### 9.1 How it works

1. `replay` builds the executor's interpreter over an in-memory trail with these substitutions:
   - the blueprint source is the `revisions` table: each call starts with the revision it used; adjustments and extensions apply at the same steps;
   - every integration port returns the recorded observation for that attempt; agentic integrations return their recorded outputs; investigations re-walk their recorded actions;
   - human and customer acts are reapplied in recorded order: answers (including refused ones), confirmations, gate releases, window releases, retries, authorizations;
   - catalog contracts come from the snapshot recorded at `run_started`;
   - deadlines expire when they expired in the trail; replay reads no clock.
2. Local functions, conditions, choices, derivations and classifications are **recomputed**.
3. At each step, replay compares written fields, partial marks, branching, classification and outcome against the record. It also compares each call's outcome and the run's final state and outcome.
4. A replayed call matches the recorded call in the same place: same parent, step, iteration and item position.
5. An open run can be replayed. Replay stops a step at its recorded wait or at the exact integration attempt that started and was still in progress. It shows the step as `em_aberto` and compares the original and replayed run states.

`replay` never imports adapters, the gateway or agency.

### 9.2 What the auditor sees

Per step: AOP, version and effective revision; the Structured Portuguese line with neighbors; values read and written with metadata; attempts with evidence; the decision and who took it; agency records when present; and the comparison: `confere`, `diverge` (with the difference), `outra_versao` (a local function changed version since the run) or `em_aberto`. Navigation follows the process harness's follow mode.

### 9.3 Divergence

A divergence means the recomputed logic does not reproduce the record: replay shows the step and the difference and continues with the recorded value. Causes: a local function changed without a version bump, or a function that is not pure. A step computed by a different function version is `outra_versao`, listed apart. A recorded step replay did not redo, a step replay concluded that the trail lacks, a missing observation for an attempt that should have finished and a human act that could not be reapplied are divergences.

### 9.4 Counterfactual replay

A **candidate** runs again over the inputs of a recorded call, in controlled mode, in a temporary copy of the station ([learning.md](learning.md) §7). Counterfactual results are evidence of a proposal, never part of the original execution's record.

### 9.5 Limits

Local functions are the station's at replay time; that is what the comparison checks. A lost attempt on an integration with `conferir` or `pedir_conferencia` paused the step in the run; replay reports it as a divergence. When a limit paused a step inside a parallel loop, arrival order can make replay reach the limit on another item.

### 9.6 Conversation reconstruction [1d]

Reconstruct a conversation from the accepted text turns, interpreter decisions, command results, focus transitions, typed context references, presentation receipts, and linked runs. Check the ordering and target of each admitted command, the completed or interrupted extent of each presentation, and the act that authorized any effect. Each linked run also replays under §9.1. Use recorded model results and channel receipts to reconstruct the conversation.

## 10. Tests

Triggers refuse changes on every table; the SQLite and in-memory trails pass the same contract tests; conduction is exclusive and released on close; replay matches for: a flow without pauses, refused and accepted answers, parallel loops, a waiting run, pause and retry, expired deadlines, local adjustments, gates, an investigation and an extension, and a conversation's instances; a changed local function diverges in one step and replay continues; replay runs with the network off and without `base/`; at the end of every acceptance scenario, every recorded execution replays and matches.

**Conversational evolution [1d].** Reconstruct a conversation after interrupted presentation and explicit task resumption. Verify that recovery across admission and focus changes preserves command identity and reports a write by its recorded attempt. Verify that a station with a phase 1c trail is refused by current code, with the formats found and expected.
