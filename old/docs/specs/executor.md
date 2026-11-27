# Especificação · Executor

O executor segue um blueprint do gatilho até um desfecho. O módulo é `executor`. O formato do blueprint está em [blueprint.md](blueprint.md). A trilha está em [trilha.md](trilha.md). As integrações estão em [integracoes.md](integracoes.md).

Regras atendidas: INT-27 a INT-35, INT-45 a INT-49, INT-58, INT-62.

## Princípios

1. **O executor só conhece o blueprint e as portas.** Ele não lê português estruturado, não compila e não conhece nenhuma integração concreta (INT-27).
2. **A trilha é a memória.** O executor não guarda estado próprio entre processos. Tudo o que ele precisa para continuar está na trilha.
3. **Retomar é repetir sobre o que já foi gravado.** Para continuar uma execução, o executor percorre o blueprint desde o início e usa os resultados gravados para os passos já concluídos. Ao chegar ao primeiro passo sem resultado, passa a executar de verdade. O replay da auditoria usa o mesmo mecanismo e nunca passa a executar de verdade.

## Portas que o executor recebe

| Porta | Uso |
| --- | --- |
| `BlueprintSource` | Obter o blueprint da AOP inicial e das chamadas. |
| `TrailPort` | Gravar eventos e evidências. Ler o histórico da execução. |
| `IntegrationPort` (uma por integração) | Executar uma ação e receber uma observação. |
| `Clock` | Hora e esperas. |
| `StepObserver` (opcional) | Execução passo a passo (D-78). O executor o chama antes de cada passo que ainda não começou, com a linha, o tipo e os valores que o passo vai ler. O observador só lê: nada vai para a trilha. |

O executor recebe também os **contratos** (`core.contracts.Contracts`): os tipos de campo, os contratos das integrações e os guardrails, já lidos do catálogo por quem monta as dependências. São dados puros, e o executor não importa `catalog` (D-35).

## Execução, chamadas e estado

- Uma **execução** começa com um identificador de AOP, uma versão, as entradas, o usuário e o papel de quem disparou.
- Cada invocação de AOP é uma **chamada**, com identificador próprio. A AOP inicial é a chamada raiz. Cada iteração de `para cada` é uma chamada filha da chamada em que o laço está.
- Cada chamada tem um **estado**: um mapa de nome de campo para valor. Ele começa com as entradas declaradas e nada mais.
- Ao terminar com `devolver`, a chamada entrega ao chamador só as saídas do contrato. Os outros campos são descartados.
- O endereço de um passo em uma execução é `(chamada, id do passo, iteração)`.
- Uma chamada já concluída não é percorrida de novo: o executor usa o desfecho e as saídas gravados.

## Semântica das construções

| Construção | O que o executor faz |
| --- | --- |
| Sequência | Executa os passos em ordem. |
| `action` com `op: compute`, `assign` | Calcula localmente, pela porta de cálculos locais. Valida a saída e grava no estado. |
| `switch` | Avalia a expressão, registra o valor e o caso escolhido em um evento `branch_taken` e segue o corpo do caso. Um valor sem caso segue o caso `otherwise`. |
| `action` com `op: invoke` | Segue o ciclo de uma ação externa, descrito abaixo. |
| `if` | Avalia as condições em ordem e executa o primeiro ramo verdadeiro. |
| `loop` | Executa o bloco, avalia `until` e repete até a condição ser verdadeira ou até `max_iterations`. No teto, aplica `on_exhausted`. |
| `foreach` | Cria uma chamada filha por item, até `max_items`. Reúne os campos coletados na ordem da lista de origem. |
| `interrupt` | Pausa a chamada e aguarda uma resposta válida. |
| `checkpoint` | Grava um evento com o estado completo da chamada e o nome do checkpoint. |
| `call` | Confere o escopo, cria a chamada filha com as entradas declaradas e, ao fim, grava as saídas no estado do chamador. |
| `return` | Confere as saídas obrigatórias e conclui a chamada como `concluido`. |
| `end` | Conclui a chamada com o desfecho indicado. |

