# Primeiro MVP · Empresas abertas no período de uma referência

**Situação:** é o registro do primeiro recorte entregue: uma estação local, com um departamento só, o Cadastro. Os 25 cenários estão comprovados. O produto seguiu para a plataforma de vários departamentos descrita em [vision.md](vision.md) e [plataforma.md](plataforma.md) (D-114), e os cenários daqui continuam sendo a régua do que já funciona.

Este documento define o recorte do primeiro MVP e os cenários que a demonstração precisa comprovar. Cada cenário tem um identificador (`MVP-X`) e cada verificação tem um número (`MVP-X1`). As regras do produto estão em [intent.md](intent.md). Os termos estão em [glossario.md](glossario.md).

## Objetivo

Fechar o ciclo de execução e aprendizado em uma única estação: escrever uma AOP, publicá-la, executá-la com integrações reais, receber uma intervenção, transformar a intervenção em proposta, publicar a `v2` e auditar as duas execuções.

## O procedimento

A AOP recebe um CNPJ de referência. O primeiro foi o `55.777.230/0001-53`, da Alpe - Seg Engenharia e Seguranca LTDA (ALPE SEG); a referência da demonstração está em [demonstracao.md](demonstracao.md). Ela consulta a ficha da empresa, busca outras empresas abertas no mesmo município num período que começa na data de abertura dela, analisa cada uma conforme o CNAE principal e produz um resumo rastreável.

1. **Consultar a empresa de referência.** A AOP chama a integração de consulta de CNPJ pelo gateway. Confirma o CNPJ completo e registra razão social, município, UF, data de abertura, CNAE principal, descrição da atividade e quadro societário quando disponíveis, com a origem e o horário da consulta. Salva a evidência em um checkpoint. Se o cadastro não for encontrado ou a consulta for inconclusiva, segue o tratamento declarado na AOP.
2. **Calcular o período de abertura.** O executor calcula o período a partir da data de abertura. Ele começa nesse dia, dura o número de dias fixado no texto da AOP e inclui as duas datas-limite (D-95).
3. **Buscar as demais empresas.** O CUA aplica os filtros de município, UF e intervalo de abertura e percorre as páginas disponíveis dentro dos limites da AOP. O executor remove duplicatas pelo CNPJ completo e exclui a empresa de referência. Captura o CNAE principal e sua descrição quando a fonte os disponibiliza. Se a coleta for interrompida, registra o ponto de retomada e marca o resultado como parcial.
4. **Fechar a lista.** A AOP principal fecha a lista antes das análises. Registra em um checkpoint o recorte, os filtros, as páginas consultadas e a lista deduplicada.
5. **Analisar cada empresa em uma chamada independente.** A AOP principal chama a AOP de análise para cada empresa, com os dados já coletados, o recorte comum e as referências às evidências. A AOP chamada reaproveita as entradas que atendem ao seu contrato, consulta a tabela de decisão do CNAE principal, executa o perfil básico ou chama uma AOP especializada e devolve a rota, o resultado e as evidências.
6. **Consultar os Bombeiros quando a rota exigir.** Para sistemas de prevenção contra incêndio, a AOP especializada busca o nome do sócio-administrador no quadro societário. Usa os campos estruturados quando disponíveis. Quando a informação está em texto livre, um nó de LLM extrai o nome e a função, com o trecho que sustenta a extração. A AOP busca esse nome no documento dos Bombeiros do RS e registra o valor de **Situação**, a página e a linha encontradas. O campo **Validade** fica fora da decisão. A ausência de correspondência é registrada como tal. Mais de um sócio-administrador ou mais de uma linha compatível exige conferência.
7. **Pedir orientação para um CNAE sem rota.** A AOP de análise pausa a chamada daquela empresa e mostra o código, a descrição, a empresa e as evidências. O operador escolhe uma análise autorizada, segue com o perfil básico ou encaminha o caso para análise manual. Depois do retorno, o executor retoma a chamada no ponto salvo. As outras empresas continuam em análise. A decisão e a justificativa ficam ligadas à chamada.
8. **Consolidar e resumir.** O executor calcula os totais e reúne a lista com razão social, CNPJ, data de abertura, CNAE principal, rota e resultado por empresa. Um nó de LLM produz o resumo consolidado a partir dos dados e das análises registrados. A saída indica coleta parcial, quando aplicável, e as pendências que afetam a leitura do resultado.

