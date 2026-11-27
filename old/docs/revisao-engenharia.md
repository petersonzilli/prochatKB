# Revisão de engenharia e arquitetura

O diagnóstico da fase R do [roadmap](roadmap.md). Ele revisa o `aopkb` pela régua de boas práticas de D-97, em [decisoes.md](decisoes.md). O `cnpjota` fica fora. Cada entrega de R-01 a R-07 tem uma seção aqui. Nada neste documento muda código: as mudanças só entram depois do retorno da operação em PL-01 e do aceite de cada achado em R-07.

## R-01 · Medições de base

Medido em 17/11/2026, no commit `42b3782`. São a régua para comparar o antes e o depois de cada mudança desta fase. As ferramentas rodaram de passagem, por `uvx` e `uv run --with`, sem entrar no `pyproject.toml`.

### Como medir de novo

| Medida | Comando |
| --- | --- |
| Tempo da suíte e de cada teste | `uv run pytest -p no:cacheprovider --durations=0` |
| Cobertura de linhas e ramos | `uv run --with pytest-cov pytest --cov=aopkb --cov-branch` |
| Complexidade ciclomática | `uvx radon cc src/aopkb -s -a` |
| Índice de manutenção | `uvx radon mi src/aopkb -s` |
| Duplicação textual, blocos de 6 linhas ou mais | `uvx --from pylint symilar --duplicates=6 --ignore-comments --ignore-docstrings --ignore-imports <arquivos>` |
| Estilo, regras padrão do ruff | `uv run ruff check src/aopkb tests --statistics` |
| Estilo, conjunto amplo | `uv run ruff check src/aopkb --select E,W,F,I,B,UP,SIM,C4,PL,RUF,PERF,PTH,RET,ARG,C90 --statistics` |
| Formatação | `uv run ruff format --check src/aopkb tests` |
| Tipos, mypy | `uv run --with mypy --with types-PyYAML mypy src/aopkb --ignore-missing-imports` (e com `--strict`) |
| Tipos, pyright | `uv run --with basedpyright basedpyright --level error src/aopkb` |

### Tamanho

O `aopkb` tem 12.533 linhas não vazias em 85 arquivos, mais 1.485 linhas de templates do painel. Os testes têm 7.427 linhas em 60 arquivos.

| Módulo | Linhas | Arquivos | Parte |
| --- | ---: | ---: | ---: |
| `cli`, sem o painel | 2.625 | 17 | 21% |
| `cli/painel` | 1.976 | 10 | 16% |
| `executor` | 1.291 | 5 | 10% |
| `core` | 1.109 | 11 | 9% |
| `adapters` | 932 | 6 | 7% |
| `compiler` | 707 | 2 | 6% |
| `language` | 685 | 4 | 5% |
| `gateway` | 634 | 6 | 5% |
| `trail` | 472 | 4 | 4% |
| `learning` | 452 | 4 | 4% |
| `studio` | 438 | 4 | 3% |
| `replay` | 376 | 2 | 3% |
| `users` | 279 | 2 | 2% |
| `registry` | 235 | 4 | 2% |
| `catalog` | 197 | 2 | 2% |
| `browser` | 123 | 1 | 1% |

Os maiores arquivos são `executor/engine.py` (1.183 linhas), `compiler/compiler.py` (784), `cli/painel/arquiteto.py` (563), `language/parser.py` (510) e `adapters/cua.py` (488).

### Testes

A suíte padrão tem 469 testes e passa inteira. Ela leva 153 segundos de relógio numa máquina de desenvolvimento: 110 s nos testes em si, 28 s na preparação e 13 s no encerramento.

| Pasta | Testes (`def test_`) | Tempo | Parte do tempo |
| --- | ---: | ---: | ---: |
| `aceitacao` | 40 | 71,3 s | 47% |
| `unit/cli`, telas do painel | 59 com o resto de `unit/cli` | 27,7 s | 18% |
| `unit/executor` | 40 | 13,8 s | 9% |
| `unit/adapters` | 26 | 13,4 s | 9% |
| `unit/learning` | 11 | 10,2 s | 7% |
| `unit/gateway` | 7 | 5,7 s | 4% |
| `unit/cli`, sem o painel | | 5,2 s | 3% |
| As outras dez pastas juntas | 106 | 4,2 s | 3% |

