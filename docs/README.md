# AOP Platform · Documentation

The Agentic Operational Procedures platform executes the bank's procedures as typed, versioned, auditable programs. Procedures use deterministic rules and declared model actions. The platform investigates gaps, proposes extensions for human authorization and turns recorded experience into governed, reusable knowledge.

The [repository start page](../README.md) shows how to install from the checkout and create a fresh station. The specifications describe the platform's contracts. The [roadmap](roadmap.md) records which capabilities have been delivered and the evidence for them.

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

- The technical specifications are in English. Operator guides present the Portuguese phrases and commands used in the demonstrations. AOPs are written in **Structured Portuguese**. Catalog keys and CLI commands are in Portuguese. The [glossary](glossary.md) defines the shared terms.
- Requirements have IDs (`EXE-05`, `CNV-11`); specifications cite them. Acceptance scenarios have IDs per phase (`S1B-02`); the roadmap and the demo script cite them.
- A phase tag (`[1a]` … `[4]`) says from which phase a requirement or a feature is mandatory.
- Phase tags include `[1d]` for [conversational evolution](roadmap.md#phase-1d--conversational-evolution), which covers compound turns, progress, current terms, scoped retrieval and interruptible presentations in text and voice.
- Each document owns its part of the contract. The other documents link to it.

## External references

- Ali M. Shanghooshabad. *FAOPs: Normal Forms and an Algebra for AI Agent Workflows*. arXiv:2610.22061v2. [Local copy](references/2610.22061v2.pdf). Formal basis for AOPs.
- Tom Bocklisch, Thomas Werkmeister, Daksh Varshneya and Alan Nichol. *Task-Oriented Dialogue with In-Context Learning*. [arXiv:2402.12234v1](https://arxiv.org/abs/2402.12234v1). [Local copy](references/2402.12234v1.pdf). Basis for the dialogue command and repair scenarios.
- Receita Federal. [CNPJ Alfanumérico: official documentation and check-digit calculation](https://www.gov.br/receitafederal/pt-br/acesso-a-informacao/acoes-e-programas/programas-e-atividades/cnpj-alfanumerico/cnpj-alfa).
- Receita Federal. [First alphanumeric CNPJ issued, 31 July 2026](https://www.gov.br/receitafederal/pt-br/assuntos/noticias/2026/julho/receita-federal-gera-o-primeiro-cnpj-em-formato-alfanumerico).
- Andrej Karpathy. [autoresearch](https://github.com/karpathy/autoresearch): inspiration for the agentic research loop of the AutoResearch scenario.
