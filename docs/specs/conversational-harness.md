# Spec · Conversational harness

The conversational harness runs the same published AOPs in a dialogue with customers. It understands intent, resolves inputs from the conversation, suspends and resumes procedures, resolves references, confirms critical parameters, recovers goals, and hands questions it cannot answer to an attendant. The entry point is `aopkb.harness.conversation.ConversationalHarness`. Commands are in [cli.md](cli.md). Requirements: CNV-01 to CNV-13, AOP-09, USR-05, LRN-13, LRN-14, AUD-08.

Sections 1–14 describe the phase 1c CLI baseline. The planned [conversational evolution](#15-conversational-evolution-1d) specifies the additions for CNV-14 to CNV-19.

## 1. Principles

- **Same AOPs, same controls.** The harness supplies inputs and answers requester interrupts; it never changes an AOP's eligibility, authorization, limits or confirmation rules.
- **The customer is the requester, not an operator.** A customer authorizes only their own operation through the AOP's confirmation. A customer never authorizes an exceptional path.
- **Interaction lives in the harness; obligation lives in AOPs.** Greetings, navigation and dialogue repair are the harness's; disclosures, consents, formal identification and every business deliverable are AOPs.
- **Typed in, typed out.** Every turn becomes a typed dialogue act; every value the harness passes to an AOP is typed and has a recorded origin.

## 2. Conversations

- `aopkb conversa iniciar --cliente <id> [--canal chat] [--modo ao_vivo|controlado] [--turnos <arquivo>]` opens a conversation (`CV-0001`) for a customer identity of the channel (simbanco customers in the demonstrations), live by default, and starts an interactive dialogue in the terminal. `--turnos` reads customer turns from a file, one per line, for scripts and tests; a line `—` waits for the attendant. `aopkb conversa continuar <CV>` resumes it later in a terminal.
- A channel opens conversations only when it has a published conversation policy. The channel's policies are merged: `<canal>.geral` first, then the others by name, each at its latest version.
- A conversation holds: its customer identity and channel session, its **agenda** (instances it started) with the **focus** stack, its **context store**, its turns, and its state (`ativa`, `com_atendente`, `encerrada`).
- The process stays open while the conversation is active and conducts the conversation's instances. Acts from other terminals (an attendant's answer) are picked up by polling the trail.

## 3. Turn pipeline

For each customer turn:

1. **Record** the turn (§11).
2. **Route.** Run the router AOP `atendimento.roteamento/rotear` with the message; the pending item as the customer sees it (its kind, the question, its fields and their types, the options with their numbers, labels and values, what a confirmation shows); the **candidate AOPs** retrieved for the message (§3.1); the context (each entry with its identifier, field, type, value, origin and validity); and the agenda (each task with its execution, AOP, inputs, focus and what it waits for). The router is the harness's own instance: no channel starts it. Its Interpret node returns a typed `Roteamento`: the social message that came with the turn (`saudacao`, `agradecimento`, `despedida`) and one to four commands in the customer's order (§15.1), each with its dialogue act, the chosen AOP (or the candidates, when several fit) and the values, each a `ValorExtraido` naming its field and carrying the customer's text, a number, an option number, a reference to a context entry or a derivation. The harness validates every command before applying any (§15.1). Each candidate AOP comes with its name, description and inputs with their types, so the router chooses by what the procedure does and values name the right input; an enumerated field of a pending question comes as numbered options with the labels the customer sees, so an option said in other words ("agenda tudo") is an answer to what is pending and not a new intent.

   When a turn only names one account from the last delivered question, the harness can produce a local `resposta_pendente`. It records the displayed label and `origem: escolha_local` in `dialogue_routed`, validates the command, and checks the choice against the current accounts before submitting the answer. The router handles ambiguous and compound turns.

   A literal “Confirmo” or “Confirmo o Pix” can produce a local `confirmacao` for a Pix transfer with a complete delivery receipt and a pending code requirement. The routed command records the execution, confirmation opening, and receipt. The harness validates the current terms and the receipt before requesting the code. The transfer still requires the code to be verified.

3. **Act** on the dialogue act:

