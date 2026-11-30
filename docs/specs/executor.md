# Spec · Executor

The executor follows a blueprint from trigger to outcome. Module: `executor`. Blueprint format in [blueprint.md](blueprint.md); trail in [trail.md](trail.md); integrations in [integrations.md](integrations.md); agency in [agency.md](agency.md). Requirements: EXE-01 to EXE-12, AOP-04, AOP-05, AOP-08, AGT-03, HUM-01 to HUM-06, AUD-02.

## 1. Principles

1. **Blueprint and ports only.** The executor reads no Structured Portuguese, compiles nothing and knows no concrete integration. It accepts text and other typed values through the AOP contract. Channel adapters handle voice capture, transcription, synthesis and playback.
2. **The trail is the memory.** The executor keeps no state between processes; everything it needs to continue is in the trail.
3. **Resume is replay over what was recorded.** To continue, the executor walks the blueprint from the start, uses recorded results for completed steps, and executes for real from the first step without a result. Audit replay uses the same mechanism and never executes for real.
4. **Deviations are revisions.** The executor follows the published revision. Local adjustments and instance extensions reach it as recorded effective revisions; it applies them, never creates them.

## 2. Ports

| Port | Use |
|---|---|
| `BlueprintSource` | Revisions of the initial AOP, of callees and of ephemeral AOPs (`inst/...`). |
| `TrailPort` | Record events and evidence; read the run's history; take and release conduction. |
| `IntegrationPort` (one per channel) | Execute an action and receive an observation. |
| `AgencyPort` | Request a diagnosis or a plan; receive the recorded result ([agency.md](agency.md)). |
| `GatePolicy` | Decide whether a gate opens before a step (supervision). |
| `Clock` | Time and waits. |
| `StepObserver` (optional) | Read-only hook before each step that has not started (follow mode). |

The executor also receives the **contracts** (field types, data classes, validity, integration contracts, guardrails), already read from the catalogs by whoever builds the dependencies.

## 3. Runs, calls and state

- A **run** starts with an AOP identifier, a version, inputs, the actor (user and role, or customer identity), the channel, the data mode and the supervision mode.
- At start, the executor resolves every compatible call in the call tree to its homologated version and records the resolution in `run_started`, with a snapshot of the catalog contracts (as evidence) and the code version.
- Each AOP invocation is a **call** with its own identifier; the initial AOP is the root call; each `para cada` iteration is a child call.
- Each call has a **state**: a map from field name to value with **metadata**: origin (step, call, actor or conversation context), observation time, validity and partial mark. It starts with the declared inputs only.
- On `devolver`, the call returns only its contract outputs; everything else is discarded.
- A step's address is `(call, step id, iteration)`. A completed call is never walked again; its recorded outcome and outputs are used.

### 3.1 Run admission and conduction [1d]

The execution service offers two operations. **Admission** validates the run contract and records the execution with the root call, actor, selected revisions, resolved compatible calls, contract snapshot, inputs and deferred fields. **Conduction** advances an admitted run to an outcome or a wait under the existing run lock and supervision policy. Admission runs no AOP step. The conversational harness validates the turn before operational input resolution. Any lookup needed during resolution is a subsequent cataloged action subject to the same access checks.

For the conversational harness, admission is recoverable by conversation, turn and command identity. The harness links the admitted run to its agenda before the first step. A restart between admission and agenda linkage recovers that run instead of admitting another one. An already admitted command keeps its selected version and actor. The trail distinguishes an admitted run that has yet to advance from a conducting run. The usual procedural and Studio start operations compose admission and conduction so their callers still receive the first wait or outcome from a start.

An input the requester does not give takes its field's `padrao` at admission, recorded with origin `padrao` ([catalogs.md](catalogs.md) §2); the harness never asks for it.

**Abandonment at a safe point.** A requester may abandon a run that attempted no write while it waits or while it runs. An abandonment of a waiting run answers its open item. An abandonment of a running run is recorded with `ponto_seguro`: the conductor checks for it before starting each step, including the steps of parallel iterations, and stops there; a step already started finishes, and the run then closes as `abandonada`. Replay stops the run at the same point, before the first step the original did not start.

## 4. Construct semantics

