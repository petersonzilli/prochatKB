# Especificação · Trilha e replay

A trilha é o registro permanente do que ocorreu em cada execução. Os módulos são `trail` e `replay`. O executor está em [executor.md](executor.md).

Regras atendidas: INT-31, INT-32, INT-41, INT-42, INT-48, INT-49, INT-57 a INT-62.

## Princípios

1. **Só de acréscimo.** Nenhum evento é alterado ou apagado (INT-57). O banco recusa `UPDATE` e `DELETE` nas tabelas de eventos por gatilhos.
2. **A trilha é suficiente.** Com a trilha e as evidências, é possível retomar uma execução e fazer o replay, sem o repositório Git e sem contatar o mundo.
3. **Conteúdo grande fica fora do banco.** Capturas de tela, páginas e documentos ficam em arquivos nomeados pelo hash do conteúdo. O banco guarda o hash.

## Armazenamento

- Banco: `~/.aopkb/trilha.sqlite`, em modo WAL, para permitir um processo gravando e outros lendo.
- Evidências: `~/.aopkb/evidencias/<2 primeiros caracteres>/<sha256>`.
- Um arquivo de evidência nunca é regravado. O mesmo conteúdo tem o mesmo nome.

## Tabelas

| Tabela | Conteúdo | Chave |
| --- | --- | --- |
| `runs` | Uma linha por execução: AOP, versão, entradas, usuário, papel, modo de dados, horário. | `run_id` |
| `calls` | Uma linha por chamada: execução, chamada-mãe, AOP, versão, passo, iteração e posição do item que a criaram. | `run_id` e `call_id` |
| `events` | Os eventos, em ordem. | `event_id` crescente |
| `revisions` | Texto canônico e blueprint de cada revisão efetiva, pelo hash. | `revision_id` (hash) |
| `evidence` | Metadados de cada evidência: hash, tipo, tamanho, evento de origem. | `sha256` |
| `custody` | A cadeia de custódia da estação: cada backup gerado e cada restauração, com horário, usuário, papel e dados (D-79). | `seq` crescente |

Os estados de execução e de chamada não são gravados. Eles são calculados a partir dos eventos, por funções puras de `core.history` (D-32).

A trilha gera os identificadores: `E-0001` para a execução e `C-01` para a chamada. O identificador de chamada é único dentro da execução (D-33).

Os gatilhos que recusam `UPDATE` e `DELETE` valem para as seis tabelas. O esquema é o 2 (D-80), guardado em `PRAGMA user_version`; a trilha não abre outro.

As propostas e as publicações têm tabelas próprias no mesmo banco, descritas em [aprendizado.md](aprendizado.md).

## Eventos

Todo evento tem: `event_id`, `run_id`, `call_id`, `step_id`, `iteration`, `line`, `revision_id`, `type`, `at` (horário), `actor` (usuário e papel, ou `executor`), `data` (JSON) e `evidence` (lista de evidências).

- `iteration` é o caminho de iterações de `loop` em que o passo rodou: vazio fora de laço, `2` na segunda volta, `2.1` em um laço dentro de outro. As iterações de `foreach` são chamadas filhas e não entram nesse caminho.
- `data` só aceita valores representáveis em JSON. Datas entram como texto.
- As evidências de um evento entram na tabela `evidence` na mesma transação do evento.