As outras dez incluem `unit/cnpjota`, com 26 testes e 0,9 s, que roda na mesma suíte embora o `cnpjota` fique fora da revisão. A contagem por `def test_` soma 289, menos que 469 porque os testes parametrizados contam uma vez por caso na suíte. O teste mais lento leva 3,9 s: `test_interromper_em_qualquer_gravacao_nao_muda_o_resultado`, em `unit/executor/test_resume.py`. Os 25 mais lentos estão todos entre 1,7 s e 3,9 s e são de aceitação, das telas do painel, do executor ou do CUA: todos sobem a estação, o gateway ou o Chrome sem janela.

Três fatos de fora dos números:

- **Nenhum teste é marcado `ao_vivo`.** O marcador está declarado no `pyproject.toml`, e o `CLAUDE.md` ensina `uv run pytest -m ao_vivo`, mas o comando não coleta nada.
- **A suíte deixa um processo do gateway rodando** ao terminar, numa pasta temporária. Aconteceu nas duas rodadas da medição e confirma o PL-06.
- **Um aviso de depreciação:** `starlette.testclient` com `httpx`, em `tests/unit/cli/test_painel.py`.

### Cobertura

A suíte cobre 91,8% das linhas e 86,9% dos ramos do `aopkb`, ou 90,6% juntando os dois. Com a medição, ela leva 199 s.

| Módulo | Linhas | Ramos |
| --- | ---: | ---: |
| `cli`, sem o painel | 86% | 85% |
| `catalog` | 89% | 81% |
| `replay` | 92% | 76% |
| `cli/painel` | 90% | 81% |
| `gateway` | 90% | 85% |
| `studio` | 93% | 85% |
| `language` | 93% | 87% |
| `compiler` | 92% | 90% |
| `trail` | 93% | 90% |
| `browser` | 96% | 79% |
| `executor` | 95% | 90% |
| `adapters` | 95% | 93% |
| `registry` | 96% | 89% |
| `users` | 97% | 88% |
| `learning` | 97% | 92% |
| `core` | 97% | 92% |

O gateway roda em processo próprio, que a medição não acompanha. A cobertura dele está subestimada, e `gateway/__main__.py` aparece com 0%. Os arquivos com menos cobertura são do comando: `cli/arquivo.py` (49%), `cli/operacao.py` (66%) e `cli/estacao.py` (77%). Os ramos do replay (76%) são o ponto fraco fora do `cli`, num módulo do qual a auditoria depende.

Com a medição ligada, o Python acusa 1.836 conexões SQLite abertas e nunca fechadas, como `ResourceWarning`. Sem ela, os avisos não aparecem no relatório.

### Complexidade

O radon analisou 960 blocos, entre funções, métodos e classes. A média é 4,3, nota A. A distribuição: 743 A, 139 B, 54 C, 16 D, 4 E e 4 F. A nota vai de A (até 5) a F (mais de 40).

| Bloco | Arquivo | Complexidade | Linhas |
| --- | --- | ---: | ---: |
| `_Replayer._compare` | `replay/engine.py` | 67 (F) | 75 |
| `_Parser._statement` | `language/parser.py` | 66 (F) | 131 |
| `auditar` | `cli/auditoria.py` | 51 (F) | 98 |
| `from_intervention` | `learning/drafting.py` | 48 (F) | 75 |
| `problems` | `catalog/loader.py` | 36 (E) | 57 |
| `indicators` | `learning/indicators.py` | 35 (E) | 62 |
| `_Printer.step` | `language/printer.py` | 35 (E) | 65 |
| `restore` | `cli/backup.py` | 35 (E) | 86 |
| `Reader.summary` | `cli/leitura.py` | 30 (D) | 30 |
| `Executor._invoke` | `executor/engine.py` | 26 (D) | 75 |
| `_ScriptRun._recover` | `adapters/cua.py` | 26 (D) | 69 |

O índice de manutenção do radon dá nota C a três arquivos: `executor/engine.py`, `compiler/compiler.py` e `language/parser.py`. `replay/engine.py` tem nota B. Os outros 81 têm nota A.

### Duplicação textual

Blocos idênticos de 6 linhas ou mais: 25 linhas no código (0,17%) e nenhuma nos testes. A repetição que a fase procura não é de copiar e colar. Ela é de comportamento coberto mais de uma vez, ou de lógica parecida escrita de outro jeito, e aparece em R-03 e R-05.

### Estilo

O projeto não configura o ruff: não há seção `[tool.ruff]` no `pyproject.toml`, e o ruff 0.17.5 entra só como dependência de desenvolvimento.

