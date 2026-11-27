# Especificação · Português estruturado

O português estruturado é a forma em que o arquiteto lê e mantém uma AOP. Este documento define sua sintaxe. O módulo responsável é `language`. As verificações de significado estão em [compilador.md](compilador.md). O formato compilado está em [blueprint.md](blueprint.md).

Regras atendidas: INT-07, INT-08, INT-12, INT-13, INT-14, INT-16, INT-62.

## Princípios de desenho

1. **Uma forma única para cada coisa.** O texto tem uma forma canônica. O aplicativo sempre regrava o texto nessa forma, como um formatador de código. Isso garante a ida e volta sem perda (INT-16) e números de linha estáveis (INT-62).
2. **Poucas instruções, todas com o mesmo formato.** Uma instrução é `alvo = verbo objeto`, seguida, quando preciso, de `:` e de um bloco de opções indentado.
3. **Nomes vêm dos catálogos.** Campos, integrações, guardrails e papéis não são definidos na AOP. A AOP só os usa.
4. **Nada de português livre como instrução.** Texto livre só aparece entre aspas, em perguntas, instruções de modelo e comentários.

## Estrutura do arquivo

Um arquivo tem duas partes, nesta ordem: cabeçalho e passos. A indentação é de dois espaços. Tabulações são erro.

```text
aop: cadastro.empresas/analisar_empresa
versao: 1
nome: Analisar empresa
descricao: Decide a rota de análise de uma empresa pelo CNAE principal e devolve o resultado.
entradas: empresa, recorte
saidas: analise
saidas_condicionais: rota_escolhida, justificativa
desfechos: encaminhado_ao_manual
recursos: cnpjota, bombeiros_rs.documento, modelo, processo_manual
guardrails: sem_dados_pessoais_no_resumo
alcadas:
  escolher_rota: operador
  ajustar_apresentacao: operador
limites:
  tempo_maquina: 15min
  espera_humana: 24h
  chamadas_de_modelo: 4

passos:
  # O diretório do município não informa o CNAE. A ficha informa.
  ficha = executar cadastro.consultar_cnpj:
    com: cnpj = empresa.cnpj
    tentativas: 3
    prazo: 45s
    ao_esgotar: pausar

  # Uma regra aprendida entra como um valor a mais em um caso (INT-12).
  escolher conforme ficha.cnae_principal:
    quando "43.22-3-03":  # Instalações de sistema de prevenção contra incêndio
      rota = bombeiros
    quando "62.01-5-01", "69.20-6-01", "47.12-1-00":  # Atividades sem análise especializada
      rota = perfil_basico
    outro:
      # Um CNAE sem caso não é erro: é uma pergunta para Operações.
      solicitar a operador:
        pergunta: "Este CNAE ainda não tem rota aprovada. Qual encaminhamento seguir?"
        mostrar: empresa.razao_social, empresa.cnpj, ficha.cnae_principal, ficha.cnae_descricao
        campos: rota_escolhida, justificativa
        alcada: escolher_rota
        prazo: 24h
        ao_expirar: seguir com rota_escolhida = manual, justificativa = "Prazo de orientação vencido."

      se rota_escolhida == manual:
        # Transferência: a confirmação da entrega encerra a chamada.
        protocolo = executar manual.entregar_caso:
          com: empresa = empresa, ficha = ficha, recorte = recorte, justificativa = justificativa
          tentativas: 3
          prazo: 30s
          ao_esgotar: pausar

        encerrar como encaminhado_ao_manual

      rota = rota_escolhida

  escolher conforme rota:
    quando bombeiros:
      resultado = chamar cadastro.empresas/consultar_bombeiros.v1 com empresa = empresa, ficha = ficha
    outro:
      resultado = chamar cadastro.empresas/perfil_basico.v1 com empresa = empresa, ficha = ficha

  apresentacao = executar llm.redigir_resultado:
    com: empresa = empresa, rota = rota, resultado = resultado
    instrucao: "Escreva em até três frases o resultado da análise desta empresa. Use só os dados recebidos."
    ajustavel: ajustar_apresentacao
    tentativas: 2
    prazo: 2min
    ao_esgotar: pausar

  analise = calcular montar_analise com empresa = empresa, ficha = ficha, rota = rota, resultado = resultado, apresentacao = apresentacao
  devolver analise
```

O exemplo é o rascunho real de `seed/rascunhos/analisar_empresa.aop`. Um rascunho tem a extensão `.aop`.

## Cabeçalho

As chaves aparecem nesta ordem. As marcadas com \* são obrigatórias.