| Construct | What the executor does |
|---|---|
| Sequence | Runs the steps in order. |
| `action` with `op: compute`, `assign` | Computes locally (functions port), validates the output, writes it. |
| `action` with `op: invoke`, `retrieve` | Follows the external action cycle (§5). |
| `interpret`, `assess` | Invokes the agentic integration through `IntegrationPort` with only the declared data and the guardrails in force; validates the typed output; follows the external action cycle. |
| `plan` (declared) | Asks `AgencyPort.plan` for a compiled plan within the declared capabilities and limits; records it; waits for authorization (§9); runs it as an ephemeral call; writes the `devolve` fields. |
| `diagnose` (declared) | Asks `AgencyPort.diagnose` within the declared sources and budget; writes the `Diagnostico`. |
| `if` | Evaluates conditions in order, runs the first true branch, records `branch_taken`. |
| `switch` | Evaluates the expression, records value and case in `branch_taken`, runs the case's body; an unmatched value runs `otherwise`. |
| `loop` | Runs the block, evaluates `until`, repeats until true or `max_iterations`; at the cap applies `on_exhausted`. |
| `foreach` | Creates one child call per item up to `max_items`, in list order; collects in source order (§11). |
| `interrupt` | Pauses the call and waits for a valid answer (§8). |
| `confirm` | Pauses the call and waits for the requester's explicit confirmation (§8). |
| `checkpoint` | Records the full call state with the checkpoint name. |
| `call` | Checks scope, creates the child call with the declared inputs, and on completion writes its outputs to the caller's state. |
| `return` | Checks the mandatory outputs and ends the call with `concluido`. |
| `end` | Ends the call with the given outcome. |

### 4.1 Expressions and values

- In a condition or argument, an identifier is a field when its root is in the step's `reads`; otherwise it is an enumeration value.
- Reading a field in `reads` that is not in the state is a contract error. A missing member of a record is missing; the executor never infers it.
- Every value written is checked against the field's type in the catalog contracts (including `texto` formats).
- Outputs of integrations, functions and calls go to `writes` in contract order.

### 4.2 Freshness

Before a step reads a field whose type declares a validity, the executor checks the value's age:

- **Fresh:** the read proceeds.
- **Stale, produced in this call by a read-access action:** the executor reruns that action (a *refresh*, recorded as `value_refreshed` with old and new values) and proceeds with the new value.
- **Stale, received as input or from the conversation context:** the value is treated as missing; in a harness, input resolution asks again (see the harness specs); otherwise the call pauses for the operator.

### 4.3 Conditions and invariants

- A step's `precondition` is evaluated, with fresh values, immediately before its first attempt; failing it is a control violation (§6).
- A `postcondition` is evaluated after each attempt's output validation; failing it fails the attempt.
- Invariants are evaluated after each step whose writes they read, once all their reads are resolved; failing one is an unexpected result (§6).

## 5. External action cycle

1. **Scope.** The integration's resource must be in the current call's `scope.resources`; otherwise the action is refused and the run fails with a scope error.
2. **Inputs.** Validate against the integration contract.
3. **Freshness and precondition** (§4.2, §4.3).
4. **Gate.** Ask `GatePolicy`; if a gate opens, wait for its release (§8.3).
5. **Record the start** of the attempt with inputs, timeout and idempotency key. The key is deterministic: run, call path, step id and iteration; it is the same across attempts and restarts.
6. **Invoke** the port with the timeout.
7. **Record the result:** observation, evidence, duration, characters and tokens.
8. **Validate** the output against the contract, run guardrail verifiers on model outputs, and check the postcondition.
9. **On failure, timeout or rejection,** repeat from 4 until `attempts`; when exhausted, classify (§6).

An exception raised by an adapter counts as a failed attempt. A local computation has no attempts; it records only step start and end with the function version.

A write whose result is uncertain follows the integration's `resultado_incerto` before any new attempt: `conferir` checks the effect through the integration's verification, `repetir_com_chave` retries with the same key, `pedir_conferencia` pauses for a person.

An observation with result `assistencia` (a browser needs a person in the window) is not a failed attempt: the executor opens an assistance request with reason, address and resume point; the call waits until the operator releases the window, then the step gets a new attempt cycle that starts at the resume point.

## 6. Failure classification