O fluxo exercita as sete construções: ação, sequência, condição, laço, interrupção, checkpoint e chamada.

### AOPs do MVP

| Identificador | Papel |
| --- | --- |
| `cadastro.empresas/empresas_abertas_no_periodo.v1` | AOP principal. Passos 1 a 4 e 8, e o laço do passo 5. |
| `cadastro.empresas/analisar_empresa.v1` | Análise por empresa. Escolha por CNAE e interrupção para CNAE sem rota. |
| `cadastro.empresas/perfil_basico.v1` | Perfil básico de uma empresa, sem consulta adicional. |
| `cadastro.empresas/consultar_bombeiros.v1` | Análise especializada para prevenção contra incêndio. |

### Integrações do MVP

| Integração | Via | Efeito | O que faz |
| --- | --- | --- | --- |
| `cadastro.consultar_cnpj` | Gateway | API | Recebe um CNPJ e devolve a ficha tipada. Por trás, lê `https://cnpj.biz/<cnpj>`. |
| `cadastro.listar_empresas` | CUA | Navegador | Lê a contagem do recorte em `https://cnpj.biz/lista-de-empresas` e percorre o diretório do município, com roteiro de navegação no catálogo. |
| `bombeiros_rs.buscar_nome` | Gateway | Arquivo | Busca um nome no documento `https://www.bombeiros.rs.gov.br/upload/arquivos/202001/13140711-sem-titulo-1.pdf` e devolve Situação, página e linha. |
| `manual.entregar_caso` | Gateway | API | Entrega o caso e as evidências ao processo manual e devolve um protocolo. No MVP, simula o sistema legado. |
| `llm.extrair_socio` | Agente | Modelo | Extrai nome e função de texto livre, com o trecho de apoio. |
| `llm.redigir_resultado` | Agente | Modelo | Redige a apresentação do resultado de uma empresa. É o passo usado na demonstração de ajuste local. |
| `llm.resumir` | Agente | Modelo | Produz o resumo consolidado. |
| `llm.rascunhar_aop` | Agente | Modelo | Gera um rascunho de AOP a partir de instruções. Usada só na autoria. |

O cálculo do período, a deduplicação, a contagem e a consolidação são cálculos locais, sem efeito externo.

## Otimização do laço com +O

A lista e o recorte ficam prontos antes das chamadas por empresa. Como a análise de uma empresa não altera os dados nem a decisão de outra, o laço executa as chamadas em paralelo. O executor limita a concorrência conforme a capacidade da estação e das integrações. Se uma empresa exigir intervenção, só a chamada daquele item aguarda. A consolidação espera que cada item tenha um desfecho previsto pela AOP e apresenta os resultados na ordem da lista preparada.

## Aprendizado

A demonstração usa um **conjunto controlado**: páginas gravadas com um CNAE já encaminhado à análise dos Bombeiros e outro sem rota aprovada. O conjunto controlado torna o teste reproduzível. No modo ao vivo, um código sem rota que apareça na busca real também pode ser usado.

1. Na primeira execução, a `v1` chega ao caso `outro` da escolha por CNAE e pede orientação. O operador examina a descrição da atividade e as evidências, escolhe um dos encaminhamentos previstos ou marca o caso como inconclusivo, e registra a justificativa.
2. Operações registra uma proposta ligada ao código, à execução, à evidência e à decisão. O arquiteto decide se a regra vale para futuras empresas com o mesmo código ou se o caso continua sendo avaliado individualmente.
3. Se o arquiteto aprovar uma regra reutilizável, acrescenta o CNAE ao caso da rota, na escolha da AOP de análise, atualiza a chamada na AOP principal para a nova versão, compila e publica a `v2` em um novo commit. Uma segunda execução com o mesmo código segue a regra publicada sem repetir a pergunta.

