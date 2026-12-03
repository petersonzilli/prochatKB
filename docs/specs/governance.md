# Spec · Governance, users and security

Who may do what, how authority is checked, and the security controls that hold in every phase. Modules: `users`, role checks in `cli` and `cockpit`, authority checks in the executor, policy checks in `registry` and `agency`. Requirements: GOV-01 to GOV-07, USR-01 to USR-05, DEP-01 to DEP-11, CMP-11, AGT-06, LRN-09.

## 1. Roles

| Role | May |
|---|---|
| `operador` | Run AOPs of the domain; answer interrupts within the AOP's levels; release gates; act in the browser window; retry; make local adjustments within levels; review diagnoses and plans, ask revisions and authorize within levels; open and forward proposals; run backups and restores. |
| `gerente` | Everything an operator reads; co-authorize extensions and decisions the AOP reserves for managers; relax supervision presets where the policy allows. |
| `arquiteto` | Write, compile, test and publish the domain's AOPs; decide whether an AOP is shared; maintain vocabulary, sources and regression cases; curate proposals; decide AOP and vocabulary changes; declare distinct pairs. |
| `engenharia@<domínio>` | Maintains the domain's integrations, resources, scripts, skills, credentials and browser profiles. Reviews technical changes owned by the domain. |
| `engenharia` | Platform grant. Manages the common catalog, models, users, gateway and station-wide controls. A domain engineering grant is needed to administer that domain. |
| `politica` | Policy owner: decide changes to guardrails, criteria sources, supervision defaults, limits and approved answers. |
| `canal` | Channel owner: decide conversation policy changes; read channel metrics. |
| `atendente` | Answer conversations and questions handed off by the conversational harness. |
| `auditoria` | Read every execution, trail, revision and evidence, and replay. |

Every role may audit and replay executions within its scope. A user may hold several roles. Each act uses one **active role**, and the trail records the user and that role.

## 2. Authority levels (alçadas)

- An AOP declares its levels: `nome: operador, gerente` (any of the roles) or `nome: operador + gerente` (all of them, by distinct users).
- Interrupts, adjustable steps, plans and the emergent-agency policy reference levels by name.
- The executor checks the actor's active role against the level; for mode `all`, it waits until each required role has acted, each by a different user, and the first actor can never fill a second role.
- An authorization records actor, role, level, justification, the evidence of agreement (free reference, e.g. a ticket or a note), the exact plan revision and the call. It has no effect on any other plan revision or call.

## 3. Separation of duties

- Nobody decides a proposal they authored or opened, nor a change they wrote.
- Nobody co-authorizes twice in a four-eyes level.
- The AI agent never grants permissions, never authorizes, never approves and never publishes.
- A person may accumulate roles only where these rules still hold; the station refuses an act that would break them, records the refusal and exits with code `3`.

## 4. Act checks

| Act | Check |
|---|---|
| Publish an AOP, decide AOP or vocabulary changes, declare distinct pairs, create a draft from instructions | `arquiteto` of the owning domain. |
| Publish integrations, resources, scripts, skill pins; approve change requests | `engenharia` of the owning domain. |
| Publish guardrails, criteria sources, supervision defaults, approved answers | `politica` of the owning domain. |
| Publish conversation policies | `canal`. |
| Run, retry, release a gate, release the browser window, open and forward proposals | `operador`. |
| Answer an interrupt, make a local adjustment, authorize a plan | The level declared by the AOP. |
| Relax a supervision preset | A role in the domain's `quem_pode_relaxar`, with progression criteria met. |
| Answer a handed-off conversation | `atendente`. |
| Open a conversation as the channel (simulation in the CLI) | `operador` or `canal`. |
| Audit and replay | A role granted for the execution's domain, or a station-wide role. |
| Backup and restore | Station-wide `operador` or `engenharia`. On restore, the user must exist in the backup. |
| Administer users | `engenharia` (platform). |

A refused act is recorded with user, role, the act and the reason.

## 5. Signature policy

Each domain declares in `catalogos/<dominio>/supervisao.yaml` the signature a version must have to be published and to run in each preset, for example:

```yaml
assinatura_minima:
  publicar: {fnf: 4, extensoes: [B]}
  autonomo: {fnf: 4, extensoes: [B, C, T], ia_max: 1}
  agencia_emergente: {extensoes: [B, C]}
```

`registry` refuses a publication below the minimum. `harness.process` refuses a preset the version's signature does not meet.

## 6. Users and sessions