| Chave | Conteúdo |
| --- | --- |
| `aop` \* | Identificador sem versão: `dominio.subdominio/nome`. |
| `versao` \* | Número inteiro. |
| `nome` \* | Nome legível. |
| `descricao` \* | Uma frase. Usada para descoberta no catálogo de AOPs. |
| `entradas` \* | Campos lidos do chamador. Pode ser `nenhuma`. |
| `saidas` \* | Campos devolvidos em todo caminho de conclusão. |
| `saidas_condicionais` | Campos devolvidos só em alguns caminhos. |
| `desfechos` | Desfechos possíveis além de `concluido`, que é implícito. |
| `recursos` \* | Recursos usados pela AOP e pelas AOPs que ela chama. Pode ser `nenhum`. |
| `guardrails` | Guardrails que a AOP declara. |
| `alcadas` | Nome de cada alçada e os papéis que a têm. |
| `limites` \* | `tempo_maquina`, `espera_humana` e `chamadas_de_modelo`. São tetos que o compilador confere. |

Os tipos dos campos não são repetidos na AOP. Eles vêm do catálogo de campos.

## Instruções

### Ações

| Instrução | Efeito | Uso |
| --- | --- | --- |
| `campo = executar <integração>` | O da integração no catálogo | Aciona uma integração. |
| `campo = calcular <função> com <argumentos>` | Nenhum | Aciona um cálculo local registrado no catálogo. |
| `campo = <expressão>` | Nenhum | Copia ou compara valores. |

Uma integração com mais de uma saída usa `campo_a, campo_b = executar ...`.

Opções de `executar`, nesta ordem:

| Opção | Significado |
| --- | --- |
| `com` | Argumentos, na forma `parametro = expressão`. Na forma curta, pode vir na mesma linha. |
| `instrucao` | Texto entre aspas enviado ao modelo. Só em integrações de efeito `modelo`. |
| `pos_condicao` | Expressão que precisa ser verdadeira depois da ação. Obrigatória em ações de navegador. |
| `ajustavel` | Nome da alçada que permite ajuste local desta ação. |
| `tentativas` | Número máximo de tentativas. O padrão vem da integração. |
| `prazo` | Prazo de cada tentativa. O padrão vem da integração. |
| `ao_esgotar` | O que fazer sem resposta: `pausar` ou `encerrar como <desfecho>`. Uma coleta interrompida já volta marcada como parcial pela própria integração (INT-35). |

### Chamada a outra AOP

```text
campo = chamar <dominio.subdominio/nome>.v<N> com parametro = expressão, ...
```

A versão é obrigatória. Os parâmetros são as entradas da AOP chamada. Os alvos são as saídas dela.

### Interrupção

```text
solicitar a <papel>:
  pergunta: "<texto>"
  mostrar: <campo>, <campo>
  campos: <campo>, <campo>
  alcada: <nome da alçada>
  prazo: <duração>
  ao_expirar: <tratamento>
```

- `campos` são os campos de retorno. A resposta é validada contra os tipos do catálogo.
- `ao_expirar` aceita `pausar`, `encerrar como <desfecho>` ou `seguir com <campo> = <valor>`.
- A instrução grava os campos de retorno no estado da chamada.

### Controle de fluxo

```text
se <condição>:
  ...
senao se <condição>:
  ...
senao:
  ...

escolher conforme <expressão>:
  quando <valor>, <valor>:  # comentário do caso
    ...
  outro:
    ...

repetir ate <condição>, no maximo <N> vezes:
  ...

<lista> = para cada <item> em <lista de origem>, no maximo <N> itens, em paralelo ate <K>:
  ...
  coletar <campo>
```

- `escolher conforme` segue o caso que tem o valor da expressão. Um caso lista um ou mais valores: textos entre aspas, ou valores de enumeração quando a expressão é de um tipo enumerado. Um valor aparece em um caso só.
- O caso `outro` é obrigatório e é o último. Ele diz o que fazer com o que os casos ainda não cobrem, por exemplo perguntar ao operador.
- Regras de encaminhamento que crescem com o uso ficam em uma escolha. Acrescentar uma regra aprendida é acrescentar um valor a um caso, ou um caso novo (INT-12).
- `se` serve para condições lógicas. `escolher` serve para seguir um caminho por valor.
- `repetir` executa o bloco ao menos uma vez e para quando a condição for verdadeira ou no teto. Depois do bloco pode vir `ao_esgotar: <tratamento>`, no mesmo nível do `repetir`. Sem ele, o tratamento é `pausar`, e a forma canônica o omite.
- `para cada` executa o bloco uma vez por item. Cada iteração tem estado próprio: lê os campos de fora, mas não os altera. O campo de `coletar` forma a lista de saída, na ordem da lista de origem.
- `em paralelo ate <K>` é opcional. O compilador confere a independência antes de aceitar (INT-25).
- `no maximo` é obrigatório nos dois laços (INT-24). Itens além do teto não são processados e o resultado fica marcado como parcial.