When a step cannot complete through its published handling, the executor classifies the failure deterministically before doing anything else:

| Class | Recognized by | Handling |
|---|---|---|
| **Missing input** | A required input or read field is missing, invalid for its type, ambiguous, or stale without refresh. | Input resolution: the harness asks the requester or the operator; outside a harness, the call pauses. |
| **Transient failure** | Timeout, unavailable resource, rate limit, gateway 5xx, lost attempt. | Bounded retry with the attempts left; when exhausted, the declared `on_exhausted`. |
| **Control violation** | Scope refusal, failed precondition, guardrail rejection after attempts, data-class or authorization refusal, attempt to bypass a confirmation. | Block: the call pauses with the violation recorded; never reaches agency. |
| **Insufficient permission** | The integration answers with a permission refusal, or the actor lacks the authority level. | Escalate to the role that holds the permission; the call waits. |
| **Unexpected result** | Output outside the contract, failed postcondition, failed invariant, or an error the integration's contract does not declare, repeated identically across attempts. | Emergent agency (§7). |
| **Genuine gap** | The procedure has no path for the situation: the operator asks the agent for a path on a call paused by its own handling or waiting at an interrupt (`aopkb lacuna diagnosticar`). A call blocked by a control violation never qualifies. | Emergent agency (§7). |

The classification, its evidence and the rule that produced it are recorded in `failure_classified`.

## 7. Emergent agency

1. The executor records `gap_detected` with the call, step, class and evidence.
2. If the AOP's agency policy is `desligada`, or the run's channel does not allow emergent plans, the call pauses (`aguardando_retomada`) with reason `lacuna`.
3. Otherwise it asks `AgencyPort.diagnose` with the instance context, the gap and the AOP's investigation budget. The investigation runs and is recorded as an ephemeral AOP ([agency.md](agency.md)).
4. It asks `AgencyPort.plan` with the diagnosis, the scope ceiling (`agencia.capacidades`), the candidate splice points (the failed step, or an enclosing call step on the route) and the limits. Agency returns a compiled plan or, after its attempts, a conclusion that no plan fits.
5. With a plan: the call waits for authorization (`aguardando_autorizacao`) at the authority level in `agencia.autorizacao` (§9). Without a plan: the call pauses with the diagnosis for the operator.
6. Once authorized, the plan is registered as an instance extension: a new effective revision of the call at the splice point (origin `extensao`) whose replaced step becomes `call inst/<run>/ext-<n>`. The executor runs the ephemeral call. If the splice point is an enclosing call step, the replaced child call ends with the system outcome `substituido`.
7. The extension's outputs are written as the replaced step's writes, or its outcome ends the replaced call; execution continues from there.
8. A genuine gap for which agency finds no plan leaves the call waiting as it was (at its question or pause), with the diagnosis on record.

Every step of this flow is in the trail. The official revision, plan revisions, authorization, extension and the path actually taken remain separate records.

## 8. Human acts

### 8.1 Interrupts

1. The executor records question, shown fields, expected fields, choices and authority level; the call is `aguardando_resposta`.
2. An answer arrives in the trail with actor and values.
3. The executor checks that the actor's active role holds the authority level (or that the actor is the requester), and validates values against their types and `choose_from`. An invalid answer is refused and recorded; the call keeps waiting.
4. Accepted, it writes the fields and continues. If the deadline passes first, it applies `on_timeout`.

**Deferred inputs.** A run started by the conversational harness may leave inputs for the requester (`deferred` in `run_started`). When a step of the root call first reads deferred inputs that have no value, the executor opens a requester interrupt for exactly those inputs, at the address `<step>~entradas` next to the step, with `entradas` marked. The accepted answer is validated against the inputs' types, written as inputs (invariants checked) and recorded as that address's `step_finished`; on resume it is applied before the step, so a later step never asks again. Replay releases the answer like any other.

**Abandonment.** The requester may give up a run that has attempted no write (`run_abandoned`, an act). The run then finishes with outcome `abandonado` and state `abandonada`; nothing of the AOP's own outcomes is claimed.

### 8.2 Confirmations

