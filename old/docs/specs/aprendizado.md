# Especificação · Aprendizado, autoria e publicação

Este documento define como uma intervenção vira proposta, como o arquiteto escreve e publica uma versão e como um ajuste local é validado. Os módulos são `learning`, `studio` e `registry`. A trilha está em [trilha.md](trilha.md). Os comandos estão em [cli.md](cli.md).

Regras atendidas: INT-11 a INT-18, INT-48 a INT-56.

## O ciclo

```text
 execução ──▶ intervenção ──▶ proposta ──▶ curadoria ──▶ decisão do arquiteto
                                                              │
                 ┌────────────────────────────────────────────┤
                 ▼                                            ▼
        regra reutilizável                          caso segue individual
                 │                                  (a AOP continua perguntando)
                 ▼
   rascunho ──▶ compilação ──▶ teste ──▶ publicação (commit) ──▶ nova execução
```

Três garantias atravessam o ciclo:

- `learning` só escreve propostas. Não altera AOP, catálogo, roteiro nem registro (INT-50).
- Só `studio`, com papel de arquiteto, publica (INT-17).
- Nada é publicado sem um ato explícito do arquiteto (INT-56).

## Proposta de revisão

### Conteúdo

| Campo | Conteúdo |
| --- | --- |
| `proposta_id` | Identificador. |
| `alvo` | O que se propõe mudar: `escolha`, `etapa`, `contrato_de_integracao`, `roteiro`, `vocabulario` ou `guardrail` (INT-52). |
| `aop`, `versao`, `passo`, `linha` | Onde a situação ocorreu. |
| `ocorrido` | O que aconteceu, em texto. |
| `solucao` | O que o operador fez. |
| `aplica_se_a` | A que casos a solução se aplica. Exemplo: "empresas com CNAE principal 47.44-0-99". |
| `mudanca_sugerida` | A mudança, em forma estruturada quando possível. Exemplo: o valor `"47.44-0-99"` no caso que leva a `perfil_basico`. |
| `origens` | Execuções, chamadas, intervenções e evidências que motivaram (INT-51). |
| `autor`, `criada_em` | Quem propôs e quando. |
| `estado` | Ver abaixo. |
| `decisao` | Decisão do arquiteto, com justificativa. |
| `publicacoes` | As versões e os commits que atenderam a proposta (INT-55). Uma proposta pode ser atendida por mais de uma versão: a da AOP mudada e as das que a chamam. |

### Como nasce

- **De uma intervenção.** O operador abre a proposta a partir de uma decisão do caso, de uma assistência na janela, de uma retomada ou de um ajuste local. O aplicativo parte da última intervenção da chamada, ou da última no passo escolhido, e preenche `aop`, `versao`, `passo`, `linha`, `origens`, uma `mudanca_sugerida` inicial e um texto inicial para `ocorrido`, `solucao` e `aplica_se_a`. De um ajuste local, a `mudanca_sugerida` inicial é a instrução nova, com a linha. O operador troca qualquer um desses textos ao abrir. Quando a mudança pedida não é a inicial, como uma rota que ainda não existe, ele escreve a `mudanca_sugerida` em texto.
- **De um roteiro superado.** Quando o agente ou o operador resolve uma ação de navegador que o roteiro não resolveu, o registro vira uma proposta com alvo `roteiro` (INT-53). A recuperação pelo agente serve de origem mesmo sem ato de pessoa: `proposta abrir` parte dela quando é o registro mais recente da chamada. Ela não conta como intervenção nos indicadores.
- **De um caso concluído manualmente.** O operador informa a execução e descreve o desfecho. `ocorrido`, `solucao` e `aplica_se_a` são obrigatórios e não têm texto inicial.

Quando a pergunta veio de uma escolha que caiu em `outro`, a `mudanca_sugerida` inicial é levar o valor que ficou sem caso ao caso que dá o que o operador decidiu. No MVP: o CNAE e a rota escolhida. O que o operador decidiu é o valor do primeiro campo da pergunta, na ordem declarada na AOP.

O que um caso dá é o valor que ele atribui no primeiro passo, como `rota = perfil_basico`. É com esse valor que o resumo de `aop comparar` descreve um caso e que o indicador de correções compara a decisão de um caso com a regra publicada.

### Estados

| Estado | Significado | Quem muda |
| --- | --- | --- |
| `aberta` | Registrada. | Operador |
| `em_curadoria` | Operações revisou, juntou casos semelhantes e a encaminhou. | Operador |
| `agrupada` | Foi juntada a outra proposta na curadoria. Segue o destino do grupo. | Operador |
| `aprovada` | O arquiteto decidiu que vira regra. | Arquiteto |
| `mantida_individual` | O arquiteto decidiu que o caso continua sendo avaliado um a um. | Arquiteto |
| `rejeitada` | O arquiteto recusou, com justificativa. | Arquiteto |
| `publicada` | Uma versão de AOP, ou um commit de catálogo, que atende a proposta foi publicado. | `studio`, ao publicar uma AOP; `catalogo publicar --proposta`, para um roteiro ou outro catálogo |