### Expressões e argumentos

- Em uma condição ou argumento, um identificador é um campo quando sua raiz está em `reads` do passo ou do ramo. Fora disso, é um valor de enumeração (D-36).
- Ler um campo de `reads` que não está no estado é erro de contrato. Um membro ausente de um registro vale ausente, e o executor não o infere.
- Em `args`, um texto é uma expressão. Outros valores YAML são literais.
- As saídas de uma integração, de um cálculo local ou de uma AOP chamada vão para os campos de `writes` pela ordem do contrato (D-37).
- Todo valor gravado no estado é conferido contra o tipo do campo no catálogo.

### Ciclo de uma ação externa

1. **Conferir o escopo.** O recurso da integração precisa estar em `scope.resources` do blueprint da chamada em curso. Se não estiver, a ação é recusada e a execução para com erro de escopo (INT-29).
2. **Validar as entradas** contra o contrato da integração (INT-28).
3. **Gravar o início** da tentativa na trilha, com as entradas (INT-32).
4. **Acionar a porta**, com o prazo da tentativa.
5. **Gravar o resultado**: a observação, as evidências e o tempo.
6. **Validar a saída** contra o contrato e conferir a pós-condição, quando houver.
7. **Em caso de falha, prazo estourado ou validação reprovada**, repetir do passo 3 até `attempts`. Esgotadas as tentativas, aplicar `on_exhausted`. Sem `on_exhausted`, o tratamento é `pause`.

Uma exceção lançada por um adaptador conta como tentativa com falha. Um cálculo local não tem tentativas: ele grava só o início e o fim do passo, com a versão da função.

Uma integração de escrita com resultado incerto segue o tratamento declarado no catálogo antes de qualquer nova tentativa: conferir o efeito, repetir com a mesma chave de idempotência ou pedir conferência humana (INT-32). No MVP todas as integrações são de leitura, exceto a entrega do caso ao processo manual, que usa chave de idempotência.

### Pedido de assistência

Uma observação com resultado `assistencia` não conta contra as tentativas restantes nem é repetida. O executor grava a tentativa, abre o pedido (`assistance_requested`, com o motivo, o endereço e o ponto de retomada) e a chamada fica `aguardando_assistencia`. Quando o operador libera a janela (`assistance_finished`), o passo ganha um novo ciclo de tentativas, e a primeira leva ao adaptador o ponto de retomada.

### Tratamentos de esgotamento

| Valor | Efeito |
| --- | --- |
| `pause` | A chamada fica `aguardando_retomada`. O operador é avisado. Um comando de retomada tenta o passo de novo, com novas tentativas (MVP-D). |
| `end: <desfecho>` | A chamada conclui com o desfecho. |
| `continue_with: {campo: valor}` | Só em interrupções. Grava os valores e segue. |

A marca de parcial acompanha o valor. Todo campo calculado a partir de um valor parcial também é parcial, e as saídas da execução informam isso.

## Desfechos e propagação

- `concluido` é o desfecho de `return`.
- Outro desfecho vem de `end` e precisa estar declarado em `contract.outcomes`.
- Quando uma chamada filha termina com desfecho diferente de `concluido`, a chamada que a chamou termina com o mesmo desfecho.
- Em um `foreach`, o desfecho encerra só aquela iteração. A lista de saída recebe, naquela posição, o registro `{desfecho: <desfecho>}`. As outras iterações seguem.
- Um desfecho que sobe de uma chamada filha foi declarado por ela. O executor só exige a declaração em `contract.outcomes` para `end` e para tratamentos da própria AOP.

## Estados

| Estado da chamada | Significado |
| --- | --- |
| `em_andamento` | Há um passo em execução. |
| `aguardando_resposta` | Parada em uma interrupção. |
| `aguardando_retomada` | Parada depois de esgotar tentativas com `pause`. |
| `aguardando_assistencia` | Parada em uma ação de navegador que pede o operador na janela. |
| `concluida` | Terminou, com um desfecho. |

