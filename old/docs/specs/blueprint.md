# Especificação · Blueprint

O blueprint é o plano compilado que o executor segue. É o único artefato da AOP versionado no Git (INT-15). Os modelos ficam em `core`. Quem emite é o `compiler`. Quem lê é o `executor`, o `registry`, o `replay` e o gerador de texto de `language`.

Regras atendidas: INT-07 a INT-12, INT-15, INT-16, INT-26, INT-62.

## Propriedades

1. **Completo.** O executor não precisa de mais nada para rodar a AOP além do blueprint e dos blueprints das AOPs chamadas.
2. **Imutável.** Um arquivo publicado nunca é alterado. Mudança é novo arquivo, com nova versão (INT-11).
3. **Reversível.** O texto em português estruturado é gerado a partir do blueprint, sem perda de comportamento, contratos, chamadas, escopos ou comentários (INT-16).
4. **Legível em diff.** YAML com chaves em ordem fixa, uma por linha.

## Arquivo

- Local: `base/aops/<domínio>/<subdomínio>/<nome>.v<N>.blueprint.yaml`.
- Um arquivo por versão. As versões anteriores permanecem no repositório, porque outras AOPs podem chamá-las.
- Codificação UTF-8, final de linha `\n`.

## Formato

```yaml
blueprint: 2
aop: cadastro.empresas/analisar_empresa
version: 1
name: Analisar empresa
description: Decide a rota de análise de uma empresa pelo CNAE principal e devolve o resultado.

contract:
  inputs: [empresa, recorte]
  outputs: [analise]
  optional_outputs: [rota_escolhida, justificativa]
  outcomes: [concluido, encaminhado_ao_manual]

scope:
  resources:
    - {name: cnpjota, from: cadastro.empresas/analisar_empresa.v1}
    - {name: bombeiros_rs.documento, from: cadastro.empresas/consultar_bombeiros.v1}
    - {name: modelo, from: cadastro.empresas/analisar_empresa.v1}
    - {name: processo_manual, from: cadastro.empresas/analisar_empresa.v1}
  guardrails:
    - {name: sem_dados_pessoais_no_resumo, from: cadastro.empresas/analisar_empresa.v1}

alcadas:
  escolher_rota: [operador]
  ajustar_apresentacao: [operador]

limits:
  declared: {machine_time: 15min, human_wait: 24h, model_calls: 4}
  computed: {machine_time: 14min45s, human_wait: 24h, model_calls: 4}

calls:
  - cadastro.empresas/consultar_bombeiros.v1
  - cadastro.empresas/perfil_basico.v1

signature:
  fnf: 4
  fnf3_search: exact_only
  extensions: [B]
  ai_level: 1

source:
  text_sha256: 5a46359bff4b6d140d6578e045fc18be750602cc08c3fc835d96353b8270d673
  compiler: 0.1.0

body:
  - id: p1
    line: 21
    kind: action
    comment: O diretório do município não informa o CNAE. A ficha informa.
    effect: api
    op: invoke
    integration: cadastro.consultar_cnpj
    reads: [empresa]
    args: {cnpj: empresa.cnpj}
    attempts: 3
    timeout: 45s
    on_exhausted: pause
    writes: [ficha]

  - id: p2
    line: 28
    kind: switch
    comment: Uma regra aprendida entra como um valor a mais em um caso (INT-12).
    by: ficha.cnae_principal
    reads: [ficha]
    writes: [rota]
    branches:
      - when: [43.22-3-03]
        comment: Instalações de sistema de prevenção contra incêndio
        body:
          - id: p2.1.1
            line: 30
            kind: action
            effect: none
            op: assign
            args: {value: bombeiros}
            writes: [rota]
      - when: [62.01-5-01, 69.20-6-01, 47.12-1-00]
        comment: Atividades sem análise especializada
        body:
          - id: p2.2.1
            line: 32
            kind: action
            effect: none
            op: assign
            args: {value: perfil_basico}
            writes: [rota]
      - when: otherwise
        body:
          - id: p2.3.1
            line: 35
            kind: interrupt
            comment: 'Um CNAE sem caso não é erro: é uma pergunta para Operações.'
            role: operador
            question: Este CNAE ainda não tem rota aprovada. Qual encaminhamento seguir?
            show: [empresa.razao_social, empresa.cnpj, ficha.cnae_principal, ficha.cnae_descricao]
            fields: [rota_escolhida, justificativa]
            alcada: escolher_rota
            reads: [empresa, ficha]
            timeout: 24h
            on_timeout: {continue_with: {rota_escolhida: manual, justificativa: Prazo de orientação vencido.}}
            writes: [rota_escolhida, justificativa]
          - id: p2.3.2
            line: 43
            kind: if
            branches:
              - when: rota_escolhida == manual
                reads: [rota_escolhida]
                body:
                  - id: p2.3.2.1.1
                    line: 45
                    kind: action
                    comment: 'Transferência: a confirmação da entrega encerra a chamada.'
                    effect: api
                    op: invoke
                    integration: manual.entregar_caso
                    reads: [empresa, ficha, justificativa, recorte]
                    args: {empresa: empresa, ficha: ficha, recorte: recorte, justificativa: justificativa}
                    attempts: 3
                    timeout: 30s
                    on_exhausted: pause
                    writes: [protocolo]
                  - id: p2.3.2.1.2
                    line: 51
                    kind: end
                    outcome: encaminhado_ao_manual
          - id: p2.3.3
            line: 53
            kind: action
            effect: none
            op: assign
            reads: [rota_escolhida]
            args: {value: rota_escolhida}
            writes: [rota]

  - id: p3
    line: 55
    kind: switch
    by: rota
    reads: [rota]
    writes: [resultado]
    branches:
      - when: [bombeiros]
        body:
          - id: p3.1.1
            line: 57
            kind: call
            aop: cadastro.empresas/consultar_bombeiros
            version: 1
            reads: [empresa, ficha]
            args: {empresa: empresa, ficha: ficha}
            writes: [resultado]
      - when: otherwise
        body:
          - id: p3.2.1
            line: 59
            kind: call
            aop: cadastro.empresas/perfil_basico
            version: 1
            reads: [empresa, ficha]
            args: {empresa: empresa, ficha: ficha}
            writes: [resultado]

  - id: p4
    line: 61
    kind: action
    effect: model
    op: invoke
    integration: llm.redigir_resultado
    reads: [empresa, resultado, rota]
    args: {empresa: empresa, rota: rota, resultado: resultado}
    instruction: Escreva em até três frases o resultado da análise desta empresa. Use só os dados recebidos.
    adjustable_by: ajustar_apresentacao
    attempts: 2
    timeout: 2min
    on_exhausted: pause
    writes: [apresentacao]

  - id: p5
    line: 69
    kind: action
    effect: none
    op: compute
    function: montar_analise
    reads: [apresentacao, empresa, ficha, resultado, rota]
    args: {empresa: empresa, ficha: ficha, rota: rota, resultado: resultado, apresentacao: apresentacao}
    writes: [analise]

  - id: p6
    line: 70
    kind: return
    fields: [analise]
    reads: [analise]
```