A auditoria mostra a intervenção que motivou a proposta, a decisão do arquiteto, os commits da `v1` e da `v2` e o comportamento de cada execução. O replay da primeira execução continua associado à `v1` e à resposta humana registrada.

## Ajuste local

Em um cenário controlado, um operador autorizado ajusta, com justificativa, a instrução de um passo pendente de apresentação do resultado de uma empresa. As regras de classificação, o resultado da consulta e os dados de origem ficam preservados. A revisão vale para aquela chamada. A auditoria abre as duas revisões e verifica no replay quais passos usaram cada uma.

## Cenários de aceitação

### MVP-A · Autoria e publicação

- **MVP-A1.** Uma AOP nasce de instruções em linguagem natural e vira um rascunho em português estruturado.
- **MVP-A2.** O arquiteto edita o rascunho e compila. Um erro de compilação aponta a linha e o motivo, em português.
- **MVP-A3.** A publicação grava o blueprint comentado em um commit no Git. O blueprint é o único artefato da AOP no repositório.
- **MVP-A4.** Gerar o português estruturado a partir do blueprint publicado e recompilá-lo sem mudanças produz um blueprint com os mesmos contratos, chamadas, escopos e comportamento.

### MVP-B · Busca e sumarização

- **MVP-B1.** A consulta inclui as duas datas-limite do período.
- **MVP-B2.** A busca percorre as páginas disponíveis, deduplica por CNPJ completo e exclui o CNPJ de referência.
- **MVP-B3.** A execução produz a lista de empresas e o resumo consolidado.
- **MVP-B4.** A trilha mostra os dados enviados a cada nó de LLM e o resultado recebido.
- **MVP-B5.** Uma coleta interrompida aparece como parcial na lista e no resumo, com ponto de retomada.
- **MVP-B6.** Cada ação de CUA tem endereço, horário, captura de tela e conteúdo da página na trilha.

### MVP-C · Análise por empresa e +O

- **MVP-C1.** O checkpoint da lista precede as chamadas por empresa.
- **MVP-C2.** As chamadas independentes avançam enquanto uma empresa aguarda orientação.
- **MVP-C3.** A retomada preserva os resultados já concluídos.
- **MVP-C4.** A consolidação mantém a ordem da lista preparada.

### MVP-D · Retomada após falha

- **MVP-D1.** Três tentativas sem resposta, cada uma com prazo, levam a uma pausa e a um aviso ao operador.
- **MVP-D2.** Depois do reinício do aplicativo e do restabelecimento do acesso, o operador tenta de novo o passo pendente na mesma execução.
- **MVP-D3.** Os passos concluídos e o histórico de tentativas continuam disponíveis.

### MVP-E · Encaminhamento manual

- **MVP-E1.** Uma execução recebe um retorno tipado do processo manual e prossegue.
- **MVP-E2.** Outra execução termina com o estado `encaminhado_ao_manual` depois da confirmação da entrega do caso.

### MVP-F · Curadoria e replay

- **MVP-F1.** Um CNAE sem rota pausa só a chamada da empresa correspondente.
- **MVP-F2.** A decisão humana fica registrada e ligada a uma proposta.
- **MVP-F3.** A proposta fica ligada à publicação da `v2`, e a `v2` aplica a rota aprovada em nova execução, sem perguntar.
- **MVP-F4.** O replay da primeira execução usa a `v1` e a resposta humana registrada, sem contatar sistemas.
- **MVP-F5.** O auditor vê o texto, o blueprint e o autor de um ajuste local e verifica em quais passos cada revisão foi aplicada.
- **MVP-F6.** Durante a execução e no replay, cada passo mostra a linha da AOP em português estruturado que o originou.