- **Regras padrão do ruff:** 142 apontamentos, 33 no código e 109 nos testes. Os mais numerosos são 109 `noqa` que não suprimem mais nada (`RUF100`). Dos outros, os que podem esconder defeito são 8 `B023`, uma função dentro de um laço que usa a variável do laço, e 2 `ASYNC230`, `open` bloqueante dentro de função assíncrona.
- **Formatação:** 127 de 145 arquivos mudariam com `ruff format`. O código usa linhas longas: 2.500 linhas passam de 88 caracteres, e 663 passam de 120.
- **Conjunto amplo, só no código:** sem contar o tamanho de linha (2.483), são 234 apontamentos. Os maiores grupos: 37 funções complexas demais (`C901`), 32 com argumentos demais (`PLR0913`), 29 importações dentro de funções (`PLC0415`), 15 com ramos demais e 14 com retornos demais.

### Tipos

Não há verificador de tipos no projeto, mas o código já é quase todo anotado.

- **mypy, modo padrão:** 60 erros em 17 de 85 arquivos. A maioria é de anotação: argumentos `object` onde o tipo é conhecido, como em `cli/usuarios.py` (13), e `None` não descartado antes do uso, como `CallEnd | None` em `executor/engine.py` (10). Por tipo: 24 `arg-type`, 13 `attr-defined`, 9 `union-attr`.
- **mypy `--strict`:** 91 erros em 30 arquivos. Só 31 a mais que o padrão, o que mostra pouca anotação faltando.
- **pyright, nível erro:** 84 erros. Por tipo: 33 de argumento, 17 de atributo, 11 de `None` não descartado e 6 ciclos de importação. Os ciclos passam todos por `cli/estacao.py` e `cli/painel/__init__.py`.

### O que as medições já apontam

São pistas para as próximas entregas, não achados. Cada uma será conferida no código antes de virar achado.

- **R-02, arquitetura:** o `cli` é 37% do código, mais que o executor, o compilador e a linguagem juntos. O ciclo entre `cli/estacao.py` e o painel, e as 29 importações dentro de funções, sugerem uma fronteira entre comando e painel que não está no lugar.
- **R-03, testes:** a aceitação tem 9% dos testes e 47% do tempo. As telas do painel, mais 18%. É ali que a sobreposição com os testes de módulo pesa mais. O marcador `ao_vivo` sem nenhum teste e o processo do gateway que sobra também entram.
- **R-04, simplificação:** as quatro funções de nota F, e os três arquivos de manutenção C. `_Replayer._compare` é a mais complexa e está no módulo com menos ramos cobertos.
- **R-05, reúso:** a lógica entre comando e painel. A duplicação textual é baixa, então o reúso a procurar é de forma, não de texto.
- **R-06, boas práticas:** não há configuração de ruff, verificador de tipos, cobertura nem CI. Os números acima dizem o tamanho de cada adoção: o ruff com as regras padrão é barato, a formatação muda quase todos os arquivos, e o mypy padrão pede cerca de 60 correções. As 1.836 conexões SQLite que não se fecham entram aqui, como gestão de recursos.

## R-02 · Retrato da arquitetura

Lido em 18/11/2026, no commit `6dfed30`, depois das entregas PL-02 a PL-07.

### Contexto (C4, nível 1)

Uma estação roda num computador só, o do operador. As pessoas usam a linha de comando ou o painel, com um usuário próprio e um papel por ato. A estação conversa com três coisas de fora dela: os sites, que ela lê pelo gateway ou pelo Chrome (o CNPJota local, os Bombeiros, o cnpj.biz como opção); o agente de linha de comando, que atende os nós de modelo (Devin, Claude Code, Codex ou Pi); e o Git, onde fica a base publicada.

### Contêineres (C4, nível 2)

```text
 pessoa ──▶ aopkb (linha de comando)  ─┐
 pessoa ──▶ aopkb painel :8795 ────────┤  mesmo pacote, mesma rotina, processos distintos
           (conduções em threads,      │
            backup automático)         ▼
                         ~/.aopkb: trilha.sqlite · usuarios.sqlite · evidencias/ · base/ (Git) · rascunhos/
                                       │
          gateway :8765 (processo) ◀───┤  integrações de site e de arquivo
          Chrome (CDP, com janela) ◀───┤  CUA, a verificação de acesso fica com a pessoa
          agente (processo filho)  ◀───┘  nós de modelo
```

`trilha.sqlite` tem três donos: `trail` (eventos, revisões, evidências, custódia), `registry` (o índice das versões publicadas) e `learning` (as propostas). Cada um abre a própria conexão.

### Componentes (C4, nível 3)