O exemplo omite o passo `p3` e os finais, por brevidade.

## Campos do cabeçalho

| Chave | Conteúdo |
| --- | --- |
| `blueprint` | Versão do formato, hoje `2`. Só a versão atual é lida: quando o formato muda, os blueprints são gerados de novo (D-72). |
| `aop`, `version`, `name`, `description` | Identidade e descoberta. |
| `contract` | Entradas, saídas obrigatórias, saídas condicionais e desfechos. |
| `scope.resources` | Recursos usados pela AOP e pelas chamadas, cada um com a AOP de origem (INT-23). |
| `scope.guardrails` | Guardrails declarados pela própria AOP, com origem. Os guardrails vindos de quem chama são somados pelo executor em cada rota de chamada. |
| `alcadas` | Nome da alçada e papéis. |
| `limits.declared` | Os tetos escritos pelo arquiteto. |
| `limits.computed` | O pior caso somado pelo compilador (INT-24). |
| `calls` | AOPs chamadas diretamente, com versão. |
| `signature` | Assinatura (INT-26). |
| `source` | Hash do texto canônico e versão do compilador. |

## Passos

Todo passo tem:

| Chave | Conteúdo |
| --- | --- |
| `id` | Identificador posicional, estável: `p1`, `p2.1.1`. O primeiro número é a posição no corpo. Em um `if` ou em um `switch`, o segundo é o ramo ou o caso. Em um laço, o segundo é sempre `1`. |
| `line` | Linha do português estruturado canônico que originou o passo (INT-62). |
| `kind` | `action`, `if`, `switch`, `loop`, `foreach`, `interrupt`, `checkpoint`, `call`, `return`, `end`. |
| `comment` | Comentário do arquiteto. Opcional. |
| `reads`, `writes` | Campos lidos e gravados. Calculados pelo compilador. |

