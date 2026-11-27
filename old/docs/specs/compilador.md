# Especificação · Compilador

O compilador transforma uma AOP em português estruturado em um blueprint verificado. O módulo é `compiler`. A sintaxe está em [linguagem-aop.md](linguagem-aop.md). O formato de saída está em [blueprint.md](blueprint.md).

Regras atendidas: INT-01, INT-20 a INT-26, INT-62.

## Princípio

O compilador **confere o que o arquiteto declarou**. Ele não divide passos, não fatora trechos e não corrige nomes. Quando algo não confere, ele explica o problema e para. A única transformação que ele faz sozinho é marcar um laço para execução paralela quando o arquiteto pediu e a independência foi provada.

## Entradas e saída

| Entrada | Origem |
| --- | --- |
| Árvore sintática da AOP | `language` |
| Catálogos | `catalog` |
| Blueprints das AOPs chamadas | porta `BlueprintSource` |
| Blueprints publicados, para a busca de cópias | `registry`, entregue pelo `studio` |
| Registro de trechos declarados distintos | `registry`, entregue pelo `studio` |

A saída é um blueprint candidato ou uma lista de erros. Não há blueprint parcial.

## Etapas

As etapas rodam nesta ordem. Uma etapa só roda se a anterior passou.

### 1. Resolução de nomes

- Todo campo, integração, função, guardrail, recurso, papel e valor de enumeração existe no catálogo.
- Toda AOP chamada existe na versão pedida.
- Os argumentos de cada integração, função e chamada correspondem aos parâmetros declarados. Um parâmetro de tipo opcional (`T?`) pode faltar.
- O número de destinos de uma ação ou chamada corresponde às saídas, pela ordem do contrato (D-37).
- Um identificador em uma expressão é um campo do catálogo ou um valor de enumeração do catálogo.

### 2. FNF-1 · Decomposição

- Cada ação tem exatamente um efeito, que é o da integração no catálogo. `calcular` e a atribuição simples têm efeito `none`.
- Uma ação não pode acionar duas integrações.
- Uma integração de efeito `model` exige `instrucao`. As outras não a aceitam.
- Uma ação de efeito `browser` exige `pos_condicao`.

O compilador confere a declaração. Garantir que a integração faz um único contato com o mundo é responsabilidade de Engenharia, no catálogo.

### 3. FNF-2 · Tipagem

O compilador percorre o corpo carregando o conjunto de campos disponíveis, que começa com as entradas.

| Construção | Campos disponíveis depois |
| --- | --- |
| Ação, interrupção, chamada | Os de antes, mais os que o passo grava. |
| Sequência | O resultado de aplicar cada passo em ordem. |
| `se` com `senao` | Só os campos disponíveis ao fim de **todos** os ramos. |
| `se` sem `senao` | Os de antes. |
| `repetir` | Os de antes, mais os gravados pelo bloco, que roda ao menos uma vez. |
| `para cada` | Os de antes, mais a lista coletada. |

Verificações:

- Todo passo e toda condição lê só campos disponíveis naquele ponto.
- O tipo de cada argumento é o tipo do parâmetro. A regra de compatibilidade está abaixo.
- Depois de uma interrupção com `ao_expirar: seguir com ...`, só os campos citados em `seguir com` contam como disponíveis.
- Todo desfecho usado em `encerrar como`, em um tratamento ou vindo de uma AOP chamada fora de um `para cada` está declarado em `desfechos`.
- Uma condição lê só campos do estado e é de tipo lógico.
- Em todo `devolver`, as saídas obrigatórias estão disponíveis.
- Todo caminho termina em `devolver` ou `encerrar`.
- Dentro de `para cada`, o bloco não grava campos de fora.

**Compatibilidade de tipos.** O compilador confere o tipo e deixa a falta de valor para a execução:

- `T?` e `T` são compatíveis. Um valor ausente onde não pode faltar é recusado pelo executor (INT-28).
- `Inteiro` cabe em `Decimal`. `Qualquer` aceita tudo.
- Uma enumeração cabe em outra quando seus valores estão contidos na outra. Exemplo: `rota = rota_escolhida`.
- Um valor de enumeração escrito no texto precisa pertencer à enumeração do outro lado.
- Um texto entre aspas cabe em `Texto`, `Cnpj`, `Uf`, `Data`, `DataHora` e `Duracao`, ou em uma enumeração que o contenha. Um campo `Texto` não cabe em uma enumeração.
- `Lista[A]` cabe em `Lista[B]` quando `A` cabe em `B`.

### 4. FNF-3 · Fatoração

- **Ciclos.** O grafo de chamadas, incluindo a AOP em compilação, não tem ciclos.
- **Cópias exatas.** O compilador dá a cada passo um número pelo que ele faz: tipo, efeito, integração ou função, campos lidos e gravados, condição, tetos e passos internos. Nome e comentário não contam. Uma sequência de dois ou mais passos seguidos, no mesmo bloco, que aparece em mais de um lugar, nesta AOP ou em AOPs publicadas, é uma cópia exata. O erro traz um código do trecho, usado na declaração de trechos distintos.
- **Decisão do arquiteto.** Para cada cópia exata, o arquiteto fatora o trecho em uma AOP própria ou declara os trechos distintos, com justificativa. A declaração fica no registro. Enquanto houver cópia sem decisão, o blueprint não é emitido.
- **Limite do MVP.** Não há busca de cópias aproximadas. A assinatura registra `fnf3_search: exact_only` (D-12).