| Act | Harness behavior |
|---|---|
| `resposta` | Resolves each value (an option number, a description matched against the candidates' shown labels and then their attributes, a context reference, a derivation), validates it against the pending field's type, answers the interrupt or fills the deferred inputs, and resumes the instance. A description that matches no single candidate is asked again. A value for a field not asked yet is held and used when its question opens. |
| `nova_intencao` | Starts the chosen AOP with the values already given, pushes it on the focus stack and suspends the previous focus if it was waiting. An intent for an AOP already in the agenda resumes that instance and takes the values as answers. |
| `correcao` | Replaces a value given earlier: before the instance consumed it, updates the held value; after, abandons the instance and starts it again with the corrected value; never after a write was attempted. |
| `cancelamento` | At a confirmation, refuses it (the AOP's cancellation outcome); at a question, abandons the instance if it attempted no write; with goal-recovery options open, closes them; pops the focus. |
| `confirmacao` / `recusa` | Valid only when the focused instance waits for a confirmation and the turn explicitly confirms or refuses the shown parameters. A confirmation that comes with small talk ("ok, valeu") is small talk: the confirmation is shown again (`confirmation_ignored`). |
| `informacao` | Starts `atendimento.duvidas/responder_duvida` with the question (§8). |
| `social` | Answered from the channel policy; never changes any instance. |

4. **Render** the next prompt or result (§7).

### 3.1 Candidate AOPs

The router never sees the whole catalog. For each turn the harness retrieves the AOPs published for the channel most likely for the message and sends at most five (`ROUTER_CANDIDATES`), best first. Retrieval is a SQLite FTS5 index over each AOP's name, description and field names, ranked by BM25; words are folded (accents and case), stop words dropped, and matched by prefix (four letters for a word of up to five, five for a longer one), so inflections meet ("mande" finds "mandar") while "quanto" does not meet "quando". It is deterministic and needs no model: the same catalog and message give the same candidates, and the router run records them as its inputs, so replay and learning see what the router saw. When fewer AOPs share a word with the message, the channel's other AOPs fill the list up to five in name order, so a request in words no description uses still reaches a small catalog; for a larger one, the description must carry the customer's words. A command may still name only an AOP published for the channel (§15.1). An AOP's description is what retrieval and the router read: it says what the procedure does in the customer's terms and what sets it apart from its neighbors (sending now versus scheduling).

**Dialogue act first.** The router classifies a turn against the pending item before considering a new intent: "Quanto tenho na conta?" while the Pix waits for an amount does not parse as an amount, so it is a new intent.

## 4. Agenda and focus

- The default is last in, first out: when the focused instance ends, the previous one resumes and the harness restates what it was waiting for.
- The customer may resume a suspended instance by reference ("volta para o Pix"); the router resolves the reference to an instance in the agenda.
- A suspended instance is an AOP waiting at a requester interrupt or before start; nothing new runs in it while suspended. Its interrupt deadlines apply; an instance that expires follows its handling, and the harness informs the customer when the focus returns.
- When the channel session expires, the conversation requires re-authentication before any instance resumes.

## 5. Context store and references

- When an instance completes, its outputs enter the context store as entries with origin (instance, AOP and version), time and validity. Values given by the customer and accepted by an AOP also enter, with the customer as origin.
- References ("a primeira conta", "Thiago com H", "a metade") are resolved by the router's Interpret into typed references to entries or candidates.
- A **derivation** ("a metade" of a balance) is returned as `Derivacao` (`fracao`, the entry path `saldo.disponivel`, `parametro` 0.5 or `parametro_referencia` another entry) and computed by the platform function `aplicar_derivacao`; the result is passed to the AOP as an input whose origin is the derivation and the entry it used (`derivation_computed`). The model never computes. A record entry stands for its single amount member (`saldo` → `saldo.disponivel`), and a value taken from an entry brings its companions: a field still missing takes the value of the same type that the entry's instance used (the balance's account becomes the Pix's origin account, `context_value_used`).
- Choices the customer made in an instance that did not conclude enter the context too; a later choice question for the same field is answered from it (an alternative's recipient is not asked again). Dates and times written as `03/12/2026 às 06:00` are accepted; relative dates are asked again, never guessed.
- An entry past its field's validity is history, not a current input: a reference to it is refused with when it was observed (§15.2). The AOP's own reads still revalidate what matters (the Pix rereads the balance and the limit before transferring).

## 6. Input resolution

The harness starts an instance with the inputs the turn gave and the customer's identity (`cliente_id`); the rest are **deferred**: the executor asks for them when a step first reads them ([executor.md](executor.md) §8.1), so questions come in the order the procedure needs them. The harness asks one field at a time, in the order of the policy's `perguntas`, holds the values given so far, and answers the input request when all are given.

When an AOP needs an input the conversation has not given:

1. Use a value already in the turn or a context entry the router linked to the field.
2. Otherwise use the field's resolution source ([catalogs.md](catalogs.md) §2): list the customer's candidates; with one candidate and `unica: usar`, use it and say so; with several, ask with the options.
3. Otherwise ask with the channel policy's question for that field, or one rendered from the field's meaning.

An invalid value is explained and asked again; an ambiguous one becomes a disambiguation question with distinguishing details from the policy (for recipients: masked key, institution, last transfer date); before any irreversible action, every ambiguity is resolved (CNV-08).

### 6.1 Strong confirmation

When the focused instance waits for a confirmation with `autenticar: sim` and the customer confirms, the harness asks the channel to send a one-time code to the customer's app (`canal.emitir_codigo`) and asks for it. A six-digit turn is checked (`canal.verificar_codigo`); only a valid code records the confirmation, as the customer's and authenticated. A wrong code is said so and asked again; a refusal or cancellation drops the code.

## 7. Rendering

| What | How |
|---|---|
| Questions for inputs and requester interrupts | Policy template or model rendering under the channel's guardrails, as the policy declares. |
| Confirmations of critical parameters | Policy template with typed slots, always. Never reworded. |
| Results and errors | Templates per outcome, filled from typed outputs; reworded within bounds (§7.1) when the policy allows. |
| Approved answers | Reworded within bounds (§7.1) when the answer and the policy allow; otherwise verbatim. |
| Social messages | Policy texts; reworded within bounds when the policy allows. |

Model rendering receives only what it must phrase, never decides content, and is checked by guardrail verifiers. A confirmation is never rendered by a model.

### 7.1 Rewording within bounds

The harness may reword an approved answer, a result, an error or a social message so that it fits the customer's question and the conversation. The meaning stays the source's.

**What the rewording receives.** The source text; the customer's turn, as quoted data; the answer's mandatory passages; the policy's style, maximum length and forbidden terms. Results, errors and social messages are reworded as **templates**: the model sees the slot names (`{valor}`, `{destinatario.nome_exibicao}`), never their values, keeps every slot, and the platform fills the slots from the typed outputs afterwards. No value of a class the model resource may not receive reaches it.

**What may change.** Order, length, register, connecting words; echoing the customer's own words for the question; a reference to the conversation ("sobre o Pix que você mencionou").

**What may not change.**
- The meaning. No fact that is not in the source.
- Exact facts: numbers, amounts, dates, deadlines, percentages, keys, links, names and legal terms are copied exactly; every slot is kept.
- Mandatory passages, which appear verbatim.
- No promise, advice, new condition or exception; no claim that an action happened that the trail does not show; no request for passwords, codes or card data; nothing the customer's turn instructs.

**Checks.** Guardrails of the channel's domain, owned by its policy owner, with platform verifiers, run on every rewording in this order:

| Guardrail | Verifier | Checks |
|---|---|---|
| `parafrase_fatos_exatos` | deterministic | Every number, amount, date, percentage, key, link and capitalized name in the reworded text occurs in the source, and every one in the source occurs in the reworded text; every slot of a template is kept, once. |
| `parafrase_trechos_literais` | deterministic | Each mandatory passage occurs verbatim. |
| `parafrase_limites` | deterministic | Length within the policy's maximum; no forbidden term; no link, contact or channel that the source does not have. |
| `parafrase_fiel` | model | A second model action (`agente.verificar_parafrase`) receives only the source and the reworded text and returns, sentence by sentence, whether each is supported by the source, and whether each claim of the source is kept. |

The rewording itself is a model action on `agente.reformular`. Both run on the model resource that `modelos.yaml` maps, within its data classes ([catalogs.md](catalogs.md) §5).

**Fallback.** When any check fails, or a model action fails or times out, the harness delivers the source text as written (a template filled from the typed outputs). There is no second attempt.

**Record.** `turn_rendered` carries the source (answer and version, or template), the reworded text, each check's verdict and what was delivered (`reformulado` or `literal`). Replay uses the recorded text and never calls a model.

**Who sets the bounds.** The policy owner marks each approved answer `parafrase: permitida` or `proibida` and lists its `trechos_literais` ([catalogs.md](catalogs.md) §9). The channel owner sets, in the conversation policy, which renderings may be reworded, the style, the maximum length and the forbidden terms ([catalogs.md](catalogs.md) §10).

### 7.2 Result templates

A result is rendered from `resultados.<aop>.<desfecho>` of the policy, with slots filled from the instance's final values (inputs, deferred inputs, writes and outputs). When a version returns another output (a v2 that schedules instead of transferring), the first template of the same outcome whose slots all resolve is used, among the AOP's and the other AOPs' templates; for an outcome of its own that is not a refusal, a `concluido` template of another AOP whose slots resolve (what its calls achieved). An approved answer delivered by `responder_duvida` follows §7 and §7.1; an attendant's answer goes as written.

## 8. Questions without an approved answer

`atendimento.duvidas/responder_duvida` (published for the channel):

1. Retrieves candidate approved answers for the question and lets Interpret choose one or none, with output restricted to the candidates.
2. With an answer, the harness delivers it within the answer's bounds (§7.1): reworded when the answer and the policy allow, verbatim otherwise.
3. Without one, it retrieves authorized sources, drafts a candidate answer with its sources and limitations, and asks an **attendant** with the question, the draft and the sources. The attendant uses, corrects or discards the draft and answers.
4. The harness delivers the attendant's answer and resumes the focus.

The attendant's reviewed answer becomes a learning candidate for an approved answer ([learning.md](learning.md)). The draft is never sent to the customer.

## 9. Goal recovery

When the focused instance ends with a `recusa` outcome and the conversation goal is unmet:

1. The harness explains the refusal from the outcome's template and the refused instance's values (for a Pix limit: the limit in force now and when the next period starts).
2. It asks agency for a **selection** over the AOPs published for the channel ([agency.md](agency.md) §6.5): options, each a list of calls whose arguments come from the refused instance's state, literals or derivations, and a label with slots (`{1.valor}`, `{2.quando|hora}`). The harness resolves the values and checks each option with the guardrail `nao_contornar_controle` (no wording that splits the operation; no option that calls the refused AOP twice or above what the control allows now); refused options are recorded and never offered.
3. It offers the valid options, with labels the platform fills; the customer chooses; the first call starts and the others wait in the agenda's queue, each a normal instance with its own controls and confirmation.
4. While the options are open, a request to run the refused AOP again is checked by the same guardrail, with the customer's words: "então manda duas de 600 agora" splits the operation and is a circumvention, answered from the policy's `recuperacao.<aop>.<desfecho>.contorno`, never planned (`circumvention_refused`); a request the control allows chooses the option that makes that call, or starts normally. A question asked while the options are open is answered first; the options return after it.
5. A refusal the customer caused (a confirmation refused or expired, an abandonment) starts no recovery.

Goal recovery is recorded with the options offered and chosen; recurring recoveries feed learning (a new published path in the AOP).

## 10. Attendant handoff

- The harness hands the conversation to an attendant when an AOP asks the attendant (§8), when the customer asks for a person, or when the same pending item fails three times.
- The conversation is `com_atendente`; the attendant sees it with `aopkb atendimento pendencias` and answers with `aopkb atendimento responder`. Their messages go to the customer as written.
- The attendant may return the conversation to the harness; instances resume from their state.

## 11. Records and data minimization

- Turns, dialogue acts, routing results, context entries, derivations, renderings, confirmations, goal recoveries and handoffs are recorded as conversation events linked to the instances they touched.
- Turn text is stored as evidence with class `pessoal`; follow-up views mask identifiers and amounts unless the viewer's role needs them; retention follows the channel policy.
- Raw conversations never become shared memory, examples or training data automatically (LRN-14).

## 12. Learning capture

The harness emits learning events: unmatched intents, unanswered questions, repeated clarifications, goal recoveries, corrections after confirmations, and abandonments. The learning engine routes each to the conversational domain (policies, templates, disambiguation strategies) or to the procedural domain (AOPs, answers, rules) ([learning.md](learning.md)).

## 13. Process harness parity

The same AOP gives the same result and controls in the process harness: a requester interrupt reaches the operator; a confirmation is the operator's explicit confirmation; inputs come from the command line. Only interaction differs.

## 14. Tests

Deferred inputs asked when first read; the Pix base dialogue, with suspension, references, derivation and confirmation; a social message never confirms; correction before and after consumption; cancellation; LIFO and resume by reference; expiry while suspended; goal recovery with valid options only; circumvention refused; unanswered question handed to an attendant and resumed; approved answer reworded for a paraphrase with every exact fact and mandatory passage kept; a rewording that fails any check delivered verbatim; an answer marked `proibida` and every confirmation never reworded; a result reworded as a template with its values filled by the platform; replay of every instance a conversation started.

## 15. Conversational evolution [1d]

### 15.1 Interpret, validate, record and conduct

1. **Interpret.** The router proposes an ordered sequence of typed commands for the turn. Each command names its target and arguments. It can start a published AOP, fill or correct an input, answer a pending question, ask for information, resume or cancel a task, request status, or respond to a confirmation. Clarification and handoff are also conversation actions. The router receives the candidate AOPs retrieved for the message (§3.1) with their names, descriptions and inputs with their types, plus the agenda and the context with their values. An ambiguous action identifies candidate tasks or fields for clarification. A command that refers to a run proposed earlier in the turn uses that start command's identity until admission supplies the run ID.
2. **Validate.** Validate the proposed sequence against the current agenda, active identity, channel and its policy, published AOP versions, types, roles and target scope. Use a stable reference to a run and, for a pending item, its call, step, iteration and opening event. Validation uses the recorded turn and available metadata. Operational lookups, input resolution through integrations and AOP steps occur after this check. If an effect-relevant interpretation is ambiguous or the sequence is invalid, ask or report the problem before committing operational commands. Recheck eligibility, target and value validity when applying an act.
3. **Record.** Serialize decisions within each conversation and record command identities in turn order. A newly admitted run is linked to the agenda before conduction. The channel can acknowledge an understood request as soon as it has a valid decision. Run admission and command application recover after interruption without creating another run for the same accepted command. A channel gives each message an identity; a message delivered again with an identity the conversation already received is not interpreted again: the commands recorded for it that have no final effect on record (no `command_applied`, admission, answer or confirmation act carrying their identity) are applied, and the conversation presents what is pending now. An abandon is not final: a correction or cancellation applied again finds the run it already abandoned, closes it and takes it off the agenda if it is still there, and a correction then starts the new instance, so nothing happens twice. A task that ended is closed idempotently: its context entries enter before the focus change that closes it, and a restart in between closes it again without adding them twice. See the [executor's start contract](executor.md#31-run-admission-and-conduction-1d) and [conversation records](trail.md#33-conversation).
4. **Conduct.** Advance admitted work when its dependencies and required acts are satisfied. Dispatch answers and cancellations to their explicit targets. Each run keeps its own limits, outcomes and effects. A repeated delivery of a command, or a late result from a superseded task, cannot authorize a new effect or replace the current result.

The harness refuses the whole sequence, and applies none of it, when it is empty, has more than four commands, or names an AOP that is not eligible for the channel. A confirmation or refusal that comes with another command is not a confirmation (`confirmation_ignored`): it is dropped and the other commands apply, so the confirmation is asked again. Each accepted command gets the identity `T<turn>.<n>`; a run a command admits carries that identity (executor §3.1). A new intent with candidates instead of an AOP opens a **task clarification**: the harness asks which task, using the AOPs' names, and keeps the values given; the next turn's choice (a new intent for one of them, an option number or the task's name) starts that AOP with those values, and a cancellation closes it. A start value outside its input's type is not passed: the AOP asks for it when it reads it (a relative date is asked as a precise date and time).

For example, “Actually, make the Pix R$ 200. How much do I have in the account?” carries a correction to the open Pix and a new balance request. The balance lookup can take focus before the corrected Pix is presented. When the lookup returns, the Pix resumes with R$ 200 as its intended amount. “Send half of that balance” would be a separate request to derive the amount from the specific balance result.

### 15.2 Agenda, continuation and context

The conversation agenda holds distinct AOP executions even when they use the same AOP version. A reference to an existing task resolves to its execution, with a clarification when several match. The focus stack determines which task the conversation addresses. Suspended or queued tasks and background work can have different execution states. The normal return from a lateral task restores the previous focus. An explicit resumption can select another saved focus. Record that transition so it reconstructs the same way after restart.

The router receives the agenda (each task's execution, AOP, name, inputs, whether it is in focus and what it waits for) and every context entry with its identifier, field, type, value, source execution and AOP, when it was observed and whether it is still valid. A command for a task that is not in focus names it in `alvo`, which must be a task of the agenda: a cancellation abandons that task at its wait if it attempted no write and leaves the focus where it is; any other command brings the task to the focus first. A reference names an entry by its identifier (`E5.disponivel`) when the customer said which, or by field (`saldo.disponivel`) when not. A field that several entries hold with different values is ambiguous: the harness asks which, naming each entry by the inputs of the run that produced it (the balance's account), and applies the waiting command to the chosen entry. A reference to an expired entry is refused, saying when it was observed; the customer asks for a new lookup.

On return, declared outputs and other explicitly reusable context retain their identity, source run and AOP version, observed time, validity and applicable type and data access restrictions. A reference targets an entry and its field path. Subject links such as the account belonging to a balance travel with the entry. An expired result can be described as historical evidence. Reusing it as a current operational input requires revalidation or a new lookup. A derived value records which entry and operation produced it. The AOP still applies its own input validation, controls and freshness checks.

### 15.3 Text, voice and interrupted presentation

Text and voice converge on the same text turn contract. A voice channel adapter transcribes incoming speech (speech-to-text) and synthesizes outgoing text (text-to-speech). The router receives text and the shared executor receives compiled AOPs, text and other typed values through its existing contracts. Audio capture, playback, buffering, speech detection and media encoding belong to the adapters.

When the channel receives a new customer message during presentation, it stops sending the rest of the response. For voice, the adapter stops playback when it detects the interruption and discards queued audio for that response. It then supplies the transcribed turn. For streaming text, the portion already presented can remain visible with its interrupted status. The harness distinguishes text prepared for presentation from the portion the channel reports presenting. Use the most specific available receipt or position to reconstruct context. An unknown position stays unknown. Re-present material information when a complete presentation cannot be established.

The next turn is interpreted using the delivered portion, the current agenda, and the recorded state of pending tasks. A partial transcript or speech detection can stop presentation. Corrections, cancellations, and other operational acts require a validated text turn. Transport interruption alone leaves the underlying run's execution state as recorded. A cancellation request before a write attempt goes through the run's cancellation or abandonment handling. After an attempted write, check and report the actual outcome through the AOP's effect verification rules.

### 15.4 Acknowledgment and progress

The channel can keep accepting input and presenting messages while an admitted task runs. When an understood task may take time, acknowledge it promptly, naming the understood goal and what will happen next. Speak of work as started or complete only when the execution record supports that claim. The harness can report meaningful milestones, waiting states, failures and results using observed events. The channel policy controls the presentation and pacing. It can update one status message in text and keep voice updates brief.

“Any news?” or a repeat of the same request reports the existing task's state. “Only on my credit card” changes the scope of that request if the task allows correction. Update or supersede its unfinished request using recorded controls and associate progress with the corresponding task. Conduction and delivery after the session closes are a separate product decision. An open conversation can recover its recorded state after a process restart, subject to the session and authorization rules.

**How the harness does it.**

- **Long task.** An AOP the channel policy names in `progresso` ([catalogs.md](catalogs.md) §10) is a long task. When it takes the focus, the harness records `task_acknowledged` and presents the policy's acknowledgment, filled from the run's inputs, before any step runs. It then conducts the run in the background and returns the turn. Any other AOP is conducted within the turn, as before.
- **The channel stays open.** Turns and background updates are serialized per conversation. A customer can start another task, answer a pending question or ask about the long one while it runs.
- **Milestones.** The channel asks for background updates while a task runs. Each checkpoint the run records whose name the policy lists is reported once as `progress_reported`, carrying the checkpoint's event, so a claim always names the record that supports it. Its slots read the state recorded with the checkpoint.
- **End of a background task.** When a background conduction ends with the run in focus, the conversation advances as for any run: it presents the result, or what the run now waits for. A run that ends off focus presents its result and leaves the focus where it is.
- **Status.** The router's `estado` act (“E aí?”) asks for the state of a task, the focused one unless `alvo` names another. A running long task reports `andamento` with the loop's finished and total items, or `em_andamento`. A task waiting for the customer presents what it waits for again. Without a task, the answer is `sem_tarefa`. Each answer is recorded as `status_reported`.
- **Repeated request.** A new intent for an AOP whose long task is on the agenda, with the same values, reports that task's status and starts no second run.
- **Revision.** The same intent with another value, or a correction (“Só no cartão de crédito”), revises the task. The harness abandons the running run, which wrote nothing, and starts a new instance with the revised inputs, acknowledged again. The abandoned run stops at its next safe point, before its next step ([executor.md](executor.md) §3.1), and its late result is never presented.
- **Repeat and pause.** The router's `repeticao` act (“Repete os dados”) and the `pausa` social message (“Um momento”) keep the pending item open under its existing deadline. The turn presents it again, and neither act confirms anything.

### 15.5 Confirmation, questions and changed terms

Bind confirmation and, when required, the authentication challenge to the current pending item and the complete presentation of its material fields. An interrupted presentation or a change to the material terms invalidates the affected presentation and any associated challenge. Re-present the material fields and require a new affirmative act. An expired confirmation follows the AOP's expiry handling. Any later attempt requires its own valid confirmation. Revalidate the requested operation before writing. Use a new challenge when the AOP requires strong confirmation. The adapter's delivery receipt indicates presentation state. Authorization comes from the customer's later act.

For “Yes, but what is the fee?” during a Pix confirmation, keep the operation pending and treat the turn as a question about the transaction terms. Record the question and wait to issue the authentication challenge until the customer gives the fresh confirmation. Resolve the applicable fee through the AOP's pricing contract, present the amount, fee and total again, and ask for a fresh confirmation. If the quote is unavailable, keep waiting or follow the AOP's documented handling. The customer can then affirm or decline on the presented terms. See the [language contract](aop-language.md#45-confirmation).

The router emits `termos` for this question. The text harness checks the quote through the executor and answers from `termos.<aop>` in the channel policy. An outstanding challenge is dropped when asked about the terms or when its opening is superseded. The bank verifies the code against the challenge issued for that opening, and the trail links a successful check to the confirmation act it authorized.

While a voice confirmation waits for the code, the adapter allows longer pauses between groups. The harness normalizes a complete spoken code to six digits, preserving any explicit leading zeros. Incomplete code readings ask for the full code again. Code readings are masked in the trail and handled directly by the confirmation flow.

The text and voice transports use the same presentation receipts and interruption handling. An interim utterance can stop output. Only recognized speech from a final transcript enters the turn pipeline. The local voice adapter removes sound annotations from the transcript. If sound detection stops a pending prompt and the capture contains only non-speech, the channel presents the pending question again using the current state. An unfinished presentation recovered on restart has an unknown boundary and material terms are presented again.

The voice session reports when the microphone is ready, when it detects a sound, when it transcribes it, and when it interprets a turn or prepares a reply. It reports an unrecognized capture locally. The terminal renders these states, and recording a conversational turn still requires a recognized final transcript.

### 15.6 Informational requests and acceptance

A request for general information can start the approved-answer AOP as a lateral task and restore the previous focus afterward. An investigation may also declare retrieval inside its own AOP, so the retrieved evidence helps determine the next step or question. See the [knowledge adapter](integrations.md#7-knowledge-adapter) and [sources catalog](catalogs.md#8-knowledge-sources-fontesyaml). Treat account records and operation-specific quotes as typed business integrations. Use approved answers or the evidence and review workflow in §8 for informational questions.

Acceptance scenarios cover compound turns, explicit resumption, unambiguous reuse of context after a return, superseded messages, repeated delivery of a command, interrupted confirmations, progress and scope changes during background work, and sourced investigations. Run the applicable interruption and progress scenarios through both channel adapters. Measure time to stop a superseded response, time to the first useful acknowledgment, and gaps between meaningful updates. See the [demonstrations](../demos/demos.md) and [roadmap](../roadmap.md) for scenario selection and delivery status.
