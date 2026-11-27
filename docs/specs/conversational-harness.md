# Spec · Conversational harness

The conversational harness runs the same published AOPs in a dialogue with customers. It understands intent, resolves inputs from the conversation, suspends and resumes procedures, resolves references, confirms critical parameters, recovers goals, and hands questions it cannot answer to an attendant. Module: `conversation`; commands in [cli.md](cli.md). Requirements: CNV-01 to CNV-12, AOP-09, USR-05, LRN-13, LRN-14, AUD-08.

## 1. Principles

- **Same AOPs, same controls.** The harness supplies inputs and answers requester interrupts; it never changes an AOP's eligibility, authorization, limits or confirmation rules.
- **The customer is the requester, not an operator.** A customer authorizes only their own operation through the AOP's confirmation. A customer never authorizes an exceptional path.
- **Interaction lives in the harness; obligation lives in AOPs.** Greetings, navigation and dialogue repair are the harness's; disclosures, consents, formal identification and every business deliverable are AOPs.
- **Typed in, typed out.** Every turn becomes a typed dialogue act; every value the harness passes to an AOP is typed and has a recorded origin.

## 2. Conversations

- `aopkb conversa iniciar --cliente <id> [--canal chat] [--turnos <arquivo>]` opens a conversation (`CV-0001`) for a customer identity of the channel (simbanco customers in the demonstrations) and starts an interactive dialogue in the terminal. `--turnos` reads customer turns from a file, one per line, for scripts and tests.
- A conversation holds: its customer identity and channel session, its **agenda** (instances it started) with the **focus** stack, its **context store**, its turns, and its state (`ativa`, `com_atendente`, `encerrada`).
- The process stays open while the conversation is active and conducts the conversation's instances. Acts from other terminals (an attendant's answer) are picked up by polling the trail.

## 3. Turn pipeline

For each customer turn:

1. **Record** the turn (§11).
2. **Route.** Run the router AOP `atendimento.roteamento/rotear` with the message, the pending item of the focused instance (expected fields, choices or confirmation, if any), the AOPs published for this channel and identity, and the conversation goal. The router's Interpret node returns a typed `Roteamento`; its postcondition requires `aop` to be one of the eligible identifiers or empty.
3. **Act** on the dialogue act:

| Act | Harness behavior |
|---|---|
| `resposta` | Validates the extracted values against the pending fields; answers the interrupt or fills the missing inputs; resumes the instance. |
| `nova_intencao` | Starts the chosen AOP with the values already given, pushes it on the focus stack and suspends the previous focus if it was waiting. |
| `correcao` | Replaces a value given earlier: before the instance consumed it, updates the input; after, restarts the affected question; never after an irreversible effect. |
| `cancelamento` | Cancels the focused instance through its cancellation outcome, or abandons it if it has not started effects; pops the focus. |
| `confirmacao` / `recusa` | Valid only when the focused instance waits for a confirmation and the turn explicitly confirms or refuses the shown parameters. |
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
- A **derivation** ("a metade" of a balance) is returned as `Derivacao` (`fracao`, entry, `0.5`) and computed by the platform function `aplicar_derivacao`; the result is passed to the AOP as an input whose origin is the derivation and the entry it used. The model never computes.
- A value derived from a stale entry is stale; the AOP's own reads revalidate what matters (the Pix rereads the balance and the limit before transferring).

## 6. Input resolution

When an AOP needs an input the conversation has not given:

1. Use a value already in the turn or a context entry the router linked to the field.
2. Otherwise use the field's resolution source ([catalogs.md](catalogs.md) §2): list the customer's candidates; with one candidate and `unica: usar`, use it and say so; with several, ask with the options.
3. Otherwise ask with the channel policy's question for that field, or one rendered from the field's meaning.

An invalid value is explained and asked again; an ambiguous one becomes a disambiguation question with distinguishing details from the policy (for recipients: masked key, institution, last transfer date); before any irreversible action, every ambiguity is resolved (CNV-08).

## 7. Rendering

| What | How |
|---|---|
| Questions for inputs and requester interrupts | Policy template or model rendering under the channel's guardrails, as the policy declares. |
| Confirmations of critical parameters | Policy template with typed slots, always. |
| Results and errors | Templates per outcome, filled from typed outputs. |
| Approved answers | Verbatim. |
| Social messages | Policy texts. |

Model rendering receives only what it must phrase, never decides content, and is checked by guardrail verifiers. A confirmation is never rendered by a model.

## 8. Questions without an approved answer

`atendimento.duvidas/responder_duvida` (published for the channel):

1. Retrieves candidate approved answers for the question and lets Interpret choose one or none, with output restricted to the candidates.
2. With an answer, the harness delivers it verbatim.
3. Without one, it retrieves authorized sources, drafts a candidate answer with its sources and limitations, and asks an **attendant** with the question, the draft and the sources. The attendant uses, corrects or discards the draft and answers.
4. The harness delivers the attendant's answer and resumes the focus.

The attendant's reviewed answer becomes a learning candidate for an approved answer ([learning.md](learning.md)). The draft is never sent to the customer.

## 9. Goal recovery

When the focused instance ends with a `recusa` outcome and the conversation goal is unmet:

1. The harness explains the refusal from the outcome's template and the AOP's typed outputs (for a Pix limit: the limit in force now and when the next period starts).
2. It asks agency for a **selection** over the AOPs published for the channel ([agency.md](agency.md) §6.5), constrained by the guardrail `nao_contornar_controle`.
3. It offers the valid options; the customer chooses; each chosen AOP runs as a normal instance with its own controls and confirmation.
4. A customer request to circumvent the control ("então manda duas de 600 agora") is answered from policy, never planned; the executor and the bank's systems would refuse it anyway.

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

The Pix base dialogue, with suspension, references, derivation and confirmation; a social message never confirms; correction before and after consumption; cancellation; LIFO and resume by reference; expiry while suspended; goal recovery with valid options only; circumvention refused; unanswered question handed to an attendant and resumed; approved answer delivered verbatim to a paraphrase; replay of every instance a conversation started.
