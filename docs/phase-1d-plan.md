# Phase 1d plan · deliveries 3 to 5

Working plan for the remaining phase 1d deliveries: how each is built, in which order, and how to resume. The scenarios and their status are in the [roadmap](roadmap.md#phase-1d--conversational-evolution); the behavior they establish goes into the specs as each delivery lands. When the phase is `done`, this file is removed.

## 0. Resume here

- **Base.** `main` at `4b5d7b8` (deliveries 1 and 2). Each delivery gets its own branch off `main`: `fase-1d-entrega-3`, `-4`, `-5`.
- **Baseline.** 146 tests pass (`uv run pytest`); `uv run ruff check src tests` reports 17 findings and `uv run mypy src` 99 errors, all pre-existing. A delivery adds none.
- **Order of work in a delivery.**
  1. Scenarios: write them in the roadmap.
  2. Fixtures: simbanco, the controlled backend and the controlled model.
  3. Catalog and seed AOPs.
  4. Platform code.
  5. Acceptance tests in controlled mode, each scenario ending with replay of every recorded run.
  6. Roteiro section.
  7. Live run with Codex in a scratch station.
  8. Specs and glossary.
  9. Roadmap status.
- **Live checks.**
  - Run them in scratch folders with `AOPKB_HOME` and `SIMBANCO_HOME` set, using `uv run aopkb estacao demo <pasta> --publicar`.
  - Never touch the old project's processes, ports 8790 (cnpjota) and 8765 (gateway), or `~/.aopkb` and `~/.cnpjota`.
- **Conventions.**
  - Docs are in English, with no history.
  - AOPs, messages and the CLI are in Portuguese.
  - No backward compatibility: seed artifacts change in place, and old stations are replaced.
  - LLM agents may receive any data except secrets.
  - Commit and push only when asked.

## 1. Decisions taken

| # | Decision |
|---|---|
| D1 | Order: delivery 3 (CNV-18), then 4 (CNV-19), then 5 (CNV-16). |
| D2 | Every Pix is quoted before its confirmation. The fee is zero in the common case and R$ 10,00 for a Pix from the digital account (`CD-8765`). A confirmation with a zero fee does not mention the fee. |
| D3 | The seed `enviar_pix` changes in place. demos.md §5 and the roteiro's expected shapes (the §9 v2 above all) are updated with it. |
| D4 | Recurring charge, recognized: guidance only, through an approved answer on cancelling with the merchant. Not recognized: a dispute through the attendant, with the authorized evidence. No new write. |
| D5 | Voice: a simulated voice adapter for acceptance tests, and local voice on the Mac for the live demo (`say` and `afplay` for speech, `ffmpeg` for the microphone and `whisper-cli` for transcription; all three are installed). No cloud speech service. |
| D6 | Continuing a task after the conversation closes stays out of phase 1d. |
| D7 | Latency is measured and recorded per channel, with no numeric target in phase 1d. |

## 2. Delivery 3 · Current terms and fresh consent (CNV-18)

Scenarios S1D-12 to S1D-15, from SCV-05 and the CNV-18 part of SCV-10.

**Target behavior.** The confirmation presents the quoted terms. A question about them keeps the operation pending and asks for fresh consent. A quote that changes or expires never authorizes a write.

### 2.1 Fixtures

- **simbanco and controlled backend: `pix.cotar`** (read).
  - Input: account, key and amount.
  - It returns `CotacaoPix`: `id`, `tarifa`, `total`, `valida_ate`, plus the account, key and amount it covers.
  - The fee is R$ 10,00 from `CD-8765` and zero otherwise. The quote is valid for 2 minutes by the bank's clock.
- **`pix.efetivar` takes the quote.** It refuses with a distinct reason, before any effect, when the quote:
  - has expired;
  - does not match the account, key or amount;
  - has a total that differs from the instructed amount plus the fee.
  It debits the total.
- **Controlled switches.**
  - `cotacao:muda` returns a new fee on the next quote (terms change while the customer decides).
  - `cotacao:expira` makes quotes expire at once.

### 2.2 Catalog and AOP

- **Pagamentos catalog.**
  - Type `CotacaoPix` and field `cotacao_pix` (class `sigilo_bancario`, `validade: 2min`).
  - `pix.efetivar` gains the input `cotacao`, and its outputs carry `tarifa` and `total`.
  - Type labels: `tarifa: tarifa` and `total: total debitado`.
- **`enviar_pix` v1, changed in place.**
  1. Quote after the balance check. The balance check compares against `cotacao_pix.total`.
  2. The confirmation shows `valor, destinatario…, conta_origem.apelido, cotacao_pix.tarifa, cotacao_pix.total`.
  3. `efetivar` runs with `cotacao = cotacao_pix`.
  4. New outcome `cotacao_recusada (recusa)` for a write the bank refuses for its quote.
- **`chat.pix` confirmation.** It shows the fee and total in an optional segment. A zero amount counts as empty in an optional segment (D2): either the segment rule treats a zero `Dinheiro` as missing, or a filter such as `|se_positivo` does it. The filter is recommended because it is explicit.

### 2.3 Executor: confirmation bound to current terms

- **Recorded at closing.** `confirmation_closed` records the shown values (already in `confirmation_requested`).
- **Before a write.**
  1. Refresh the reads the confirmation showed that have a `validade` (the existing `freshen`).
  2. If a refreshed value differs from what was shown, record `confirmation_invalidated` with the changed fields.
  3. Reopen the same confirmation as a new opening at the same address. Its `aberto` count is new, so the old act and an old code cannot answer it.
  4. Present it again.
  Replay reproduces the refresh from the recorded `value_refreshed`.
- **At the effect boundary.** A refusal by the bank for the quote goes to `cotacao_recusada`, never to a retry with another quote.
- **Two alternatives, not taken.**
  - A language construct (`renovar`) for re-quoting.
  - An AOP loop around quote and confirm.
  Both put a platform guarantee into each AOP author's hands.

### 2.4 Conversational harness

- **New router act: a question about the terms** (`termos`, “Sim, mas tem tarifa?”).
- **Handling.**
  1. Refresh the quote of the pending confirmation, as the executor does before a write.
  2. Answer from the refreshed values with `chat.pix.termos`, a new text: “Este Pix tem tarifa de {tarifa}; o total debitado é {total}.” A zero fee gets its own text.
  3. Present the confirmation again and wait for a fresh act.
- **What the turn does not do.**
  - The “Sim” in that turn is never a confirmation (`confirmation_ignored`, already the rule for combined acts).
  - No code is issued in that turn. The strong confirmation's code is issued only after the fresh affirmative act.
  - A code issued for an invalidated presentation is dropped (`confirmation_code_dropped`).
- **Records.** `terms_question_answered`, with the quote it read.

### 2.5 Tests (controlled)

| Test | What it checks |
|---|---|
| S1D-12 | A Pix of R$ 100 from `CD-8765` presents a fee of R$ 10 and a total of R$ 110. From `CC-4321`, the confirmation does not mention a fee. |
| S1D-13 | “Sim, mas tem tarifa?” leaves the Pix pending and issues no code. The answer gives the fee and total. A fresh “Confirmo” issues the code, and the code completes one transfer of R$ 110 total. In the other branch, “Então não quero” leaves zero transfers. |
| S1D-14 | With `cotacao:muda`, the write is preceded by a new presentation and a new act; the old act and the old code are rejected. With `cotacao:expira`, the same. If the executor check is bypassed, the bank refuses a stale quote (`cotacao_recusada`), which proves the defense in depth. |
| S1D-15 | The operator in the process harness sees the same fee and total and the same invalidation. A restart between the quote and the confirmation presents the current terms. Replay matches. |

### 2.6 Live, docs and risks

- **Live.** A new roteiro section on the fee during confirmation, as customer C-1001 paying from the digital account. Also check that roteiro §8 and §10 still pass: the fee is zero from current accounts, so their texts do not change.
- **Docs.**
  - aop-language §4.5 (the quote in `mostrar`) and executor §8.2 (invalidation).
  - catalogs §3 (`cotacao`) and §10 (the `termos` text and the zero-amount rule).
  - conversational-harness §15.5, trail (new events) and simulated-services (quote fixture).
  - demos.md §5 (the Pix shape) and glossary entries (quote, material terms).
- **Risks.**
  - The learning demo (§9) drafts `enviar_pix` v2 from the changed v1; the expected shape in demos.md §5.2 must be updated with it.
  - The 2-minute validity could invalidate a confirmation during a slow live turn. That is acceptable, since the behavior is correct and visible. The live roteiro sets the simbanco clock.

## 3. Delivery 4 · Scoped retrieval in AOPs (CNV-19)

Scenarios S1D-16 to S1D-19, from SCV-07 and the CNV-19 part of SCV-10.

**Target behavior.** A customer asks about a charge they do not recognize.
- An investigation AOP finds the charges in an initial window, then in a broader authorized search.
- It retrieves a versioned source about the merchant's offer and forms a hypothesis.
- It asks the customer about the date the hypothesis implies, and records the customer's account as testimony.
- It ends in one of three ways.
Throughout, transactions, passages and testimony keep distinct origins.

### 3.1 Fixtures

- **Statement.** C-1001's statement gains monthly Spotify charges (R$ 21,90 on the credit card) from 10/05/2026, the first in the available history, to November.
- **Insufficient case.** C-1002 has one charge from an unknown merchant and no source about it.
- **`contas.buscar_cobrancas`** (read).
  - Input: customer, merchant, from and to.
  - It returns the charges with the period inspected and the first observed date. The bank limits the broadest history it serves (from 01/01/2026).
- **simbanco knowledge.**
  - Document `DOC-CAR-021`, version 2, effective 01/03/2026: Spotify Premium is free for 30 days for card customers, then charged monthly to the card.
  - An approved answer on cancelling a subscription with the merchant.

### 3.2 Catalog and AOP

- **Source `cartoes.ofertas`** in a Contas `fontes.yaml`.
  - Type `documentos`, authority `corporativa`, class `publico`, channels `processo` and `conversa`.
  - The retrieval integration declares its purpose: investigating charges.
- **Types.**
  - `Cobranca`.
  - `JanelaCobrancas` (charges, period, first observed).
  - `Achado`: finding, origin (`transacao`, `documento` or `relato_cliente`), evidence refs, source version or observation time.
  - Reuse `Hipotese` and `Avaliacao`.
- **AOP `contas.cobrancas/investigar_cobranca`** (channels `processo` and `conversa`). Inputs: customer, merchant, the customer's report.
  1. Initial window: the last 3 months.
  2. Checkpoint `cobrancas_encontradas`.
  3. Broader authorized search.
  4. `buscar` the offer source.
  5. Checkpoint `fontes_consultadas`.
  6. `avaliar` with the model: hypotheses from the findings only, each citing evidence.
  7. When a trial is plausible, ask the requester about an event near 10/04. The answer is recorded as a `relato_cliente` finding.
  8. `interpretar` the answer as `reconhece`, `nao_reconhece` or `incerto`.
  9. The three endings:
     - Recognized: the approved guidance answer (D4), outcome `concluido` with the findings.
     - Not recognized: an attendant handoff for a dispute, with the authorized evidence, outcome `encaminhado`.
     - Insufficient history or sources: state the limits, then the attendant handoff.
- **Channel.** The `chat` progress policy lists the investigation (delivery 2), so it is acknowledged and reports its checkpoints.

### 3.3 Platform

- **Evidence kinds in the trail:** observation, retrieved passage with source version, and customer testimony. `conversa ver` and replay show them apart.
- **Retrieval scope check.** Before ranking: source eligibility for the actor, channel, data class and the recipient model. An ineligible source is never returned, and the call records why.
- **Router.** The investigation's `descricao` must make retrieval pick it for “O que é essa cobrança…”. The customer's “Nunca assinei” travels as the report input.
- **No new language construct.** `buscar`, `avaliar` and the interrupts already exist; only scope enforcement and provenance are new.

### 3.4 Tests (controlled)

| Test | What it checks |
|---|---|
| S1D-16 | The initial window finds 3 charges (Sep to Nov) with its period, and the broader search finds the first on 10/05. Each is presented as a separate finding. |
| S1D-17 | The passage comes back with its source version. The question about 10/04 is asked, and the customer's account is recorded as testimony, never as a fact. |
| S1D-18 | The three endings, each on its own branch of the controlled model. |
| S1D-19 | Provenance is distinct in the trail and in replay. Operator parity: the customer's account is collected as a separate input with its origin. An ineligible source is refused. The 1c path without an approved answer still drafts for the attendant. |

### 3.5 Live, docs and risks

- **Live.** A new roteiro section on the recurring charge, run with Codex for `avaliar` and `interpretar`.
- **Docs.**
  - catalogs §8 (retrieval purpose and scope) and §9 (the guidance answer).
  - integrations §7 (scope enforcement) and conversational-harness §15.6.
  - trail (evidence kinds) and simulated-services (charges and offer document).
  - demos.md §8.3 (the follow-up decision, D4), roadmap (the open decision closed) and glossary (finding, testimony).
- **Risks.**
  - Live hypothesis quality varies. The AOP's postcondition (every hypothesis cites evidence) and the attendant path bound it.
  - Keep the model's input to the findings and passages; no free browsing.

## 4. Delivery 5 · Text and voice with interruptible presentation (CNV-16)

Scenarios S1D-20 to S1D-23, from SCV-08 and the CNV-16 part of SCV-10.

**Target behavior.** One conversational semantics in text and in voice.
- A new message during a presentation stops it.
- The harness records what was delivered.
- An interrupted confirmation never authorizes.
- Interim speech never changes a task.

### 4.1 Presentation model (harness)

- **Identity.** Every output is a presentation with an identity, its text and its parts.
  - `presentation_started`.
  - `presentation_delivered`, or `presentation_interrupted` with the delivered portion: a text boundary, an audio position, or `desconhecido`.
- **Router input.** The router receives the last presentation and its delivery state.
- **Interrupted presentations.**
  - A confirmation whose presentation was not delivered in full cannot be answered. The executor's `aberto` check gains the presentation identity: a confirmation act cites the presentation it answers, and it must have been delivered in full.
  - Material information whose delivery is unknown is presented again.
- **Late output** of an interrupted presentation is dropped.

### 4.2 Channel adapters

- **Text adapter.**
  - The CLI writes each presentation in timed chunks, with the pace set by the channel policy.
  - Input arriving during a presentation stops it at the current chunk.
  - Builds on delivery 2's single event loop.
- **Voice adapter, simulated** (tests). A scripted stream of speech onset, interim transcript, final transcript and playback positions, with controlled timing.
- **Voice adapter, local** (live, D5).
  - Speech: `say -o` to a file, played with `afplay`. The playback position comes from the elapsed time over the words.
  - Microphone: `ffmpeg -f avfoundation` capture with a simple energy-based speech detector.
  - Transcription: `whisper-cli` on each utterance, with a whisper.cpp model downloaded once into the station cache.
  - Speech onset during playback stops it.
- **Channel `voz`.** Its own conversation policies (brief texts, the same AOPs) and `aopkb conversa iniciar --canal voz`.

### 4.3 Measurements (D7)

- **What is recorded per conversation:**
  - time from a new input's onset to the stop of the superseded output;
  - time to the first useful response;
  - gaps between useful updates (with delivery 2's long tasks).
- **How to read them.** `conversa ver` shows them, and a small report command summarizes them per channel.

### 4.4 Tests (controlled)

| Test | What it checks |
|---|---|
| S1D-20 | Text. The R$ 100 confirmation is interrupted by “Pera, são R$ 200”: sending stops, the delivered portion is recorded and later fragments are dropped. The correction applies, and the complete R$ 200 confirmation is presented. An act citing the interrupted presentation is rejected. |
| S1D-21 | Simulated voice. Playback stops at speech onset, queued audio is discarded and the played position is recorded. An interim “são R$ 200” changes nothing; the final transcript applies. |
| S1D-22 | The same dialogue in text and voice reaches the same outcomes under the same controls. An unknown boundary re-presents the material information. |
| S1D-23 | The measurements are recorded for both channels, including delivery 2's expense query. Recovery after restart and replay of the presentation events match. |

### 4.5 Live, docs and risks

- **Live.** A new roteiro section on interruption in text and in voice, on the Mac with headphones.
- **Docs.**
  - integrations §10 (adapters) and conversational-harness §15.3 and §15.5.
  - executor §8.2 (presentation binding) and trail (presentation events).
  - catalogs §10 (pace and voice policy), cli (`--canal voz`) and glossary (presentation, delivery boundary).
- **Risks.**
  - Speaker echo triggers speech onset during playback, so the live demo uses headphones.
  - A router turn with Codex takes about 10 s, which is long for voice. This is measured and reported (D7), not optimized, in phase 1d.
  - The whisper.cpp model download (hundreds of MB) is done once, outside tests.

## 5. Across deliveries

- **SCV-10.** Each delivery covers its part of recovery and replay (CNV-16, 18 and 19), and the phase closes SCV-10 when the last part passes.
- **Regression.** Phase 1c and 1d scenarios, and roteiro §7 to §13 live, are rerun at the end of each delivery.
- **End of the phase.**
  - Every CNV-14 to CNV-19 scenario passes.
  - The roadmap marks phase 1d `done`.
  - This plan's lasting content is in the specs, and the file is removed.