| Estado da execução | Quando |
| --- | --- |
| `em_andamento` | Alguma chamada está em andamento. |
| `aguardando` | Nenhuma chamada em andamento e ao menos uma aguardando. |
| `concluida` | A chamada raiz terminou. O desfecho da execução é o da raiz. |
| `falhou` | Erro de escopo, de contrato do blueprint ou erro interno. Não é um desfecho de negócio. |

## Rodar até onde der

Um comando de execução ou de retomada roda até a execução ficar `concluida`, `aguardando` ou `falhou`, e então o processo termina. Não há processo residente.

- **Só um comando conduz uma execução de cada vez.** Quem conduz toma a condução na trilha ao começar e a solta ao terminar (ver [trilha.md](trilha.md), "Condução"). Um segundo comando sobre a mesma execução grava o seu ato (resposta, retomada ou liberação da janela), não aciona nenhuma porta e informa que outro comando conduz (D-52).
- Quem conduz vê o ato gravado por outro terminal e libera a chamada que o esperava: dentro de um laço paralelo, por consulta periódica à trilha; fora dele, ao fim de cada passagem pelo blueprint (D-53).
- Quem conduz é quem avalia uma resposta. O comando de resposta de outro terminal espera o veredito por alguns segundos e informa a recusa, quando houver.
- Quando a execução fica `aguardando`, o comando informa quais chamadas aguardam, o quê e de quem.
- Um comando de resposta grava a resposta na trilha e retoma a execução.
- Na execução passo a passo, parar a pedido encerra o comando como uma queda: a execução fica em andamento e continua com a retomada após reinício.

## Laço paralelo

- As iterações de um `foreach` com `parallel: K` rodam concorrentemente, com no máximo K ao mesmo tempo. A implementação usa tarefas assíncronas em um único processo.
- Cada integração tem um limite de concorrência no catálogo, que vale para a execução inteira. O executor respeita o menor entre K e esse limite. Uma tentativa só grava o início depois de obter a vaga da integração, e o prazo da tentativa não conta a espera pela vaga.
- As chamadas das iterações são criadas na ordem da lista, antes de qualquer uma rodar.
- Uma iteração que aguarda não ocupa vaga. As outras seguem (INT-34, MVP-C2).
- Enquanto alguma iteração trabalha, o executor consulta a trilha a cada meio segundo. Um ato de outro terminal faz as iterações que aguardam tentarem seguir, sem esperar as outras.
- O `foreach` só conclui quando toda iteração tem desfecho. Se alguma aguarda, a chamada do laço fica aguardando também.
- A lista coletada segue a ordem da lista de origem, seja qual for a ordem de término (MVP-C4).
- Um erro em uma iteração encerra o laço: as outras iterações são canceladas. Uma tentativa cancelada no meio fica sem resultado gravado e, em uma retomada, é tratada como tentativa perdida.
- Um `foreach` sem `parallel`, ou com `parallel: 1`, roda os itens em sequência.

## Intervenções

### Resposta a uma interrupção

1. O executor grava a pergunta, os campos a mostrar e os campos esperados, e a chamada fica `aguardando_resposta`.
2. Uma resposta chega pela trilha com usuário, papel e valores.
3. O executor confere se o papel tem a alçada da interrupção e valida os valores contra os tipos do catálogo. Uma resposta inválida é recusada e registrada, e a chamada continua aguardando.
4. Aceita a resposta, grava os campos no estado e segue (INT-45).
5. Se o prazo vencer antes, aplica `on_timeout`.

### Ajuste local

O executor não valida ajustes. Quem valida é o `studio` (ver [aprendizado.md](aprendizado.md)). O executor só os aplica:

