# Spec · Registry and publication

The registry is the index of record over the published base: versions, commits, dependencies, compatibility, regression cases and the proposals each version serves. Module: `registry` (read side) and `registry.publication` (write side, used only by `studio`). Requirements: AOP-04, AOP-06, AUT-02 to AUT-05, CMP-13, LRN-09, LRN-10, GOV-05.

## 1. Source of truth

- The `base/` Git repository holds published blueprints, catalogs, approved answers, conversation policies, public source snapshots and regression cases. The `skills/` repository holds domain code.
- The registry index lives in `trilha.sqlite` (`registro` tables) and is rebuildable from the repositories at any time.
- Per AOP version the index stores: identifier, version, path, commit, blueprint hash, canonical text, signature, direct calls (pinned or compatible), shared mark, channels, date, publisher and role, and the proposals served.

## 2. Publishing an AOP

Rules:

- Only a user with an `arquiteto` grant in the owning domain publishes and sets the version's `compartilhada` mark. This check applies to direct publication (`aopkb aop publicar`) and to the approver credited with the AOP in a coordinated publication.
- Only a candidate with `fnf: 4` is published, and the domain's signature policy ([governance.md](governance.md)) must accept its extensions and AI level.
- The new version is the highest published version plus one; the draft declares it.
- A published version is never rewritten.
- Seed AOPs arrive as drafts; the architect publishes them in dependency order. Nothing is published automatically.

Steps:

1. `studio` checks the role and recompiles the draft.
2. If a previous version exists, the compiler's compatibility check runs ([compiler.md](compiler.md) §3.12).
3. The regression cases of the AOP run against the candidate (§5).
4. `registry.publication` writes `<nome>.v<N>.blueprint.yaml`, commits with a message carrying AOP, version, summary of the change, proposals served, user and role, and indexes the version.
5. If the version is compatible, homologation runs for every compatible caller (§3).
6. `studio` records the served proposals with their version and commit and writes the AOP's publication record when the work finishes.

### 2.1 Resuming publication

The station serializes publications with a lock released when the process exits. After an interruption, repeat the publication command with the same draft, active user and role, and proposal references. If Git already has the version, the Studio checks the commit's authorship and content before reusing it. If the version was indexed, a retry of the latest incomplete version reuses it and its recorded homologations. A completed direct publication still requires the next version.

## 3. Compatible calls and homologation

A caller that writes `chamar x/y.v1+` follows compatible versions of `x/y` from v1 on.

- When `x/y.v2` is published and is compatible with v1, the registry **homologates** it for each caller with a compatible call: it recompiles the caller against v2 and runs the caller's regression cases with v2 resolved.
- A caller that passes gets a homologation record `{caller version, callee, resolved version, cases run, commit}`. New instances of that caller resolve to v2.
- A caller that fails keeps resolving v1. The failure is reported to the caller's architect, who migrates explicitly by publishing a new version of the caller.
- An incompatible v2 is never resolved by compatible calls; callers migrate explicitly.
- Sharing applies to each version. A private v2 may be homologated for callers in its own domain. Callers in other domains keep using their previously homologated shared version. An explicit reference to the private v2 from another domain is rejected by the compiler. The executor checks sharing against the resolved version before starting the child call.
- A pinned call (`.v1`) always uses v1.
- At admission, the registry walks the call tree, including compatible calls nested under pinned calls. The Studio uses the same traversal with the candidate blueprints and overrides for its checks. The instance records the resulting version map in the trail and uses it throughout execution.

## 4. Impact analysis

The registry answers, directly and transitively:

| Question | Answer |
|---|---|
| Who calls this AOP version? | Callers by version, with pinned or compatible mode. |
| Who uses this field or type? | AOPs whose blueprints read or write it, and integrations whose contracts include it. |
| Who uses this integration or skill version? | AOPs whose scope includes it, through their actions or callees. |
| Who uses this guardrail, source or answer? | AOPs, agentic nodes and channels that reference it. |

Every proposal that changes a shared artifact shows its impact list before review, and publication runs the regression cases of every affected AOP.

## 5. Regression cases

Regression cases are artifacts of the base: `base/testes/<dominio>/<subdominio>/<nome>/<caso>.yaml`.

```yaml
caso: cnpj_alfanumerico_valido
aop: cadastros.comum/validar_cliente_pj
entradas: {cnpj_informado: "12.ABC.345/01DE-35"}
modo: controlado
espera:
  desfecho: concluido
  saidas: {cliente.cnpj: "12ABC34501DE35"}
origem: P-0004          # the proposal that created the case, when there is one
```

- A case runs as a test execution in controlled mode, or replays recorded observations from a real execution (`gravacao: E-0002/C-02`).
- Cases are created by architects or by learning (from authorized extensions and interventions, with masked data) and published with the AOP or catalog change they belong to.
- A test execution never counts as a case in indicators.

## 6. Catalog, answer, policy and skill publication

- `aopkb catalogo publicar` validates the catalogs and commits only the files the active role owns; the commit message carries user, role and proposals served.
- If a catalog commit finishes before its publication record is written, run the command again with the same message, user, role and proposal references. With no further edits to publish for that role, the Studio can recover the latest matching catalog commit and record it once.
- Changing a type, a field, an integration contract or a skill version runs the impact analysis and the regression cases of every affected AOP first. A failure blocks publication and lists what failed.
- Approved answers and conversation policies are published by their owners with the same rules; a new version serves new conversations.
- A skill version is deployable only after its change request is approved ([learning.md](learning.md)); the catalog change that pins it is then published by the technical owner, alone or within the proposal's coordinated publication.
- Changes that only work together (for example, a skill version that outputs values a new vocabulary format accepts) are published by the proposal's coordinated publication, which validates them jointly and commits them in dependency order ([learning.md](learning.md) §9).

## 7. Dependents and drafts

Publishing v2 of an AOP never changes callers that pin v1. On request (`--abrir-dependentes`), the studio opens a draft of each direct pinned caller with the call updated; the drafts are reviewed and published by their architects, never automatically.

## 8. Distinct pairs and the maturity card

- The registry stores the pairs the architect declared distinct in FNF-3, with justification, user and date.
- The **maturity card** (`aopkb aop maturidade`) aggregates the signatures of all published AOPs: distribution of normal forms, extensions certified, AI levels, emergent-agency policies, shared AOPs and their callers.

## 9. Tests

The index is rebuilt from the repositories and matches. Publishing with a non-architect role is refused. Compatible-call homologation passes for a conforming caller and keeps the old resolution for a failing one. An incompatible version is never resolved by a compatible call.