| Tipo | Quando | Dados principais |
| --- | --- | --- |
| `run_started` | Gatilho. | Entradas, usuário, papel, modo de dados, o hash do retrato dos contratos do catálogo, guardado como evidência (D-62), e a versão do código (`code`): versão do pacote, commit, se havia alteração não commitada e os formatos de blueprint e trilha que ele lê (D-82). |
| `call_started` | Início de uma chamada. | Entradas da chamada, rota de chamada, guardrails em vigor. |
| `step_started` | Início de um passo. | Campos lidos e seus valores. |
| `attempt_started` | Início de uma tentativa de ação externa. | Número da tentativa, integração, recurso, entradas, prazo, chave de idempotência. |
| `attempt_finished` | Fim de uma tentativa. | Resultado (`ok`, `falha`, `prazo`, `reprovada`, `assistencia`), motivo, observação, evidências, duração, caracteres enviados e recebidos, e a conferência de cada guardrail. Uma tentativa perdida em uma queda tem resultado `falha` e motivo `tentativa_perdida`. |
| `step_finished` | Fim de um passo. | Campos gravados e seus valores, campos parciais, ponto de retomada de uma coleta parcial e, quando o passo encerra a chamada, o desfecho (`ended`). |
| `branch_taken` | Decisão de um `if` ou de uma escolha. | No `if`: o ramo, a condição e os valores lidos. Na escolha: a expressão (`by`), o valor (`key`) e a posição do caso (`case`), que é nula quando o valor caiu em `outro`. |
| `checkpoint` | Passo de checkpoint. | Nome e estado completo da chamada. |
| `interrupt_opened` | Início de uma interrupção. | Pergunta, campos mostrados, campos esperados, alçada, prazo. |
| `answer_submitted` | Resposta recebida. | Usuário, papel, valores. |
| `answer_rejected` | Resposta recusada. | Motivo. |
| `answer_accepted` | Resposta aceita. | Valores gravados. |
| `interrupt_expired` | Prazo vencido. | Tratamento aplicado. |
| `step_paused` | Tentativas esgotadas com `pause`, ou limite atingido. | Motivo. |
| `retry_requested` | Comando de retomada de um passo. | Usuário, papel. |
| `assistance_requested` | Ação de navegador pede o operador. | Motivo, endereço da página. |
| `assistance_finished` | Operador liberou a janela. | Usuário. |
| `cua_action` | Cada ação elementar no navegador. | Camada (`roteiro`, `agente`, `operador`), ação, alvo, endereço, evidências. Quando o operador resolve o que o roteiro não resolveu, traz o registro `roteiro_superado`: roteiro, etapa, motivo e quem liberou. |
| `local_adjustment` | Ajuste local registrado pelo `studio`. | Revisão anterior, revisão nova, passo a partir do qual vale, usuário, alçada, justificativa, instrução anterior e instrução nova. |
| `call_finished` | Fim de uma chamada. | Desfecho, saídas. |
| `run_finished` | Fim da execução. | Desfecho, totais de tempo e de chamadas de modelo. |
| `run_failed` | Erro de escopo, de contrato ou interno. | Erro. Quando a conferência das entradas recusa uma chamada antes de `call_started`, traz a chamada (`call`), e o `revision_id` do evento é a revisão dela, para o replay (INT-60). |

## Observações e evidências

- Uma **observação** é o resultado gravado de um contato com o mundo. Fica em `attempt_finished`.
- Cada observação tem a saída tipada da integração e as evidências que a sustentam.

| Efeito | Evidências gravadas |
| --- | --- |
| API | Requisição e resposta do gateway, endereço de origem e horário da consulta. |
| Navegador | Por ação: endereço, horário, captura de tela e conteúdo da página (INT-41). |
| Modelo | Instrução, dados enviados, guardrails em vigor, saída bruta e saída validada (INT-42). |
| Arquivo | Hash do documento, página e linha do trecho encontrado. |

Dados pessoais de terceiros que não fazem parte do contrato da integração não são gravados na saída tipada. Exemplo: do documento dos Bombeiros, a integração devolve só Situação, página e linha.

## Revisões efetivas

- Cada evento de passo aponta para um `revision_id`.
- A tabela `revisions` guarda, para cada revisão: o blueprint, o texto canônico em português estruturado, a AOP, a versão publicada de origem, o commit de origem e a origem (`publicada`, `ajuste_local` ou `candidata`, esta para a execução de teste de um rascunho).
- O `revision_id` é o hash SHA-256 do YAML do blueprint.
- Uma revisão publicada entra na tabela na primeira vez em que é usada.
- Um ajuste local cria uma nova revisão, ligada à publicada de origem.
- A coluna `line` de cada evento é a linha do texto canônico **daquela revisão** (INT-62).

Com isso, o auditor abre o texto exato de cada passo sem depender do Git (INT-59).

## Condução

Só um comando conduz uma execução de cada vez (ver [executor.md](executor.md), "Rodar até onde der"). A trilha oferece a tomada e a soltura da condução:

- Na trilha em SQLite, a condução é uma trava de arquivo em `~/.aopkb/conducao/<execução>.lock`. O sistema operacional solta a trava quando o processo termina, mesmo em uma queda.
- A condução não é um registro: não entra no banco, não aparece no replay e não muda nenhum evento.
- Gravar um evento não exige a condução. É assim que a resposta de outro terminal chega a quem conduz.

## Cadeia de custódia

A tabela `custody` registra o que acontece com a estação inteira, fora das execuções. É escrita pela `cli`, em [cli.md](cli.md), "Backup e restauração".

| Tipo | Quando | Dados |
| --- | --- | --- |
| `backup` | Na estação de origem, depois de gravar o arquivo. | Nome do arquivo, hash do manifesto, se levou os segredos, contagens. |
| `restore` | Na estação restaurada, depois de conferir e pôr no lugar. | Nome do arquivo, hash do manifesto, data e máquina do backup, máquina da restauração, se restaurou os segredos e o que foi conferido. |

O backup não contém o próprio registro `backup`, porque ele é gravado depois. A estação restaurada recebe a tabela inteira da origem e acrescenta o `restore`. Assim, a custódia anterior segue junto.

## Consultas que a trilha oferece

