# Architecture and implementation simplification

Preserve the full functional scope while reducing duplicate decisions and making ownership of each rule clearer. The [roadmap](roadmap.md) records delivery order, status and acceptance evidence. This plan starts the repository-wide review after the acceptance of phase 1d.

## 0. Post-phase 1d review

Review the current system as a whole before making changes. Then implement one slice at a time, with the corresponding tests and documentation. Start with changes that are easy to verify. Address the boundaries that Domains will build on before starting phase 2.

### Reproducible starting point

- The phase 1d code baseline is `fd084d2`. It includes replay of an in-flight attempt (`3e00e17`) and grouped voice codes (`fd084d2`). The [roadmap](roadmap.md) records the live acceptance. The separate agency, learning and demo edits are outside this baseline.
- The [CLI inventory](../tests/fixtures/cli-contract.json) still matches. It covers 114 leaf commands across AOPKB, Simbanco and CNPJota. Preserve their arguments, defaults, roles, exit codes and text and structured output. Use the inventory for parser coverage and the [behavior contracts](#5-regression-baseline) for handler coverage, including recovery, backups, publication, supervision, adjustment, audit and replay.
- The [live acceptance](roadmap.md#phase-1d--conversational-evolution) covers headphones and speakers, interruption of the R$ 100 confirmation, one transfer of R$ 200, and conversation replay. Grouped codes also have an automated confirmation test and local microphone checks in pairs and trios, including an explicit leading zero. Use an isolated station for any repeated live check.
- A clean checkout at `fd084d2` passed 225 tests with `uv run --locked --extra voz pytest -o addopts='' -m 'not large and not live' -q`. The CLI inventory matched there as well. The 14 generated seed and demo copies matched their sources byte for byte in the initial review. A static import scan found no imports between the three applications.
- The working baseline reports 16 Ruff findings from `uv run ruff check src tests` and 85 mypy errors in 25 files from `uv run mypy src`. Record them as existing diagnostics for this review. Judge each slice by the contracts it affects and any diagnostics it changes.

### Prioritized work

| Order | Finding and proposed change | Risk and acceptance |
|---|---|---|
| 1. Baseline and reading path | The [start page](../README.md) presents the current architecture, checkout setup and paths to the guided demos. The [documentation index](README.md) and specs describe the delivered contracts. | Verified in a clean checkout. All three CLI parsers match the inventory and the controlled suite passes from the baseline. |
| 2. Shared version resolution and execution reads | [Registry](../src/aopkb/registry/index.py) and [Studio's candidate source](../src/aopkb/studio/studio.py) use one compatible-call traversal. Each source supplies its own lookups and overrides. [The execution view and audit summary](../src/aopkb/station/reading.py) use one read of the run's events. | The acceptance tests compare nested and pinned call maps, candidate overrides, successful and failed homologations, and audit JSON against the execution summary. They also verify that the summary reads events once and that it matches after backup and restore, with the expected custody entries. |
| 3. Repository contents and distribution | The supported setup uses the checkout. The current wheel includes the Swift helper, and initialization reads its seed inputs from the checkout. The [documentation index](README.md) links to the FAOP copy in the current references. Keep the 14 seed and demo copies under [their existing generator](../scripts/sync_seed_copies.py). Verify the archive's consumers before changing its layout. | The checkout smoke test created a fresh station, published 13 AOPs, and passed health checks for both simulators. Any later archive cleanup must preserve active references and verify generated copies byte for byte. Standalone distribution requires its own installation test outside the checkout. |
| 4. Conversation, voice and presentation | [The channel session](../src/aopkb/harness/conversation/session.py) owns the voice status and the terminal renders it. [Capture](../src/aopkb/harness/conversation/channels.py) passes pending code transcripts to the [confirmation parser](../src/aopkb/harness/conversation/confirmation_code.py) and uses the same numeric normalization for standalone six-digit transcripts. | Controlled acceptance covers chat, turn files, voice indicators, ignored sound annotations, interruption and grouped codes. Three existing microphone acceptance conversations replayed with all 33 executions matching. |
| 5. Agency, authorization and replay | [History](../src/aopkb/core/history.py) provides one reading of compiled and rejected plans and the starts of failed batches. The terminal shows both the rejection and the surviving plan from one trail snapshot. The executor preserves its authorization opening and replay releases later acts at the recorded batch boundary. | Controlled acceptance covers authorizing the surviving revision, retrying with the next revision number, distinct approvers and replay. |
| 6. Publication, compiler and operational boundaries | [Studio](../src/aopkb/studio/studio.py) shares draft compilation and dependent recompilation across publication and validation. [Publisher](../src/aopkb/registry/publication.py) identifies commits and records completion. Direct publication resumes interrupted AOP and catalog commits under the same station lock as coordinated publication. | [Verification](#8-publication-and-compiler-boundaries) covers ordering, permissions, authorship, interrupted publication, backup and restoration, canonical blueprints and compiler diagnostics. |

### Documentation as the current design

| Reader's question | Where the answer belongs |
|---|---|
| What can I run, and how do I start? | The repository start page and [documentation index](README.md) link to the supported setup, CLI reference and demos. Keep operator instructions in Portuguese and the technical specifications in their established language. |
| What does the system guarantee and who owns each rule? | [Intent](intent.md), [architecture](architecture.md) and the [module specifications](specs/). Describe current behavior in the present tense. Use the module and port names visible in the code, and distinguish implemented guarantees from future capabilities. Keep the rationale where it explains a current boundary. |
| How do I see each capability working? | [Scenario catalog](demos/demos.md), [guided demo](demos/roteiro.md) and [voice validation](demos/validacao-entrega-5-voz.md). Give each case a purpose, prerequisites, commands or speech turns, expected result and verification. The voice guide describes the model defaults, device choices and grouped codes as one operating flow. The AutoResearch scenario stays linked to long jobs in phase 4.4. |
| What is complete, and where is the evidence? | [Roadmap](roadmap.md) for status, remaining work and acceptance evidence. The checkpoints in this plan and Git record the implementation sequence. |

Reconcile the [open notes](notes.md) with the actual code, published seed and roadmap before incorporating any decision into a specification. Keep unresolved product choices visible for their planned phase. Where the manual mentions a command or flag the parser does not expose, distinguish the implemented interface from the planned scope and retain existing commands outside the demo.

## 1. Behavior to preserve

- Every registered command and option across `aopkb`, `simbanco` and `cnpjota`, including commands outside the demo. Preserve invocation, defaults, role checks, exit codes and output contracts. Inventory the CLI registrations alongside the [CLI specification](specs/cli.md) and record any discrepancies.
- The guarantees in [Intent](intent.md), including compilation and canonical AOP generation, supervision, authorization, resumption, idempotency, traceability, replay, learning, publication, backup and restoration.
- The responsibilities and trust boundaries in [Architecture](architecture.md). The compiler validates blueprints, the executor controls effects, channels handle interaction and replay uses recorded observations. Preserve the bank's independent checks at the effect boundary and the isolation of skills and simulations.
- The current AOP, blueprint, catalog, trail and backup formats. Treat a format change as a separate decision under the [station format rules](specs/station.md#5-formats).

## 2. Alternatives evaluated

| Approach | Assessment |
|---|---|
| Split the largest files first | Improves navigation. Moving code alone leaves duplicated decisions and can scatter responsibility across more modules. Extract code when the resulting boundary has a clear owner. |
| Redesign the executor and trail together | Offers a chance to unify state and events. It would require simultaneous validation of execution, recovery, authorization and replay. The current formats and interfaces make smaller changes easier to verify. |
| Refactor one responsibility at a time | Recommended. Compare behavior before and after each slice. Start with exact duplicates and work toward the areas where state, authorization and effects interact. |

## 3. Implementation sequence

### 1. Establish the regression baseline

1. Inventory commands, subcommands, flags, defaults and machine-readable outputs from the actual registrations and the specs. Include the simulator CLIs.
2. Add characterization coverage where a planned refactor touches behavior that existing tests leave uncovered. Give particular attention to user recovery, backup and restoration, local adjustment, compatible-version homologation and coordinated publication.
3. Re-run the controlled suite before editing implementation. Record the test command, revision and any pre-existing failures for the working baseline. Use the roadmap to locate the live acceptance checks.

**Acceptance.** The inventory provides a before-and-after check for every CLI entry point. Existing acceptance scenarios and the added coverage establish the [baseline for subsequent slices](#5-regression-baseline).

### 2. Consolidate artifacts and shared reads

- Verify equality before choosing a canonical source for the two simulator data fixtures and the seed and demonstration AOP copies. Preserve the demo references, station initialization and any paths consumers rely on. Where a second path is needed, derive it from the canonical source or verify the copy mechanically.
- Reuse approved-answer loading and version selection across conversation and retrieval. Keep source eligibility enforced before ranking, with exclusions recorded. Check actor, channel, purpose and the destination model's permitted data classes.
- Compare the controlled backend and Simbanco for the shared banking rules, including balances, limits, quote expiration, fees and date windows. Use these comparisons to decide which rules merit a shared implementation. Preserve independent clocks, failure switches, simulated lost responses and the simulator boundary. A direct dependency between `aopkb` and `simbanco` would violate the current architecture.

**Acceptance.** A fresh station publishes the same procedures. The fixtures, source versions, restrictions and bank behaviors agree with the baseline in each mode, including deliberate differences.

The [implementation and verification record](#6-artifacts-shared-reads-and-bank-parity) identifies the canonical files and the banking rules exercised in both modes.

### 3. Simplify confirmation, replay and conversation

- First share the interpretation of confirmation openings, invalidation and presentation receipts across the consumers of the trail. Keep the executor responsible for authorizing an effect. Preserve the bank's final quote check, and reconcile an uncertain debit by its original idempotency key before deciding whether another attempt is possible.
- Compare replay state explicitly alongside the outcome and per-step differences. Cover restart at the confirmation boundary, expired or changed quotes, an act or code from an earlier opening, and a debit whose response was lost.
- Then consolidate coordination of the conversational session across interactive text, `--turnos` and voice. Keep channel input, output and interruption mechanics in the adapters. Preserve background progress, attendant handoff, continuation, latency records and the link between a complete presentation and the confirmation it authorizes.

**Acceptance.** The execution and conversation replays agree with the baseline. Only a current, completely delivered confirmation can authorize its effect. Restart and lost-response cases produce the same outcomes and recorded effects in both harnesses.

The [verification record](#7-confirmation-replay-and-channel-sessions) covers the replay and the two recovery boundaries.

### 4. Simplify publication and compiler boundaries

- Move catalog publication orchestration from the CLI into the Studio. Reuse the description and ordering of changes between proposal validation and publication. Keep ownership, approvals, authorship per artifact, regression, homologation and recovery from partial publication.
- Make the inputs and outputs of individual compiler passes explicit where doing so reduces shared state. Preserve syntax, diagnostics, signatures, compatibility checks and canonical output.

**Acceptance.** Direct and coordinated publication retain the same permissions, ordering, authorship and results. The compiler's reference cases still produce the same diagnostics and canonical blueprints. The service boundaries support the upcoming Domains work while leaving its scope and delivery order in the roadmap.

The [verification record](#8-publication-and-compiler-boundaries) covers ownership, partial publication and compiler output.

## 4. Validation for every slice

Compare the affected contract against the baseline. Run the affected tests, `uv run pytest` and replay checks, and repeat the relevant live scenarios whenever the change touches a live integration or channel. Record the evidence alongside the change. The demo is one validation path. The CLI inventory, specifications and regression cases cover the functionality beyond it.

## 5. Regression baseline

Production baseline `61e95d182e889f2d972fccb0e6177e1f23092742`. The [registered CLI inventory](../tests/fixtures/cli-contract.json) covers 114 commands across the three entry points, with 100 in `aopkb`, seven in `simbanco` and seven in `cnpjota`. It records positional arguments, options, defaults, multiplicity, help flags and parser-level constraints, including the required exclusive switches on `simbanco falha`. The [contract test](../tests/test_cli_contract.py) reads the registrations before any handler runs. Review parser changes against the inventory with `uv run python -m tests.test_cli_contract | diff -u tests/fixtures/cli-contract.json -`.

### Spec comparison

| Area | Current contract |
|---|---|
| [AOPKB CLI](specs/cli.md) | Every command listed for the current phases is registered. `cockpit` is scheduled for phase 3. `conversa iniciar` accepts `--canal chat\|voz` with `chat` as the default. The table lists only `chat`. The parser inventory also records options omitted from the table, including `aop rascunhar --modo` and `responder --acompanhar`. |
| Station status and catalog validation | `estado` reports the station, published AOPs, executions, pending work, open proposals and custody. The separate change requests and attendant conversations mentioned in the spec are listed by their own commands. `catalogo validar` checks catalog coherence, including script references and source declarations. Its current validation does not load approved answers or conversation policies. |
| [Simbanco](specs/simulated-services.md#2-simbanco) | The clock, code and failure commands described in the spec are registered. The service commands are `servir`, `no-ar`, `situacao` and `parar`. The default port is 8791. `situacao` emits human-readable text and `no-ar` emits JSON. |
| [CNPJota](specs/simulated-services.md#34-commands) | The default port is 8790. `conta criar` requires an email at runtime, and `conta listar` requires none. `ingerir` is registered and exits 1 with an unavailable message. The spec describes ingestion and lists `backup` and `restaurar`, which have no registered CNPJota commands. `no-ar` and `situacao` return the same JSON health response. `parar` emits a diagnostic on connection failure and currently exits 0. |

The application exit codes for `aopkb` match the spec from 0 (success) through 5 (execution or verified replay failure). The CLI framework can also return 2 for argument syntax errors. Role selection and handler-level checks remain separate parts of the contract. The baseline exercises the owner and engineering checks on recovery, role and authority refusals in operation, an eligible operator's backup, and the approver check on coordinated publication.

### Machine-readable output

| Command or mode | Output on stdout |
|---|---|
| `aopkb estado --json` | Station object with `estacao`, `aops_publicadas`, `execucoes`, `aguardando`, `propostas_abertas` and `custodia`. |
| `estacao conferir`, `usuario listar`, `aop listar` with `--json` | Arrays of checks, users and published versions, respectively. `estacao conferir` returns 1 when any check reports a missing item. |
| `aop maturidade --json` | Registry maturity object. |
| `executar`, `responder`, `execucao ver` with `--json` | Run view with state, calls, pending items and outcome. Single-run execution and response use exits 4 and 5 for waiting and failure. `execucao ver` returns 0 for an existing run in those states. The `executar --lote` branch prints text rows even with `--json`. |
| `execucao listar`, `execucao pendencias`, `lacuna ver` with `--json` | Arrays of run summaries, pending items and gap events, respectively. |
| `conversa ver --json` | Conversation object with role-based masking, including context, instances, lines, measurements and findings. |
| `conversa listar`, `conversa latencias`, `atendimento pendencias`, `resposta listar` with `--json` | Arrays of conversations, measurements grouped by channel and measure, attendant pending items and approved answers, respectively. |
| `resposta ver`, `proposta ver`, `proposta validar`, `indicadores` with `--json` | Answer, proposal, validation report and indicators objects, respectively. JSON validation returns the report even when `ok` is false. With `--relatorio`, `indicadores` prints the file notification before the JSON object. |
| `proposta listar --json` | Array of proposals. |
| `auditar --json` | Run summary object, event array with `--trilha`, revision array with `--revisoes`, or conversation object with `--conversa`. The evidence branch returns file content or a human-readable reference. |
| `replay --json` | Run object with `execucao`, `confere`, `contagem`, `erro` and `passos`. Conversation mode emits `conversa`, `confere`, `problemas` and `execucoes`. With `--verificar`, a mismatch exits 5. |
| Other structured forms | `aop ver --blueprint` emits the stored blueprint as YAML. `integracao testar` emits the status line and, when present, the observation output as JSON. |
| `simbanco no-ar` and `cnpjota no-ar\|situacao` | JSON object from each simulator's `/saude`, including service, PID, port, data folder and service-specific health fields. |

### Characterization coverage

| Behavior | Evidence |
|---|---|
| Recovery | S1A-14 covers the folder owner and engineering checks, recovery without a session, attribution in user history, and the required password change. The test supplies the local login name so it can also run without a controlling terminal. |
| Backup and restoration | S1A-15 exercises CLI backup and restoration, rejected passphrase, exact secret recovery, custody records, clean session state and replay of a restored run. |
| Local adjustment | S1A-12 exercises `ajustar` success and refusal, JSON pending items after the adjustment, the effective revision on the current call and isolation from the next run. |
| Compatible versions | S1A-04 covers successful and failed homologation, the pinned caller, CLI reporting and resolution of the retained compatible version. |
| Coordinated publication | S1B-05/06 exercises CLI validation with JSON, refusal of a non-approver, ordered artifacts, approving authors, homologation and downstream use of the new version. |
| Simulator CLI contracts | The contract tests verify the parser inventory, real JSON health payloads through in-process HTTP and the current unavailable response for `cnpjota ingerir`. |

### Validation results

- The controlled suite at `61e95d1` passed 166 tests. With this baseline coverage, `uv run pytest` passed all 172 tests in 175.40 seconds, including acceptance replay checks.
- The new CLI contract test passes Ruff and `uv run mypy --follow-imports=silent tests/test_cli_contract.py`. Full `uv run mypy` reports 99 existing errors in production sources. Ruff reports an existing B017 in S1B-08 for a broad exception assertion.
- The headset walkthrough was open at this checkpoint. The [roadmap](roadmap.md#phase-1d--conversational-evolution) records the acceptance result.

## 6. Artifacts, shared reads and bank parity

The 13 demonstration AOPs matched their station drafts byte for byte. Edit the AOPs in `seed/rascunhos/` and edit the bank data in `seed/simbanco/dados.yaml`. Run `uv run python -m scripts.sync_seed_copies` to refresh the standalone files under `docs/demos/aops/` and `seed/controlado/dados.yaml`. The regression check compares file contents and the complete set of demo filenames. Keeping regular files supports direct downloads and lets each service initialize its own writable data folder. [Copy generation](../scripts/sync_seed_copies.py)

The conversation, CLI and knowledge adapter use the same reader for approved answers. Historical versions remain searchable and available by exact version. The current answer is the highest numeric version, including when version 10 sorts before version 2 by filename. The scoped index reads the eligible sources after checking actor, channel, purpose and destination model classes. The tests exercise all four exclusion reasons alongside an eligible result. [Version selection](../src/aopkb/knowledge/answers.py) · [Scoped retrieval tests](../tests/acceptance/test_fase_1d_cobrancas.py)

The controlled gateway and Simbanco each own their clock, state and final debit check under [architecture rule R12](architecture.md#4-dependency-rules). They share the banking examples through tests. The tests compare the fee and total, the available balance after retrying a lost response, the night-limit reset at 06:00, refusal of superseded or expired quotes, the statement period across a year boundary and the authorized charge history. The controlled clock stays fixed and Simbanco's adjusted clock advances with elapsed time. Each backend still applies its own failure switches and idempotency records. [Bank parity tests](../tests/test_bank_parity.py)

**Validation.** `uv run pytest` passed all 177 tests in 174.01 seconds, including fresh-station publication, replay and the 114-command inventory. A separate fresh station returned the pinned answer and policy listing through the CLI and ran `respostas.candidatas` and `respostas.orientar_cancelamento` in `ao_vivo` mode. Regeneration in a temporary directory reproduced all 14 derived files byte for byte. The project-wide mypy result remains 99 errors in 26 source files.

## 7. Confirmation, replay and channel sessions

The executor reads each confirmation's opening, invalidation and closure at its step address. After restart it uses the replacement recorded with the invalidation. The conversation and executor read the latest delivery receipt for the current opening. The executor checks the receipt as of the recorded act. Replay uses the same presentation events to check delivery order, text and the confirmation linked to the receipt. Run replay reports a divergence when the final state differs, alongside its existing outcome and step comparisons. [Confirmation history](../src/aopkb/core/history.py) · [Presentation history](../src/aopkb/core/presentations.py) · [Replay comparison](../src/aopkb/replay/engine.py)

Interactive text, turn files and voice use one session to resume the conversation, collect progress and attendant responses, and manage output. The channel adapters supply input and playback. Acceptance scenarios exercise interruptions in text and simulated voice, lost delivery on restart, a superseded code, changed and expired quotes, and both harnesses recovering one debit after a lost response by its original key. [Session](../src/aopkb/harness/conversation/session.py) · [Confirmation tests](../tests/acceptance/test_fase_1d_termos.py) · [Presentation tests](../tests/acceptance/test_fase_1d_presentations.py)

In separate temporary stations, the CLI completed a turn-file session, resumed from terminal input and verified the conversation's replay. In `ao_vivo` mode, Codex routed a social turn and the CLI recorded its complete delivery. A separate Simbanco process changed the fee on a procedural Pix. The executor opened a new confirmation, and one simulated debit posted after the fresh act. Both live replays matched. At this checkpoint local macOS synthesis and playback worked with `say` and `afplay`. The [roadmap](roadmap.md#phase-1d--conversational-evolution) records the complete voice acceptance.

`uv run pytest` passed all 183 tests in 186.08 seconds. The 114-command inventory matched and the project-wide mypy result was 99 errors in 26 source files, as in the preceding stage.

## 8. Publication and compiler boundaries

The Studio validates and publishes catalog changes for the active role. It returns the commit and the lists of published files and files owned by other roles. The CLI formats those results. The direct publication test verifies authorship and checks that a file staged by another role stays staged. [Studio publication](../src/aopkb/studio/studio.py) · [Direct publication test](../tests/acceptance/test_fase_1a.py)

Proposal validation and coordinated publication use the same ordered change descriptions. Publication can resume from Git commits identified by author, proposal and contents. The AOP version and homologations already recorded for its commit are reused. The acceptance scenario interrupts publication before the test artifact's commit and again during homologation. It checks commit identity, authorship, artifact order, homologation and use of the new AOP version by its caller. [Coordinated publication](../src/aopkb/studio/coordinated.py) · [Proposal acceptance test](../tests/acceptance/test_fase_1b.py)

Independent checks in temporary stations interrupted a file publication and an AOP publication after the Git commit and before the registry write. Both resumed with the original commit. A second publisher was refused while the station's publication lock was held. [Registry publication](../src/aopkb/registry/publication.py)

Name resolution returns the called AOPs for the dependent compiler passes, and the bounds pass returns the computed limits. A byte-for-byte comparison with `ca481b5` matched the 13 canonical blueprints from a fresh demo station and the rendered diagnostics and outputs for 45 compiler reference cases. [Compiler](../src/aopkb/compiler/compiler.py)

`uv run pytest` passed all 184 tests in 181.73 seconds, including acceptance replay and the 114-command inventory. Project-wide mypy reported 85 errors in 24 files.

### Post-phase 1d publication review

Draft compilation uses one Studio entry point. Proposal validation and homologation share the recompilation of a published AOP, using their own candidate or version override. Direct and coordinated publication use the same lock and commit recording. The AOP's publication entry is written after homologation and proposal recording, so retrying an incomplete direct publication reuses its version and the homologations already written. [Publication contract](specs/registry.md#21-resuming-publication)

Fault-injection tests stop direct AOP publication after the Git commit, after a homologation and after recording the linked proposal. They also stop catalog publication between its commit and its registry record. Retrying preserves the commit, authorship, homologations and unrelated staged files. An independent process exited after the Git commit. A backup taken at that point was restored to a new station, publication resumed with the same commit, and all six executions replayed. [Acceptance tests](../tests/acceptance/test_fase_1a.py)

Compared with `e90f7c0`, the 13 canonical blueprints and the output of 45 compiler cases are byte-identical, including diagnostics, their locations, signatures and computed limits.

The controlled suite passed 229 tests, including the 114-command inventory, simulator parity and the publication and replay scenarios. Ruff and mypy reported the same diagnostics as the baseline.