Propostas com o mesmo `alvo` e a mesma `mudanca_sugerida` podem ser agrupadas na curadoria. O grupo mantém todas as origens (D-58).

O arquiteto só decide uma proposta `em_curadoria`, com justificativa. Aprovar não publica. Só uma proposta `aprovada` ou já `publicada` pode ser citada em uma publicação: a conferência é feita antes do commit.

### Armazenamento

As propostas ficam em tabelas próprias de `trilha.sqlite`: `propostas`, `proposta_origens` e `proposta_eventos`. As três são só de acréscimo, com gatilhos que recusam alteração e remoção. O estado de uma proposta é o do último registro do histórico dela.

## Autoria

### Rascunho

Um rascunho é um arquivo em português estruturado, com a extensão `.aop`, em `~/.aopkb/rascunhos/`. Ele nasce de três formas (INT-13):

| Forma | Como |
| --- | --- |
| **Instruções em linguagem natural** | O `studio` aciona a integração `llm.rascunhar_aop`. A resposta é um rascunho em português estruturado, ou perguntas. Os detalhes estão abaixo. |
| **Abrir uma AOP publicada** | O `studio` gera o texto canônico a partir do blueprint. |
| **Edição direta** | O arquiteto edita o arquivo em qualquer editor. |

O rascunho gerado por modelo passa pelo mesmo compilador que qualquer outro. O modelo não tem autoridade sobre o resultado.

### Rascunho por instruções

Só o arquiteto cria um rascunho por instruções. O `studio` recusa o nome de uma AOP já publicada: uma nova versão nasce de `aop abrir`.

- **O que o modelo recebe:** as instruções, o identificador da AOP, um resumo da gramática, os tipos, campos, integrações, recursos e guardrails do catálogo, e o texto das AOPs publicadas do domínio, como exemplos. Nada além disso (D-65).
- **Perguntas:** se as instruções não dizem uma condição, um dado ou um caminho de exceção, o modelo devolve perguntas e nenhum rascunho. O `studio` grava as perguntas em `rascunhos/<nome>.perguntas.yaml`. O arquiteto responde cada uma, na ordem, na chamada seguinte. O arquivo some quando o rascunho é gravado (D-66).
- **Correção:** o `studio` compila o rascunho recebido. Se há erro, ele devolve o rascunho e os erros ao modelo, uma única vez. Se o segundo rascunho ainda não compila, ele é gravado assim, com os erros, para o arquiteto corrigir (D-67).
- **Registro:** fora de uma execução, a chamada de modelo não vai para a trilha. O rascunho é um arquivo de trabalho, e a publicação é o ato registrado.

### Compilar

1. `language` lê o rascunho. Erros de sintaxe param aqui.
2. `compiler` roda as etapas de [compilador.md](compilador.md).
3. Se a sintaxe está correta, o `studio` regrava o rascunho na forma canônica, mesmo quando a compilação falha. Assim as linhas dos erros são as do arquivo.
4. Com sucesso, o `studio` guarda o blueprint candidato ao lado do rascunho, em `<nome>.candidato.blueprint.yaml`.
5. O `studio` mostra a assinatura e os limites calculados.

### Comparar

O `studio` mostra a diferença entre o rascunho e a versão publicada de origem em duas formas: diferença de texto em português estruturado e resumo estrutural (passos acrescentados, removidos e alterados, mudanças de contrato, de escopo e de limites).

### Testar

Antes de publicar, o arquiteto roda o candidato no modo controlado (`aop testar`). A execução de teste fica na trilha, marcada como teste, e usa o blueprint candidato como revisão, com a origem `candidata`. As AOPs que o candidato chama vêm do registro. Nada é publicado, e a execução de teste não entra nos indicadores.

## Publicação

### Regras

- Só o papel de arquiteto publica (INT-17).
- Só um blueprint candidato com `fnf: 4` é publicado.
- A versão nova é a maior versão publicada da AOP mais um. O rascunho declara a versão, e uma versão fora da sequência é recusada.
- As AOPs de exemplo não são publicadas pelo comando `iniciar`. Elas chegam como rascunhos, e o arquiteto as publica, na ordem das dependências (D-50).
- Uma versão publicada nunca é regravada (INT-11).

### Passos

1. O `studio` confere o papel e recompila o rascunho.
2. O `registry` grava `<nome>.v<N>.blueprint.yaml` em `base/aops/...`.
3. O `registry` faz o commit. A mensagem traz a AOP, a versão, o resumo da mudança e as propostas atendidas.
4. O `registry` atualiza o índice: versão, commit, dependências e hash do blueprint.
5. O `studio` informa a `learning`, que passa as propostas atendidas a `publicada` com a versão e o commit.

### Dependentes

Publicar a `v2` de uma AOP não muda quem chama a `v1`. Para que uma AOP chamadora use a `v2`, ela própria ganha nova versão.