O grafo real de importações bate com as regras de `modules.md`. `tests/unit/test_dependencias.py` as garante.

| Camada | Módulos | Efeitos |
| --- | --- | --- |
| Núcleo | `core`, `language`, `compiler`, `executor`, `replay` | Nenhum. O executor só chega ao mundo pelas portas, inclusive o relógio. |
| Domínio com memória | `trail`, `registry`, `learning`, `users`, `studio`, `catalog` | SQLite, Git e arquivos. `learning` lê o relógio direto (`datetime.now`) em `proposals.py`, sem a porta `Clock`. |
| Borda | `adapters`, `gateway`, `browser` | Rede, Chrome, processos filhos. |
| Interfaces | `cli` (17 arquivos) e `cli/painel` (10) | Tudo o que sobra, inclusive a montagem da estação. |

### Onde o código se afastou da régua

1. **`cli` é duas coisas.** Metade são comandos do typer (`app`, `sessao`, `usuarios`, `estacao`, `autoria`, `operacao`, `propostas`, `auditoria`). A outra metade são serviços da estação que as duas interfaces usam (`station`, `backup`, `leitura`, `resumo`, `arquivo`, `horario`, `passo`, parte de `comum`). O painel fica dentro de `cli` e importa dos comandos: `estacao.publish_catalogs`, `estacao.test_agent` e até funções privadas, `propostas._pilot_report` e `passo._happened`. O ciclo que o pyright acusou é este: `cli/estacao.py` importa o painel para o comando `painel`, e o painel importa `cli/estacao.py`.
2. **A estação não tem ciclo de vida.** `Station` abre três conexões SQLite e não tem `close`; `GitRegistry` não tem `close`. Na linha de comando isso some com o processo. No painel, cada tela monta duas estações, uma no tratamento e outra para as pendências do cabeçalho, a cerca de 12 ms cada, e nenhuma é fechada. São as 1.836 conexões que a cobertura acusou.
3. **O núcleo funcional está de pé.** O único vazamento de efeito fora da borda é o relógio de `learning`. `core`, `language`, `compiler` e `replay` não leem arquivo, rede, ambiente nem relógio.
4. **Sem registro de operação.** Nenhum módulo usa `logging`. As conduções e o backup automático rodam em segundo plano no painel, e o que dá errado nelas só aparece na tela de quem estiver olhando.

## R-03 · Testes repetidos

Classificados pelos tamanhos de D-97: pequeno (só memória), médio (SQLite, Git, gateway na mesma máquina) e grande (Chrome, processo filho, várias peças juntas).

- **A pasta `unit/` tem testes grandes.** `unit/adapters/test_cua.py` sobe o Chrome; `unit/cli/test_painel_*.py` sobem a estação inteira, com gateway e Chrome; `unit/learning/test_rascunho_de_proposta.py` roda o fluxo principal. O nome da pasta diz pequeno, e o tempo diz grande: as telas do painel, sozinhas, são 18% do tempo.
- **O fluxo principal roda 23 vezes.** `start_main` ou `first_case` aparecem em 23 testes, e cada um monta a estação do zero: copia a semente, publica cinco AOPs em commits, sobe o gateway e roda a execução com o Chrome. A preparação soma 28 s da suíte. Os 54 testes que usam a fixture `station` ainda refazem o replay de cada execução no encerramento: uma boa garantia, que pesa nos 13 s de encerramento.
- **O mesmo ciclo é provado três vezes.** Da intervenção à v2: pela API em `aceitacao/test_mvp_f_aprendizado.py`, pela linha de comando no mesmo arquivo (`test_o_ciclo_pela_linha_de_comando`) e pelo painel em `unit/cli/test_painel_arquiteto.py` e `test_painel_operador.py`. A auditoria, idem: `aceitacao/test_mvp_f_auditoria.py` e `unit/cli/test_painel_auditoria.py`. Cada interface precisa provar a tradução (o formulário, o código de saída, a tela), não o ciclo de novo. Lidos um a um, em 18/11/2026, eles já fazem isso: o que se repete é a preparação do cenário, não a prova (A-06).
- **O marcador `ao_vivo` não tem teste.** O comando do `CLAUDE.md` não coleta nada. O fluxo ao vivo só foi provado à mão, nos ensaios.
- **A duplicação de texto é zero** em blocos de 6 linhas. A repetição é de cenário, não de código.

## R-04 · Simplificação