### Checkpoint, devolução e encerramento

```text
checkpoint "<nome>"
devolver <campo>, <campo>
encerrar como <desfecho>
```

- `devolver` conclui a chamada com o desfecho `concluido`.
- `encerrar como` conclui a chamada com outro desfecho declarado no cabeçalho. O desfecho sobe para a chamada que chamou. Dentro de um `para cada`, encerra só aquela iteração, e a lista de saída registra o desfecho no lugar do item.

## Expressões

| Elemento | Forma |
| --- | --- |
| Campo | `empresa`, `empresa.cnae_principal` |
| Texto | `"Marau"` |
| Número, data, duração | `3`, `2024-07-03`, `30s`, `5min`, `24h` |
| Lógico | `verdadeiro`, `falso` |
| Valor de enumeração | `perfil_basico` |
| Comparação | `==`, `!=`, `<`, `<=`, `>`, `>=` |
| Lógica | `e`, `ou`, `nao` |
| Funções | `vazio(x)`, `tamanho(x)` |

Um argumento (`parametro = expressão`) e o valor de uma atribuição são sempre expressões. Em `ao_expirar: seguir com campo = valor`, o valor é um literal: texto entre aspas, número, lógico ou valor de enumeração.

Não há aritmética nas expressões. Contas ficam em `calcular`, com uma função do catálogo. Uma condição só lê campos do estado: uma decisão que dependa de modelo é primeiro calculada por uma ação e depois lida.

## Comentários

- Um comentário começa com `#`.
- Linhas de comentário logo acima de uma instrução ou de uma chave do cabeçalho pertencem a ela.
- Um comentário no fim de uma linha `quando` pertence àquele caso. É o único lugar em que um comentário fica no fim da linha.
- Um comentário que não antecede nada é erro.

Os comentários são guardados no blueprint e voltam ao texto no mesmo lugar.

## Forma canônica

O gerador de texto produz sempre:

- chaves do cabeçalho na ordem da tabela acima;
- indentação de dois espaços;
- uma linha em branco entre o cabeçalho e os passos;
- uma linha em branco antes e depois de cada instrução que ocupa mais de uma linha (`se`, `escolher`, `repetir`, `para cada`, `solicitar` e ação com bloco de opções), exceto no começo e no fim de um bloco;
- o comentário de uma instrução logo acima dela, depois da linha em branco;
- opções na ordem das tabelas deste documento;
- `com` na mesma linha quando a instrução inteira cabe em 100 colunas e não tem outras opções.

Ao compilar um rascunho, o aplicativo regrava o arquivo na forma canônica. Os números de linha citados em erros, na trilha e no replay são sempre os da forma canônica.

## Erros de sintaxe

Todo erro informa o código, a linha, o trecho e uma sugestão. Exemplo:

```text
L007 · linha 24 · instrução desconhecida "consulte"
  consulte cadastro.consultar_cnpj com cnpj = cnpj_referencia
  ^^^^^^^^
As instruções são: executar, calcular, chamar, solicitar, se, escolher, repetir,
para cada, checkpoint, devolver, encerrar. Você quis dizer "executar"?
```

| Código | Erro |
| --- | --- |
| L001 | Chave obrigatória do cabeçalho ausente. |
| L002 | Chave do cabeçalho desconhecida ou repetida. |
| L003 | Indentação inválida ou tabulação. |
| L004 | Identificador de AOP fora do formato. |
| L005 | Escolha sem o caso `outro`, com `outro` fora do fim ou com um caso mal escrito. |
| L006 | Valor repetido em uma escolha. |
| L007 | Instrução desconhecida. |
| L008 | Opção desconhecida ou repetida em uma instrução. |
| L009 | Laço sem `no maximo`. |
| L010 | `para cada` sem `coletar`, ou `coletar` fora de `para cada`. |
| L011 | Chamada sem versão. |
| L012 | Comentário que não antecede nada. |
| L013 | Expressão inválida. |
| L014 | Instrução depois de `devolver` ou `encerrar` no mesmo bloco. |