The call is `aguardando_confirmacao` with the shown parameters. Only an explicit confirmation act of the requester (and the channel's strong confirmation when `authenticate` is set: a signed-in operator is authenticated by the session; a customer when the channel verified the one-time code) continues; a refusal applies `on_rejected`; expiry applies `on_timeout`. No other message is a confirmation.

**Exact pending acts [1d].** Answer, refusal and confirmation acts identify the opening event as well as the run, call, step and iteration: `aberto` is the item's address with the count of items that address opened up to it, an identity replay reproduces. An act that cites another item is rejected (`answer_rejected`, `confirmation_rejected`). The executor checks this identity, the actor's authority, the applicable deadline and the typed payload before accepting the act. If the current item has been replaced, expired or closed, record the refusal without advancing a different item. Compatible callers that specify a call can resolve it to the current pending item and submit its exact identity. A conversation confirmation cites the delivered presentation of the current material fields and binds authentication, when required, to that same presentation. The procedural operator presents those fields using the operator interface and authenticates through the existing role and session checks.

**Material values [1d].** Confirmation covers the values presented, including an applicable fee and total when they determine the effect. Before a write, check that the confirmed values and any operation-specific quote are still valid. A change that affects the terms requires a new presentation and act. The write service must reject a stale quote or material mismatch where it is the authoritative source and the terms can change between validation and the write. A run that already attempted a write follows the integration's uncertain-result handling before issuing another effect.

For a confirmation that shows fields from a validity-bearing record with its own `valida_ate`, the executor reruns the producing read and compares the quote identity, expiry and displayed values. It uses the observation time reported by the read service. It checks when presenting the confirmation, when the confirmation is pending and before attempting a write that consumes the quote. A change creates `confirmation_invalidated` and a new `confirmation_requested` at the same address with a new `aberto`. The closure records the authorized display. Replay uses the recorded quote observations and checks the same presentations and closures. A declared write error that matches a declared refusal outcome ends the call with that outcome. For Pix, the write integration uses `cotacao_recusada` at the effect boundary.

A customer confirmation on a transport that records delivery cites both `aberto` and the latest presentation ID for that opening. The executor checks the receipt before accepting the act. A code challenge is issued only after complete delivery and retains the same presentation identity.

### 8.3 Gates

When `GatePolicy` opens a gate before a step, the executor records `gate_opened` with the step, its line and what it will read and do; the call is `aguardando_liberacao`. A release by an authorized actor (`gate_released`) continues; a stop leaves the run waiting. Gates are events, not steps: they never change a step's result.

### 8.4 Local adjustments

The executor does not validate adjustments; `studio` does ([learning.md](learning.md)). Before each step, the executor reads the adjustments recorded for the call; from the step where an adjustment takes effect, it uses the adjusted revision for that call. Completed steps keep the revision they used.

### 8.5 Retry

A retry act on an `aguardando_retomada` call records `retry_requested` with the actor; the step runs again with a fresh attempt count. Previous attempts stay in the trail. After a pause caused by a limit, a retry releases one new attempt cycle beyond the cap, recorded with who released it.

## 9. One-off authorization

- The authorization request records the plan (blueprint and canonical text), its compilation result, the diagnosis, the scope used and the authority level.
- An authorization act carries actor, active role, justification and, for a level with mode `all`, each required role by a distinct user. The executor checks roles and distinctness; the first authorizer cannot also be the second.
- A plan revision request returns the plan to agency; the new plan replaces the pending one, and both revisions remain recorded.
- A refusal applies the node's `on_rejected` (declared plan) or pauses the call with the diagnosis (emergent).
- An authorization has a validity: it applies only to that plan revision in that call.

## 10. Outcomes and propagation

- `concluido` comes from `return`; other outcomes come from `end` and must be declared.
- When a child call ends with an outcome other than `concluido`, its caller ends with the same outcome, unless the child is a `foreach` iteration: then the output list gets `{desfecho: <outcome>}` in that position and the other iterations continue.
- `substituido` is the system outcome of a call replaced by an extension; it never rises.

## 11. Parallel loop

- Iterations of a `foreach` with `parallel: K` run concurrently, at most K at a time, as asynchronous tasks in one process.
- Each integration's concurrency limit applies to the whole run; the executor uses the smaller of K and that limit. An attempt records its start only after obtaining a slot; its timeout does not count the wait for the slot.
- Child calls are created in list order before any runs.
- An iteration that waits (answer, confirmation, gate, authorization, assistance) frees its slot; the others continue.
- While any iteration works, the conducting command polls the trail every half second for acts from other terminals.
- The `foreach` ends only when every iteration has an outcome; if any waits, the loop's call waits too. The collected list keeps the source order.
- An error in one iteration ends the loop and cancels the others; a cancelled attempt is a lost attempt on resume.

## 12. Call and run states

| Call state | Meaning |
|---|---|
| `em_andamento` | A step is running. |
| `aguardando_resposta` | Waiting at an interrupt. |
| `aguardando_confirmacao` | Waiting for the requester's confirmation. |
| `aguardando_liberacao` | Waiting at a supervision gate. |
| `aguardando_autorizacao` | Waiting for a plan's one-off authorization. |
| `aguardando_assistencia` | A browser action waits for a person in the window. |
| `aguardando_retomada` | Paused after exhausted attempts, a limit, a blocked control or an unhandled gap. |
| `concluida` | Ended with an outcome. |

| Run state | When |
|---|---|
| `admitida` [1d] | Admitted (§3.1); no step has been conducted yet. |
| `em_andamento` | Some call is running. |
| `aguardando` | No call running and at least one waiting. |
| `concluida` | The root call ended; the run's outcome is the root's. |
| `falhou` | Scope error, blueprint contract error, or a function error. Not a business outcome. |

## 13. Running until possible

- A command that starts, answers, authorizes, releases or retries runs until the run is `concluida`, `aguardando` or `falhou`, then exits. There is no resident process.
- Only one command conducts a run at a time (a file lock released by the OS if the process dies). A second command records its act, invokes no port, and reports that another command conducts.
- The conductor sees acts recorded by other terminals and releases the waiting calls: inside a parallel loop by polling, otherwise at the end of each pass.
- The conductor evaluates answers and authorizations; the command that recorded the act waits a few seconds for the verdict and reports a refusal.
- An unexpected error of the executor itself ends the command without marking the run `falhou`; the run stays resumable.

## 14. Resume after restart

1. Read the run's events from the trail.
2. Walk the blueprint from the start; for each step with a recorded result, use it without invoking any port.
3. An attempt with a recorded start and no result is a lost attempt: record its end as failure `tentativa_perdida`; it counts as an attempt and follows the integration's uncertain-result handling with the same idempotency key.
4. A recorded result without the step's end is reused (approved attempt, accepted answer, granted authorization, expired deadline).
5. From the first step without a result, execute normally.

Consequence: every local function is a pure function of its inputs; time and randomness enter as recorded inputs.

## 15. Guardrails and limits

- In each call, the guardrails of the call's blueprint and of every call above it on the route apply. The executor gives the guardrails in force, with origin, to every model and agentic action, and runs their verifiers on the output with the attempt's input. A rejection fails the attempt; repeated rejections exhaust the attempts as a control violation.
- Each attempt has a timeout. The executor sums machine time, model calls and tokens per run; reaching the root's declared limit pauses the call (`aguardando_retomada`) and notifies the operator. Agency's investigation and plans are counted against their own budgets and recorded apart.

## 16. Trail

For each executed step: call, step id, line, effective revision, inputs with metadata, outputs, attempts, times, authorized resource, guardrails in force, gates, interventions, refreshes and classification. The event list is in [trail.md](trail.md).

## 17. Tests

- Unit tests use fake integrations, an in-memory trail, a fake agency and a test clock; the same tests run on the SQLite trail.
- A property test kills the process after every trail write, restarts, continues and compares the final result with an uninterrupted run, including parallel loops, gates and authorizations.
- The failure classification has a test per class and per recognizing rule.
- Freshness: a stale value produced by a read action is refreshed; a stale input becomes missing.
- An extension at an enclosing call step ends the replaced child call as `substituido` and the caller continues correctly.
- **Conversational evolution [1d].** Test a crash between admission and agenda linkage, repeated admission of the same command, explicit targeting of an item inside a loop, a stale or interrupted confirmation, and a quote that changes before a write. Verify that CLI and Studio starts still stop at the first wait or outcome, existing supervision and batches behave as before, and replay uses the same recorded acts and attempts.