- **Separar a aplicação das interfaces.** Um pacote `aopkb.station` com a montagem e os serviços da estação, e duas interfaces irmãs, `aopkb.cli` e `aopkb.painel`, que só traduzem. Fecha o ciclo, acaba com o painel importando privado de comando e deixa `modules.md` com uma regra a mais: interface não importa interface.
- **Uma estação por processo do painel.** Montada uma vez, fechada no fim, com as conexões abertas uma vez. As conduções em thread continuam com a estação própria, porque o SQLite não divide a conexão entre threads.
- **As quatro funções de nota F.** `_Replayer._compare` (67) junta três tarefas: o fim das chamadas, o fim da execução e a montagem de cada passo. `_Parser._statement` (66) é uma cadeia de `if` por palavra inicial, que vira uma tabela de despacho. `auditar` (51) trata quatro modos num corpo só (`--trilha`, `--revisoes`, `--evidencia`, resumo). `from_intervention` (48) monta a proposta de cada tipo de intervenção num corpo só. O replay é o mais sensível: os ramos dele estão 76% cobertos, e a cobertura sobe antes da mudança.
- **Pouco código morto.** O vulture achou `catalog.loader.load_contracts`, sem uso. O resto que ele aponta são métodos chamados por nome (`_step_*`, `_llm_*`, validadores do pydantic, rotas e comandos).
- **Não juntar módulos pequenos.** `browser` (123 linhas), `catalog` (197) e `registry` (235) são pequenos, mas cada um tem uma responsabilidade e uma regra de dependência própria. Juntar não simplifica.

## R-05 · Reúso

- **A leitura de valores por tipo existe duas vezes.** `cli/comum.pairs` lê `campo=valor` da linha de comando, e `painel/operador._values` lê o formulário. As duas usam `read_value`, mas cada uma refaz a conferência contra o contrato. Uma função da aplicação, `entradas(contratos, nomes, brutos)`, serve às duas.
- **O candidato é montado igual em dois lugares.** `Revision.build(..., origin="candidata")` em `cli/autoria.py` e `painel/arquiteto.py`. Vai para o studio, junto com o compilar.
- **Os serviços que o painel pega dos comandos** (`publish_catalogs`, `test_integration`, `test_agent`, `_pilot_report`, `_happened`) vão para `aopkb.station`, com nome público.
- **O que poderia ser biblioteca à parte:** a linguagem e o compilador (`language`, `compiler`, `core`) são independentes do resto e já têm uma regra que os isola. Separá-los num pacote não traz ganho enquanto só este aplicativo os usa. Fica como possibilidade, não como achado.

## R-06 · Boas práticas

- **O formatador perdeu.** São 383 `# fmt: skip` no código: as linhas foram escritas longas, e cada bloco foi protegido do formatador um a um. Com `line-length` de 140 no ruff, `ruff format` aceita quase todas, e as marcas saem.
- **Supressões.** 31 `noqa` e 20 `type: ignore` no código. Com as regras padrão do ruff, 109 `noqa` do código e dos testes já não suprimem nada (`RUF100`).
- **Possíveis defeitos apontados pelo ruff.** 8 `B023`, uma função criada num laço que usa a variável dele, todos nos testes. Precisam ser lidos um a um: um teste que confere a variável errada passa sem conferir nada.
- **Tipos.** O mypy padrão acusa 9 `union-attr` no executor, um `None` não descartado antes do uso. Oito deles estão em `executor/engine.py`, todos `CallEnd | None` ou `CallEnd | _Waiting`, onde o fluxo garante o valor mas o tipo não diz.
- **Erros.** 10 `except Exception`, cada um com o porquê escrito, menos os dois de `learning/proposals.py`. O laço do backup automático (PL-07) engole qualquer erro inesperado sem deixar rastro.
- **Fronteiras como função de aptidão.** O teste próprio `test_dependencias.py` já cumpre o papel. O `import-linter` faria o mesmo com mais uma dependência. A regra nova, interface não importa interface, cabe no teste que existe.
- **Painel pelo OWASP ASVS nível 1, numa passada rápida.** Sessão com expiração, cookies `HttpOnly` e `SameSite=Strict`, formulário conferido contra forja, `Content-Security-Policy`, `X-Frame-Options`, `no-store`, `Host` só local, senha com tamanho mínimo e espera depois de erro. Nenhuma lacuna grave. A lista completa, item a item, não foi feita.
- **CI.** Não há. O commit `dfb257a` foi enviado com 28 testes falhando e corrigido no seguinte. Um CI teria barrado.

## R-07 · Achados priorizados

