# Architecture and implementation simplification

Preserve the full functional scope while reducing duplicate decisions and making ownership of each rule clearer. The [roadmap](roadmap.md) remains the source for delivery order, status and acceptance scenarios. The [phase 1d plan](phase-1d-plan.md) covers the remaining delivery validation, including the headset walkthrough for delivery 5.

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
3. Re-run the controlled suite before editing implementation. The last recorded run had 166 passing tests. Record the test command, revision and any pre-existing failures for the working baseline. Keep the live headset walkthrough tracked against delivery 5.

**Acceptance.** The inventory provides a before-and-after check for every CLI entry point. Existing acceptance scenarios and the added coverage establish the baseline for subsequent slices.

### 2. Consolidate artifacts and shared reads

- Verify equality before choosing a canonical source for the two simulator data fixtures and the seed and demonstration AOP copies. Preserve the demo references, station initialization and any paths consumers rely on. Where a second path is needed, derive it from the canonical source or verify the copy mechanically.
- Reuse approved-answer loading and version selection across conversation and retrieval. Keep source eligibility enforced before ranking, with exclusions recorded. Check actor, channel, purpose and the destination model's permitted data classes.
- Compare the controlled backend and Simbanco for the shared banking rules, including balances, limits, quote expiration, fees and date windows. Use these comparisons to decide which rules merit a shared implementation. Preserve independent clocks, failure switches, simulated lost responses and the simulator boundary. A direct dependency between `aopkb` and `simbanco` would violate the current architecture.

**Acceptance.** A fresh station publishes the same procedures. The fixtures, source versions, restrictions and bank behaviors agree with the baseline in each mode, including deliberate differences.

### 3. Simplify confirmation, replay and conversation

- First share the interpretation of confirmation openings, invalidation and presentation receipts across the consumers of the trail. Keep the executor responsible for authorizing an effect. Preserve the bank's final quote check, and reconcile an uncertain debit by its original idempotency key before deciding whether another attempt is possible.
- Compare replay state explicitly alongside the outcome and per-step differences. Cover restart at the confirmation boundary, expired or changed quotes, an act or code from an earlier opening, and a debit whose response was lost.
- Then consolidate coordination of the conversational session across interactive text, `--turnos` and voice. Keep channel input, output and interruption mechanics in the adapters. Preserve background progress, attendant handoff, continuation, latency records and the link between a complete presentation and the confirmation it authorizes.

**Acceptance.** The execution and conversation replays agree with the baseline. Only a current, completely delivered confirmation can authorize its effect. Restart and lost-response cases produce the same outcomes and recorded effects in both harnesses.

### 4. Simplify publication and compiler boundaries

- Move catalog publication orchestration from the CLI into the Studio. Reuse the description and ordering of changes between proposal validation and publication. Keep ownership, approvals, authorship per artifact, regression, homologation and recovery from partial publication.
- Make the inputs and outputs of individual compiler passes explicit where doing so reduces shared state. Preserve syntax, diagnostics, signatures, compatibility checks and canonical output.

**Acceptance.** Direct and coordinated publication retain the same permissions, ordering, authorship and results. The compiler's reference cases still produce the same diagnostics and canonical blueprints. The service boundaries support the upcoming Domains work while leaving its scope and delivery order in the roadmap.

## 4. Validation for every slice

Compare the affected contract against the baseline. Run the affected tests, `uv run pytest` and replay checks, and repeat the relevant live scenarios whenever the change touches a live integration or channel. Record the evidence alongside the change. The demo is one validation path. The CLI inventory, specifications and regression cases cover the functionality beyond it.
