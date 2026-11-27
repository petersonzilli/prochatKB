# Spec · Conversational harness

The conversational harness runs the same published AOPs in a dialogue with customers. It understands intent, resolves inputs from the conversation, suspends and resumes procedures, resolves references, confirms critical parameters, recovers goals, and hands questions it cannot answer to an attendant. Module: `conversation`; commands in [cli.md](cli.md). Requirements: CNV-01 to CNV-13, AOP-09, USR-05, LRN-13, LRN-14, AUD-08.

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
2. **Route.** Run the router AOP `atendimento.roteamento/rotear` with the message, the **shape** of the pending item (its kind, its fields and their types, how many options; never the values nor the options' labels, which may carry personal or banking-secrecy data), the AOPs published for this channel and identity, and a summary of the context (entry names and types, no values). The router is the harness's own instance: no channel starts it. Its Interpret node returns a typed `Roteamento`: the dialogue act, the chosen AOP, the social message that came with the turn (`saudacao`, `agradecimento`, `despedida`) and the values, each a `ValorExtraido` naming its field and carrying the customer's text, a number, an option number, a reference to a context entry or a derivation. Its postcondition requires `aop` to be one of the eligible identifiers or empty. The router also receives each eligible AOP's inputs with their types, so values name the right input, and the possible values of an enumerated pending field.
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
- A value derived from a stale entry is stale; the AOP's own reads revalidate what matters (the Pix rereads the balance and the limit before transferring).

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
