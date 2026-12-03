# Spec · HTML cockpit [3]

The cockpit is the local web interface for guided acceptance of the AOPs and demonstrations. It works through the same `station` services, role and authority checks and conduction lock as the CLI. The first delivery covers the Transacional boleta. Module: `cockpit`. Requirements: GOV-02 and the requirements for each guided scenario.

## 1. Principles

1. **One machine, one person at a time.** `aopkb cockpit` starts the local server on `127.0.0.1` and prints the address to open.
2. **Everything the CLI does, the cockpit does**, through the same services and rules. Only `estacao nova`, `estacao demo` and `usuario recuperar` stay CLI-only.
3. **An authenticated user acts with an active role**, scoped to the active domain for domain-specific actions. Every act is recorded as in the CLI.
4. **The AOP line is always visible** wherever a step is cited; the plan is shown in Structured Portuguese with line numbers.
5. **Local time with the zone** on every screen.
6. **Nothing is published or authorized silently.** Publishing, deciding a proposal and authorizing a plan show what will change and ask for confirmation.
7. **Every screen has defined states:** empty, running, waiting, error, refused, session ended, conducted elsewhere, earlier format.

## 2. Shell

A top bar shows the station, active domain and role selectors, user, session expiry and pending work for the active role. The side menu follows the active role:

| Item | operador | gerente | arquiteto | engenharia | politica | canal | atendente | auditoria |
|---|---|---|---|---|---|---|---|---|
| Home | yes | yes | yes | yes | yes | yes | yes | yes |
| Run, Executions | yes | view | view | view | view | view | — | view |
| Gaps and plans | review, authorize | authorize | view | view | view | — | — | view |
| Conversations | view | view | — | — | — | view | answer | view |
| Proposals | open, forward | view | decide | decide | decide | decide | open | view |
| AOPs and drafts | view | view | edit, publish | view | view | view | — | view |
| Catalogs | view | view | vocabulary, sources, tests | integrations, scripts, skills | guardrails, answers, supervision | policies | — | view |
| Change requests | — | — | view | decide | — | — | — | view |
| Indicators, maturity | yes | yes | yes | — | yes | yes | — | yes |
| Audit and replay | yes | yes | yes | yes | yes | yes | yes | yes |
| Station | state, backup | state | state | users, secrets, gateway, models | state | state | — | state |

Every object has a stable address: `/execucoes/E-0007`, `/execucoes/E-0007/chamadas/C-03`, `/execucoes/E-0007/planos/C-03`, `/conversas/CV-0004`, `/propostas/P-0004`, `/mudancas/M-0002`, `/aops/cadastros.pj/cadastrar_cliente_pj/v2`, `/rascunhos/cadastrar_cliente_pj.aop`, `/auditoria/E-0007/trilha`, `/replay/E-0007`.

## 3. Key screens

- **Execution:** live tree of calls with state and current line; pending items with the button to act; results with partial marks; gates in step-by-step and supervised modes, with release controls.
- **Instruction inspection:** the recorded source revision appears alongside the instruction's input, processing and written or returned values. The guided run pauses for each executable statement, including returns, endings and checkpoints. The next instruction is tied to its recorded waiting item. In a parallel loop, guided conduction pauses within one item at a time. The same executor and replay use the recorded mode.
- **Gap and plan:** classification; diagnosis with hypotheses and linked evidence; investigation actions by tier; plan text with lines, capabilities used against the ceiling, effects, bounds, signature; revision request box; authorization panel showing the level and the roles still required.
- **Conversation:** the dialogue, the focus stack, context entries (masked by role), routing decisions, goal recoveries and handoffs. For voice demonstrations the Mac captures and plays audio, and the cockpit follows the recorded conversation.
- **Proposal:** what happened, applicability, change set with one diff per artifact and its owner's decision, impact list, validation report including counterfactual replay, evidence links.
- **Editor:** draft with line numbers and errors beside lines; compile, compare, test, publish with confirmation of signature, diff, dependents and proposals.
- **Audit:** summary, trail with filters by call and class, revisions with diffs, agency, evidence, replay step by step with the follow navigation.

## 4. Background conduction

Acts that move a run (run, answer, confirm, release, retry, window release, authorize) become a conduction in a background thread with its own station, calling the same executor routine as the CLI; the screen updates while it runs. The conduction lock holds; if another command conducts, the act is recorded and the screen says so. Conductions live in memory; if the cockpit restarts, the run continues with "Resume". Background tasks log to `aopkb.log`.

## 5. Security

| Item | How |
|---|---|
| Address | Listens on `127.0.0.1` only. |
| `Host` header | Only `127.0.0.1` or `localhost`; otherwise `400`. |
| Session | `HttpOnly`, `SameSite=Strict` cookie holding the session token of the cockpit channel; the registry stores only its hash. |
| Forged forms | Every `POST` carries a token equal to a second `HttpOnly`, `SameSite=Strict` cookie. |
| Headers | `Content-Security-Policy` limited to the cockpit's own resources with `frame-ancestors 'none'`, `X-Frame-Options: DENY`, `Referrer-Policy: same-origin`, `Cache-Control: no-store`. |
| Redirects | Only to the cockpit's own paths. |
| Passwords and secrets | Never shown; wrong passwords wait one second. |
| Evidence | Only images are served as content (`nosniff`); captured HTML, text and JSON are shown escaped. |

Server-rendered pages (Starlette and Jinja2) with minimal JavaScript; no build step.

## 6. Automatic backup

The cockpit can run station backups at a configured interval, without secrets, while open; it postpones while a command conducts a run and shows a failure on every screen until the next success.