Custo e ganho em três níveis. O risco é o de a mudança quebrar algo que funciona hoje. A recomendação considera D-97: simplificar primeiro, e só preparar o que já se sabe que vai acontecer.

| Achado | Eixo | Custo | Ganho | Risco | Recomendação |
| --- | --- | --- | --- | --- | --- |
| **A-01** · CI no GitHub com ruff, mypy e a suíte padrão em cada push, com o Chrome do runner | R-06 | baixo | alto | baixo | Fazer primeiro. Barra o que foi enviado quebrado. |
| **A-02** · Uma estação por processo do painel, com `close` em `Station` e `GitRegistry` | R-02, R-04 | baixo | médio | médio | Fazer. Fecha as 1.836 conexões e tira cerca de 24 ms de cada tela. |
| **A-03** · `aopkb.station` para a aplicação; `cli` e `painel` como interfaces irmãs, sem import entre elas | R-02, R-04, R-05 | médio | alto | baixo | Fazer. Mudança mecânica, coberta pelos testes, com `modules.md` reescrito no mesmo commit. |
| **A-04** · Estação de teste pronta por sessão, com o fluxo principal já rodado, copiada para cada teste | R-03 | médio | alto | médio | Fazer. Corta a maior parte dos 28 s de preparação e as 23 execuções do fluxo principal. Medir antes e depois. |
| **A-05** · Os testes pelos tamanhos: `unit/` só pequenos; médios e grandes marcados e em pastas próprias | R-03 | baixo | médio | baixo | Fazer junto com A-04. Permite rodar só os pequenos enquanto se programa. |
| **A-06** · Interfaces testam só a tradução; o ciclo e a auditoria provados uma vez, na aceitação | R-03 | médio | médio | médio | Fazer depois de A-04, conferindo a cobertura antes e depois. |
| **A-07** · ruff configurado (140 colunas, regras padrão mais `B`, `UP`, `SIM`, `I`), `ruff format`, sem `fmt: skip` nem `noqa` sem uso, e os 8 `B023` dos testes lidos | R-06 | médio | médio | baixo | Fazer num commit só de formatação, sem outra mudança junto. |
| **A-08** · mypy no modo padrão, zerado, no CI; `--strict` depois, só no núcleo | R-06 | médio | médio | baixo | Fazer. Fica o mypy e não o pyright: o mypy tem o plugin do pydantic, que o projeto usa em todo contrato. |
| **A-09** · Quebrar `_Replayer._compare`, `_Parser._statement`, `auditar` e `from_intervention` | R-04 | médio | médio | médio | Fazer depois de subir a cobertura de ramos do replay. |
| **A-10** · `logging` da biblioteca padrão para as tarefas em segundo plano, num arquivo da estação | R-06 | baixo | médio | baixo | Fazer. O piloto vai precisar saber o que falhou sem ninguém olhando. |
| **A-11** · Uma leitura de entradas por tipo para as duas interfaces, e o candidato montado no studio | R-05 | baixo | baixo | baixo | Fazer junto com A-03. |
| **A-12** · O relógio de `learning` pela porta `Clock` | R-02 | baixo | baixo | baixo | Fazer junto com A-03. |
| **A-13** · Um teste `ao_vivo` do fluxo principal contra o CNPJota local, ou tirar o marcador | R-03 | baixo | médio | baixo | Criar o teste: é o caminho que a demonstração usa. |
| **A-14** · Medir a cobertura do gateway, que roda em outro processo | R-03 | baixo | baixo | baixo | Fazer só se A-06 precisar do número. |
| **A-15** · Passar o painel pela lista completa do ASVS nível 1 | R-06 | médio | baixo | baixo | Depois do piloto, se o painel sair da máquina local. |
| **A-16** · Trocar `test_dependencias.py` pelo `import-linter` | R-06 | baixo | baixo | baixo | Não fazer: o teste próprio já garante, sem dependência nova. |
| **A-17** · Separar `language` e `compiler` num pacote próprio | R-05 | médio | baixo | baixo | Não fazer enquanto só este aplicativo os usa. |
| **A-18** · Apagar `catalog.loader.load_contracts` | R-04 | baixo | baixo | baixo | Fazer em qualquer commit. |

A ordem sugerida: A-01, A-07 e A-08 primeiro, porque dão a rede de segurança das outras. Depois A-03 com A-11 e A-12, depois A-02, A-04 e A-05, A-06, A-09 e A-10. As mudanças só começam depois do retorno da operação em PL-01 e da escolha do dono do produto (D-97).