## Como o MVP será operado

- **Interface.** Linha de comando. O papel (operador ou especialista, arquiteto, engenharia, auditoria) é um parâmetro, e a alçada declarada na AOP é conferida a cada ato.
- **Gatilho.** Comando do operador.
- **Aviso ao operador.** Mensagem no terminal e registro na trilha.
- **Falha simulada.** Um interruptor de teste faz a integração ficar sem resposta. É a forma de comprovar MVP-D de modo reproduzível.
- **Dois modos de dados.** Ao vivo, contra os sites reais. Controlado, contra páginas gravadas servidas na própria estação, com os mesmos roteiros e contratos.

## Fora do escopo

- Importação de SOP em Word.
- Agentes virtuais e RAG.
- Alertas temporários.
- Busca de cópias aproximadas por similaridade (FNF-3 fica restrita a cópias exatas).
- Extensão de alcançabilidade (+R) e atomicidade transacional.
- Lotes concorrentes e distribuição entre estações.

O painel web local e os usuários autenticados ficaram fora do MVP e entraram depois dele fechado (D-85).

## Premissas e riscos

Os fatos abaixo foram verificados em 15/11/2026. O registro completo está em [decisoes.md](decisoes.md).

| Premissa | Situação |
| --- | --- |
| O cnpj.biz responde a um Chrome com janela. | Verificado. HTTP simples e Chrome sem interface são recusados. |
| A ficha de referência traz data de abertura, município, CNAE principal e quadro societário em campos estruturados. | Verificado. Abertura em 03/07/2024, em Marau/RS, o que dá a semana de 01/07/2024 a 07/07/2024. |
| A listagem tem filtros de localidade e de intervalo de data de abertura. | Verificado, com uma limitação. Os filtros funcionam e informam a contagem (11 empresas no recorte da ALPE SEG), mas a lista em si é paga. |
| O site permite percorrer as empresas de um município por data de abertura. | Parcial. O diretório público só alcança as cerca de 30 empresas mais recentes. Não chega a julho de 2024. |
| O site aceita consultas repetidas de um navegador automatizado. | Não. Depois de algumas dezenas de visitas em um dia, o site passou a pedir verificação de acesso. O aplicativo pausa e chama o operador. |
| O Devin CLI devolve saída estruturada em modo não interativo. | Verificado. |
| O Devin CLI consegue dirigir o navegador aberto pelo executor. | Não foi preciso. O adaptador dirige o navegador, e o modelo só propõe a próxima ação (D-69, V-10). |
| O documento dos Bombeiros tem texto extraível. | Verificado. São 29 páginas, com as colunas de nome e de situação legíveis por programa. |

Riscos que o MVP aceita:

1. **Os sites podem mudar ou bloquear a automação.** O modo controlado garante a demonstração. O CUA em camadas e a pausa para o operador tratam o modo ao vivo.
2. **A listagem limita os resultados sem cadastro.** Confirmado no cnpj.biz: a fonte informa 11 empresas no recorte da ALPE SEG, e o diretório público não alcança a semana. Por isso a fonte ao vivo passou a ser o CNPJota (D-54), que alcança a semana de 2024.
3. **A recuperação por agente dependia de um ponto em aberto do Devin CLI.** Resolvido de outro modo: a camada de agente não usa as ferramentas do Devin (D-69).

## Avaliação do piloto

Para avaliar o piloto, mediremos:

- onde ainda há necessidade de intervenção;
- o tempo de trabalho manual por caso;
- a recorrência de perguntas sobre códigos já avaliados;
- as correções feitas nos encaminhamentos propostos.

Esses indicadores mostram se as mudanças aprovadas reduzem dúvidas repetidas sem classificar incorretamente as empresas.
