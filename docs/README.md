# AOP Platform · Documentation

The design of the Agentic Operational Procedures platform: a system that executes the bank's procedures as typed, versioned, auditable programs, mostly deterministically, uses AI only where needed, discovers and resolves paths its procedures do not know under human authorization, and turns that experience into governed, reusable knowledge.

These documents are the basis for a from-scratch implementation. They describe the system as it must be built; they carry no history.

## Reading order

| # | Document | What it answers |
|---|---|---|
| 1 | [intent.md](intent.md) | What the system is for and what it guarantees, with requirement IDs. |
| 2 | [vision.md](vision.md) | The problem, the idea, the users and the product cycle. |
| 3 | [glossary.md](glossary.md) | The single vocabulary. |
| 4 | [architecture.md](architecture.md) | Processes, modules, dependency rules, ports, storage, stack. |
| 5 | [roadmap.md](roadmap.md) | Phases, scope and acceptance scenarios. |
| 6 | [demos/demos.md](demos/demos.md) | The demonstration scenarios and their AOPs. |
| 7 | [demos/roteiro.md](demos/roteiro.md) | The CLI script for the implemented demonstrations. |

## Specifications

| Area | Specification |
|---|---|
| Writing procedures | [aop-language.md](specs/aop-language.md) · [catalogs.md](specs/catalogs.md) |
| Compiling and publishing | [compiler.md](specs/compiler.md) · [blueprint.md](specs/blueprint.md) · [registry.md](specs/registry.md) |
| Running | [executor.md](specs/executor.md) · [integrations.md](specs/integrations.md) · [simulated-services.md](specs/simulated-services.md) |
| Agency | [agency.md](specs/agency.md) |
| Harnesses | [process-harness.md](specs/process-harness.md) · [conversational-harness.md](specs/conversational-harness.md) |
| Learning | [learning.md](specs/learning.md) |
| Control and evidence | [governance.md](specs/governance.md) · [trail.md](specs/trail.md) · [station.md](specs/station.md) |
| Interfaces | [cli.md](specs/cli.md) · [cockpit.md](specs/cockpit.md) |

## Conventions

- Documentation is in English. AOPs are written in **Structured Portuguese**; catalogs use Portuguese keys; CLI commands are Portuguese. The [glossary](glossary.md) fixes every name.
- Requirements have IDs (`EXE-05`, `CNV-11`); specifications cite them. Acceptance scenarios have IDs per phase (`S1B-02`); the roadmap and the demo script cite them.
- A phase tag (`[1a]` … `[4]`) says from which phase a requirement or a feature is mandatory.
- `[1d]` marks the planned [conversational evolution](roadmap.md#phase-1d--conversational-evolution). Its scenario catalog supports selection of the first delivery.
- Each document has one role. A fact lives in one document; others link to it.
- The formal basis is the FAOP paper (arXiv 2610.22061v2), kept locally in `old/docs/referencias/`.

## External references

- Ali M. Shanghooshabad. *FAOPs: Normal Forms and an Algebra for AI Agent Workflows*. arXiv:2610.22061v2. Local copy: `old/docs/referencias/2610.22061v2.pdf`.
- Tom Bocklisch, Thomas Werkmeister, Daksh Varshneya and Alan Nichol. *Task-Oriented Dialogue with In-Context Learning*. [arXiv:2402.12234v1](https://arxiv.org/abs/2402.12234v1). [Local copy](references/2402.12234v1.pdf). Basis for the dialogue command and repair scenarios.
- Receita Federal. [CNPJ Alfanumérico: official documentation and check-digit calculation](https://www.gov.br/receitafederal/pt-br/acesso-a-informacao/acoes-e-programas/programas-e-atividades/cnpj-alfanumerico/cnpj-alfa).
- Receita Federal. [First alphanumeric CNPJ issued, 31 July 2026](https://www.gov.br/receitafederal/pt-br/assuntos/noticias/2026/julho/receita-federal-gera-o-primeiro-cnpj-em-formato-alfanumerico).
- Andrej Karpathy. [autoresearch](https://github.com/karpathy/autoresearch): inspiration for the agentic research loop of the AutoResearch scenario.