Uma sequência é uma lista de passos. Não há um `kind` próprio para ela.

Os valores de `args`, as condições e a `postcondition` são expressões em texto. Os valores de `continue_with` são literais.

Chaves por tipo:

| `kind` | Chaves próprias |
| --- | --- |
| `action` | `effect` (`none`, `api`, `browser`, `model`, `file`), `op` (`invoke`, `compute`, `assign`), `integration` ou `function`, `args`, `instruction`, `postcondition`, `adjustable_by`, `attempts`, `timeout`, `on_exhausted`. |
| `if` | `branches`: lista de `{when, reads, body}`. O último ramo pode ter `when: otherwise`. |
| `switch` | `by`: a expressão cujo valor escolhe o caso. `branches`: lista de `{when, comment, body}`, em que `when` é a lista de valores do caso. O último caso tem `when: otherwise` e é obrigatório. |
| `loop` | `until`, `max_iterations`, `on_exhausted`, `body`. |
| `foreach` | `item`, `source`, `max_items`, `parallel` (ausente ou número), `collect`, `body`. |
| `interrupt` | `role`, `question`, `show`, `fields`, `alcada`, `timeout`, `on_timeout`. |
| `checkpoint` | `name`. |
| `call` | `aop`, `version`, `args`. |
| `return` | `fields`. |
| `end` | `outcome`. |

## Validação na leitura

Os modelos de `core` recusam um arquivo com:

- versão de formato desconhecida ou chave desconhecida;
- `id` de passo repetido ou fora do formato posicional;
- ação cujo alvo não combina com `op` (`invoke` com `integration`, `compute` com `function`, `assign` sem alvo), ou efeito externo fora de `invoke`;
- escolha sem o caso `otherwise` no fim, ou com um valor em mais de um caso;
- alçada, chamada ou desfecho usados em um passo e não declarados no cabeçalho;
- duração fora do formato (`30s`, `5min`, `24h`, `3min10s`).

Essas conferências garantem só a coerência interna do arquivo. As formas normais são do compilador ([compilador.md](compilador.md)).

## Gravação

- A gravação é determinística: o mesmo blueprint produz sempre o mesmo texto.
- Chaves ausentes ou vazias não são gravadas.
- Listas de valores simples, `args`, tratamentos, limites, valores de um caso e itens de escopo ficam em uma linha. `calls` tem um item por linha.
- As durações são gravadas como o arquiteto as escreveu (D-34).

## Assinatura

| Chave | Valores | Significado |
| --- | --- | --- |
| `fnf` | 0 a 4 | A forma normal mais alta atendida. Só é publicado o blueprint com `fnf: 4`. |
| `fnf3_search` | `exact_only` | A busca de cópias cobriu só cópias exatas (INT-22). |
| `extensions` | lista de `B`, `O` | Extensões certificadas. |
| `ai_level` | 0, 1, 2, 3 | 0: nenhum modelo. 1: modelo como ferramenta, com fluxo fixo. 2 e 3: planejadores, fora do MVP. |

## Mapeamento de linhas

- O compilador gera o texto canônico do blueprint e anota em cada passo a linha em que ele começa.
- `source.text_sha256` é o hash desse texto. Quem mostra uma linha confere o hash antes.
- O gerador de texto é determinístico. Para um mesmo blueprint, produz sempre o mesmo texto e as mesmas linhas.
- A trilha guarda o texto canônico de cada revisão efetiva. A exibição de linhas na auditoria não depende de gerar o texto de novo.

## Comentários

Os comentários ficam em chaves `comment` de passos, casos de uma escolha e chaves do cabeçalho (`comments: {<chave>: "<texto>"}`). Assim sobrevivem à leitura e à gravação por programa. Comentários YAML com `#` são permitidos, mas ferramentas não os preservam.

## Ida e volta

Para todo blueprint publicado `B`:

```text
compilar(gerar_texto(B)) == B
```

A igualdade ignora só `source.compiler`. Um teste de aceitação confere isso para as quatro AOPs do MVP (MVP-A4).