1. Antes de cada passo, o executor lê os ajustes registrados na trilha para aquela chamada.
2. Ao chegar ao passo a partir do qual um ajuste vale, o executor passa a usar o blueprint da revisão ajustada para aquela chamada, daquele passo em diante. Os passos anteriores ainda pendentes seguem com a revisão anterior (D-64).
3. Os passos já concluídos mantêm a revisão que usaram (INT-48, INT-49).

### Retomada de um passo pausado

Um comando de retomada sobre uma chamada `aguardando_retomada` grava um evento de retomada com o usuário. O executor executa o passo de novo, com a contagem de tentativas reiniciada. As tentativas anteriores continuam na trilha (MVP-D3).

## Retomada após reinício

1. O executor lê da trilha os eventos da execução.
2. Percorre o blueprint desde o início. Para cada passo com resultado gravado, usa o resultado e não aciona nenhuma porta.
3. Uma tentativa com início gravado e sem resultado é tratada como tentativa perdida: o executor grava o fim dela como falha, com o motivo `tentativa_perdida`. Ela conta como tentativa e segue o tratamento de resultado incerto da integração: `repetir` e `repetir_com_chave` seguem para a próxima tentativa, com a mesma chave de idempotência, e `conferir` e `pedir_conferencia` pausam o passo.
4. Um resultado já gravado sem o fim do passo é aproveitado, sem novo contato: tentativa aprovada, resposta aceita ou prazo de interrupção vencido.
5. No primeiro passo sem resultado, passa a executar normalmente.

Consequência: todo cálculo local precisa ser uma função pura de suas entradas. Hora atual e valores aleatórios entram como entradas gravadas, nunca lidos dentro de um cálculo.

## Guardrails

- Em cada chamada, valem os guardrails do blueprint da chamada e os de todas as chamadas acima dela naquela rota (INT-23).
- O executor entrega a lista de guardrails em vigor, com a origem de cada um, a toda ação de efeito `model`.
- No MVP, o guardrail `sem_dados_pessoais_no_resumo` tem um verificador: uma função local que procura padrões de e-mail, telefone e CPF na saída do modelo e os nomes de pessoas que vieram nos dados enviados a ele ([integracoes.md](integracoes.md), "Cálculos locais"). O executor entrega ao verificador a saída e as entradas da tentativa. Reprovação conta como falha de validação da tentativa.
- Um guardrail sem verificador fica registrado como declarado e não verificado.

## Limites em execução

- Cada tentativa tem prazo, aplicado pelo executor.
- O executor soma o tempo de máquina e as chamadas de modelo da execução. Ao atingir `limits.declared` da AOP inicial, para a chamada com `aguardando_retomada` e avisa o operador.
- Um comando de retomada sobre essa pausa libera um novo ciclo de tentativas daquele passo além do teto. O evento registra quem liberou (D-38).
- O custo é medido em chamadas de modelo e nos caracteres enviados ao modelo e recebidos dele. Os agentes não informam consumo de tokens de forma comum a todos. Os caracteres das outras integrações, como as páginas dos sites, são contados à parte.

## O que vai para a trilha

Para cada passo executado: chamada, id do passo, linha, revisão efetiva, entradas, saídas, tentativas, tempos, recurso autorizado, guardrails em vigor e intervenções. A lista de eventos está em [trilha.md](trilha.md).

## Testes

- Testes de unidade usam integrações falsas, trilha em memória e relógio de teste. Os mesmos testes rodam também sobre a trilha em SQLite.
- Um erro inesperado do próprio executor derruba o comando sem marcar a execução como `falhou`. A execução continua retomável (D-39).
- Um teste de propriedade derruba o processo depois de cada gravação na trilha, reinicia, continua e compara o resultado final com o de uma execução sem interrupção.
- Os cenários MVP-C, MVP-D e MVP-E têm testes de aceitação sobre o executor com integrações falsas, antes das integrações reais.
- O teste de propriedade roda também com o laço paralelo.
- O laço paralelo tem testes do limite de concorrência, da ordem da saída e da resposta dada por outro terminal durante a execução.