| Consulta | Uso |
| --- | --- |
| Eventos de uma execução, em ordem | Retomada e replay. |
| Resultado gravado de um passo, por `(chamada, passo, iteração)` | Retomada e replay. |
| Chamadas aguardando, com o motivo | Aviso ao operador e painel. |
| Intervenções de uma execução | Aprendizado. |
| Linha do tempo de uma chamada, com as linhas da AOP | Acompanhamento e depuração. |
| Revisões usadas em uma execução e os passos de cada uma | Auditoria de ajuste local (MVP-F5). |
| Totais de tempo, tentativas e chamadas de modelo | Limites e indicadores. |

## Replay

O replay reaplica a lógica de uma execução sobre o que está gravado (INT-60).

### Como funciona

1. O `replay` monta o mesmo interpretador do `executor`, gravando em uma trilha em memória, com estas substituições (D-63):
   - a fonte de blueprints é a tabela `revisions`: cada chamada começa com a revisão que a chamada gravada usou, e os ajustes locais gravados valem nos mesmos passos;
   - toda porta de integração com efeito externo devolve a observação gravada para aquela tentativa;
   - os atos de pessoas são reaplicados na ordem em que foram gravados: respostas, inclusive as recusadas, retomadas e liberações da janela;
   - os contratos do catálogo vêm do retrato guardado no início da execução (D-62);
   - o prazo de uma interrupção vence no replay quando venceu na trilha. O replay não lê o relógio.
2. Os cálculos locais, as condições e as escolhas são **recalculados**.
3. A cada passo, o replay compara o recalculado com o gravado: campos gravados, campos parciais, ramo ou caso escolhidos e desfecho. No fim, compara o término de cada chamada e o da execução.
4. Uma chamada do replay corresponde à chamada gravada que ocupa o mesmo lugar: mesma chamada-mãe, passo, iteração e posição do item. Os identificadores não são comparados, porque em um laço paralelo eles dependem da ordem de chegada.
5. A trilha gravada só é lida. Uma execução que ainda aguarda também pode ser refeita: o replay para no mesmo ponto, e o passo em aberto aparece como `em_aberto`.

O módulo `replay` não importa `adapters` nem `gateway`. Um teste confere isso.

### O que o auditor vê

Para cada passo, ao avançar:

- a AOP, a versão de origem e a revisão efetiva;
- a linha do português estruturado, com as linhas vizinhas;
- os valores lidos e gravados;
- as tentativas, com as evidências;
- a decisão tomada e quem a tomou, quando houve intervenção;
- o resultado da comparação: `confere`, `diverge`, com a diferença, `outra_versao`, para um cálculo local que mudou de versão desde a execução, ou `em_aberto`, para um passo que a execução ainda não concluiu;
- o tipo do passo, que permite ver em detalhe só os tipos que interessam ([cli.md](cli.md), "Passo a passo").

### Divergência

Uma divergência significa que a lógica recalculada não reproduz o que foi gravado. O replay mostra o passo e a diferença e continua com o valor gravado. As causas possíveis são uma função de cálculo local que mudou sem subir a versão ou uma função que não é pura.

Quando a versão de uma função local na estação não é a que a trilha registrou, o replay não tem a função da época. O passo não é uma divergência: fica como `outra_versao`, com as duas versões, e o replay segue com o valor gravado. O resumo do replay lista esses passos à parte (D-98). A versão fica no código da função ([integracoes.md](integracoes.md), "Cálculos locais").

Também são divergências: um passo gravado que o replay não refez, um passo que o replay concluiu e a trilha não tem, uma tentativa pedida sem observação gravada e um ato de pessoa que não pôde ser reaplicado.

### Limites

- Uma execução anterior ao registro dos contratos na trilha (D-62) é refeita com o catálogo da estação, se ele existir.
- As funções de cálculo local são as da estação no momento do replay. É isso que a comparação confere.
- Uma tentativa perdida em uma queda, em integração com tratamento `conferir` ou `pedir_conferencia`, pausou o passo na execução. O replay não reproduz essa pausa e a aponta como divergência.
- Quando um limite de tempo de máquina ou de chamadas de modelo pausou um passo de um laço paralelo, a ordem de chegada pode fazer o replay atingir o limite em outro item.

## Testes

- Gatilhos de banco recusam alteração e remoção nas seis tabelas.
- As duas implementações de `TrailPort` (SQLite e memória) passam pelo mesmo conjunto de testes de contrato.
- A condução de uma execução é exclusiva entre duas conexões e fica livre quando a conexão fecha.
- O replay confere em todos os passos para: fluxo sem pausa, pergunta com respostas recusadas e aceita, laço paralelo, execução ainda aguardando, pausa com retomada, prazo de interrupção vencido e ajuste local.
- Uma função local alterada aparece como divergência em um só passo, e o replay segue com o valor gravado.
- O replay roda com a rede desligada e com o repositório `base/` ausente (MVP-F4).
- Ao fim de cada cenário de aceitação, toda execução gravada passa pelo replay, que precisa conferir em todos os passos e chegar ao mesmo estado (`tests/conftest.py` e `tests/aceitacao/conftest.py`).