- O `registry` responde quais AOPs chamam uma versão, direta e indiretamente (INT-18).
- Ao publicar, o `studio` lista os dependentes da versão anterior. Com `--abrir-dependentes`, abre um rascunho de cada AOP que chama diretamente a versão anterior, na versão mais recente dela, com a chamada já atualizada. Os rascunhos não são publicados: o arquiteto revisa e publica cada um.
- No MVP: publicar `analisar_empresa.v2` leva a publicar `empresas_abertas_no_periodo.v2`, que passa a chamar a `v2`.

### Registro

- O Git é a fonte da verdade. O índice em `trilha.sqlite` (`registro`) é reconstruível a partir do repositório.
- O índice guarda, por versão: identificador, versão, caminho, commit, hash, dependências diretas, assinatura, data e o texto canônico em português estruturado. É dele que o executor tira o texto que grava em cada revisão efetiva.
- A publicação fica em `registry.publication`, que só o `studio` importa. O resto do `registry` só lê.
- Também guarda os pares de trechos que o arquiteto declarou distintos na FNF-3, com a justificativa.

### Catálogos e roteiros

Mudanças em catálogos e em roteiros também são commits no repositório `base/`, feitos por `aopkb catalogo publicar`, com o usuário e o papel na mensagem (INT-06). O arquiteto publica campos, guardrails e domínios. Engenharia publica integrações, recursos, agentes e roteiros. Catálogos inconsistentes não são publicados. Uma execução guarda na trilha o retrato dos contratos que usou (D-62).

## Ajuste local

Um ajuste local muda um passo pendente de uma chamada em andamento, só para aquela chamada (INT-48, INT-49).

### O que pode ser ajustado

- Só passos com `ajustavel` no português estruturado.
- Só por quem tem a alçada indicada.
- No MVP, só o texto de `instrucao` de uma ação de modelo. Contrato, fluxo, escopo e limites não mudam.

### Validação, feita pelo `studio`

1. A execução e a chamada estão em andamento, e o passo ainda não começou naquela chamada. O passo é indicado pela linha em que começa, na revisão em vigor na chamada.
2. O papel tem a alçada do passo.
3. A justificativa foi informada.
4. A instrução nova é um texto de uma linha, diferente da atual. O `studio` gera o texto da revisão em vigor com a mudança e o compila.
5. O blueprint resultante difere do anterior só no passo ajustado e só nas chaves permitidas.

### Registro

Com a validação aprovada, o `studio` grava na trilha:

- a nova revisão, com texto e blueprint, ligada à versão publicada e ao commit de origem;
- o evento `local_adjustment`, com a revisão anterior, a nova, o passo a partir do qual vale, o usuário, o papel, a alçada, o horário, a justificativa e as duas instruções.

Um ajuste recusado não grava nada. O comando `ajustar` só registra: a execução segue no próximo ato do operador, ou pelo comando que já a conduz.

O executor passa a usar a nova revisão naquela chamada, a partir daquele passo. O registro permanece mesmo que o arquiteto nunca publique a mudança. Um ajuste local pode originar uma proposta, como qualquer intervenção.

## Indicadores do piloto

`learning` calcula, a partir da trilha, sem as execuções de teste:

| Indicador | Cálculo |
| --- | --- |
| Onde há intervenção | Contagem de intervenções por AOP, versão, passo e linha. |
| Trabalho manual por caso | Tempo entre a abertura de cada interrupção e a resposta aceita, somado por execução. |
| Perguntas repetidas | Interrupções abertas para um valor de decisão que já teve resposta em execução anterior. O valor é o que caiu em `outro` na escolha. No MVP, o CNAE. |
| Correções de encaminhamento | Propostas rejeitadas, e decisões de caso que contrariam a regra da versão publicada mais recente da AOP. |

`learning` não lê o registro. Quem monta o cálculo entrega a versão publicada mais recente de cada AOP.

`aopkb indicadores --relatorio <arquivo>` grava o relatório do piloto em Markdown: o resumo, as quatro tabelas acima e a situação das propostas.

## Testes

- MVP-A1 em `tests/aceitacao/test_mvp_a_autoria.py`: pergunta, resposta, rodada de correção e recusa por papel.
- MVP-F1 a F3 em `tests/aceitacao/test_mvp_f_aprendizado.py`, pela interface dos módulos e pela linha de comando, com o relatório de indicadores. MVP-F4 a F6 em `tests/aceitacao/test_mvp_f_auditoria.py`.
- O cenário MVP-F completo: pausa por CNAE sem rota, decisão, proposta, aprovação, `v2` das duas AOPs, nova execução sem pergunta, replay da primeira na `v1`.
- Tentativa de publicar com papel de operador é recusada.
- Tentativa de ajuste local em passo concluído, sem alçada ou fora das chaves permitidas é recusada.
- O índice do registro é reconstruído a partir do Git e confere com o original.