### 5. FNF-4 · Escopo

- **Recursos.** O compilador calcula os recursos usados pelas ações da AOP e soma os recursos dos blueprints chamados. O conjunto precisa ser igual ao declarado em `recursos`. Recurso faltando ou sobrando é erro.
- **Guardrails.** Todo guardrail declarado existe no catálogo. O blueprint guarda a origem de cada um. A soma por rota de chamada é feita pelo executor (ver [executor.md](executor.md)).
- **Alçadas.** Toda alçada usada em `solicitar` ou `ajustavel` está declarada no cabeçalho.

### 6. +B · Limites

O compilador soma o pior caso de cada caminho, de baixo para cima no grafo de chamadas.

| Construção | Tempo de máquina | Chamadas de modelo |
| --- | --- | --- |
| Ação | `tentativas × prazo` | `tentativas`, se o efeito for `model` |
| Sequência | Soma | Soma |
| `se` | Maior ramo | Maior ramo |
| `repetir` | `máximo × bloco` | `máximo × bloco` |
| `para cada` sequencial | `máximo de itens × bloco` | `máximo de itens × bloco` |
| `para cada` em paralelo até K | `teto(máximo de itens ÷ K) × bloco` | `máximo de itens × bloco` |
| Chamada | O `computed` do blueprint chamado | Idem |

A espera humana é somada à parte, pelos prazos das interrupções, com as mesmas regras e uma exceção: em um `para cada`, conta a espera de um item só, porque um item que aguarda não detém os outros (INT-34, D-48).

Verificações:

- Todo laço tem teto.
- Toda ação tem tentativas e prazo, próprios ou herdados da integração.
- Toda interrupção tem prazo e tratamento ao expirar.
- Todo `ao_esgotar` e `ao_expirar` leva a um tratamento com limite.
- O pior caso calculado não passa dos tetos declarados em `limites`.

Se tudo passa, a assinatura recebe `B`.

### 7. +O · Paralelismo

Para cada `para cada` com `em paralelo`:

- O bloco não grava campos de fora (já garantido pela FNF-2).
- Nenhuma integração do bloco, nem das AOPs que ele chama, tem acesso de escrita a um recurso, a menos que o catálogo declare a escrita independente por item (`escrita_independente`). O catálogo declara o acesso de cada integração: `leitura` ou `escrita` (D-47).
- O valor de K não passa do limite de concorrência de nenhuma integração do bloco, nem das AOPs que ele chama.

Se as três condições passam, o laço é marcado como paralelo e a assinatura recebe `O`. Se não passam, é erro: o arquiteto remove `em paralelo` ou corrige o bloco.

### 8. Assinatura e emissão

- Nível de IA: 0 se nenhuma ação tem efeito `model`, na AOP e nas chamadas. 1 se alguma tem.
- O compilador gera o texto canônico, anota a linha de cada passo e grava o hash do texto.
- O blueprint é emitido com chaves em ordem fixa.

## Erros

Todo erro informa código, linha do texto canônico, trecho e sugestão, em português (INT-14). Exemplo:

```text
C203 · linha 31 · campo lido antes de existir: "apresentacao"
  analise = calcular montar_analise com empresa = empresa, apresentacao = apresentacao
                                                                          ^^^^^^^^^^^^
Campos disponíveis neste ponto: empresa, recorte, rota, resultado.
"apresentacao" é gravado na linha 42, que vem depois. Mova este passo para depois dela.
```

| Código | Etapa | Erro |
| --- | --- | --- |
| C101 | Nomes | Campo que não existe no catálogo. |
| C102 | Nomes | Integração, função ou guardrail que não existe no catálogo. |
| C103 | Nomes | AOP ou versão chamada que não existe. |
| C104 | Nomes | Argumento que não corresponde a um parâmetro. |
| C151 | FNF-1 | `instrucao` ausente em ação de modelo, ou presente em outra ação. |
| C152 | FNF-1 | `pos_condicao` ausente em ação de navegador. |
| C201 | FNF-2 | Tipo de argumento diferente do tipo do parâmetro. |
| C202 | FNF-2 | Condição que não é lógica ou que lê algo fora do estado. |
| C203 | FNF-2 | Campo lido antes de existir. |
| C204 | FNF-2 | Saída obrigatória ausente em um caminho de conclusão. |
| C205 | FNF-2 | Caminho que não termina em `devolver` ou `encerrar`. |
| C206 | FNF-2 | Bloco de `para cada` que grava campo de fora. |
| C207 | FNF-2 | Desfecho não declarado. |
| C301 | FNF-3 | Ciclo de chamadas. |
| C302 | FNF-3 | Cópia exata sem decisão do arquiteto. |
| C401 | FNF-4 | Recurso usado e não declarado. |
| C402 | FNF-4 | Recurso declarado e não usado. |
| C403 | FNF-4 | Alçada usada e não declarada. |
| C501 | +B | Ação ou interrupção sem limite. |
| C502 | +B | Pior caso acima do teto declarado. |
| C601 | +O | Laço paralelo com escrita em recurso. |
| C602 | +O | Concorrência acima do limite de uma integração. |

## Testes

Cada código de erro tem ao menos um teste com um rascunho mínimo que o provoca. As quatro AOPs do MVP compilam sem erro e passam no teste de ida e volta (MVP-A4).