- A user is registered on the station with a username, a display name, a tool-specific password and one or more roles (scoped by domain from phase 2). Registration is independent of the operating system user and of any other service.
- Passwords are stored with scrypt, have at least 8 characters, are never shown, logged or recorded, and every wrong attempt waits one second. The error message never reveals whether the user exists.
- The first user is created by `aopkb iniciar` with the `engenharia` role. Engineering creates users with an initial password that the user changes at first access.
- Users are never deleted, only deactivated. The station always keeps an active engineering user. Every registration change goes to an append-only user history (who, what, when), never with a password.
- Sessions are per channel (CLI and cockpit), end after 30 minutes without use, and opening a new session in a channel ends the previous one in that channel. Read-only commands also require a session.
- `aopkb usuario recuperar` lets the owner of the station folder reset the engineering password when nobody can sign in; it is recorded in the history.
- Customers in the conversational channel are channel identities authenticated by the channel (simbanco in demonstrations), not station users; their acts are recorded with that identity.

## 7. Domains [2]

- Every AOP, skill, secret and execution belongs to a domain. The domain owns its catalog items, and the platform owns the common catalog. Domain ownership is stored from phase 1a.
- A user can hold different roles in different domains. For each domain-scoped act, the station checks the role grant in the active domain and records both the domain and role in the trail.
- Operators start an AOP in its owning domain. That domain owns the execution and its trail, including calls to AOPs owned by other domains.
- An AOP or catalog item of another domain is used only if marked shared in the version used. Unsharing applies to later versions. Data exchanged under the contract remains subject to its access and data-class controls.
- The domain responsible for the execution handles questions, local adjustments and extensions inside a borrowed AOP. The applicable authority level still defines which roles may act. The operator or manager acts under the execution's domain and the trail records it. Engineering can grant these roles by domain, for example `operador@transacional`. Unscoped operator and manager grants retain station-wide access.
- An authorized extension applies to the execution recorded with its authorization. A later execution starts with the published procedure and requires a fresh authorization if the same contingency is needed again.
- A proposal originating in an AOP goes to the domain that owns that AOP for review. Its history records the decision and the version that implements it.
- Only the architect of the owning domain publishes an AOP and decides whether it is shared.
- Engineering grants architecture by domain, for example `arquiteto@cadastros`. A user can receive several such grants. For AOP publication, the active domain defaults to the draft's owner and an explicit `--dominio` must match it. On first use of an existing station, previous unscoped architecture grants expand to the domains already configured, with a user-history entry. A domain added later requires its own grant.
- Domain-scoped access to executions, trail and evidence is limited to the active domain and role. Audit sees all domains. In a proposal, the AOP owner sees only the evidence linked to that proposal.
- Whole-conversation views and replay require a station-wide role because a conversation can span several domains. Each execution remains accessible separately under its owning domain's grant.
- Domain owners maintain their vocabulary and publish the contracts other domains may use. The authoritative source retains authority over the data it provides. See [catalogs](catalogs.md#2-vocabulary-camposyaml) for provenance and classification.
- Credentials and browser profiles belong to the integration's domain. A shared integration keeps that domain's credential lookup, Chrome profile and gateway site session. Give a person both grants when they administer the platform and a business domain.
- Indicators are per domain. A shared AOP shows its use by each calling domain. Domain-scoped indicator queries limit per-domain metrics to the active domain while still reporting aggregate calling-domain counts for shared AOPs owned by that domain, without exposing another domain's executions or evidence.

## 8. Data protection

- **Data classes** on every field; resources declare the classes they accept; the compiler refuses sending a field to a resource that may not receive it.
- **Minimization:** model actions receive only declared fields; integrations return only their contract (third parties' personal data outside the contract are never stored in outputs); conversation views mask identifiers.
- **Purpose and retention:** retention of evidence and conversation text follows the domain's policy; sharing a procedure never shares the data that originated an improvement; learning candidates carry masked or fictitious test data.
- **Banking secrecy:** fields of class `sigilo_bancario` reach only resources that accept them.

## 9. Security controls

| Control | How |
|---|---|
| Identity and authorization | Sessions, active roles, authority levels, four-eyes, validity of authorizations. |
| Plan validation | Every plan compiled (schemas, dependencies, conditions, limits, effects, invariants, levels) before presentation. |
| Execution safety | Sandbox for skills and generated code; no egress from the sandbox; secrets never reach models, the trail or evidence; content is data; bounded calls; explicit handling of partial executions. |
| Change and evidence | Immutable versions, regression and acceptance tests, impact analysis, owner approvals, commits, controlled rollback. |
| Audit and observability | The trail links execution, artifacts, tools, model resources and configurations, decisions, evidence, interventions and results. |
| Fail safe | Without evidence, capability or a valid condition: stop, wait or escalate; never present a hypothesis as confirmed. |
| Local exposure | Services bound to `127.0.0.1`; cockpit protections ([cockpit.md](cockpit.md)). |

## 10. Tests

Every state-changing command has a role-refusal test; four-eyes refuses the same user and accepts two; self-approval is refused; publication below the signature minimum is refused; a data-class violation is a compile error; user history records every change and never a password; sessions expire.
