# Especificação · CNPJota

O CNPJota é um site local de consulta de CNPJ, alimentado pela base aberta de CNPJ da Receita Federal. Ele faz, para este projeto, o papel de um site de terceiros: exige conta, pede verificação de acesso e é percorrido página a página pelo navegador da estação. O pacote é `cnpjota`, separado de `aopkb`. As decisões estão em [decisoes.md](../decisoes.md) (D-54 a D-57). O uso pelo projeto está em [integracoes.md](integracoes.md).

## Fronteira

- `cnpjota` não importa `aopkb`, e `aopkb` não importa `cnpjota`. Um teste confere (`tests/unit/cnpjota/test_isolamento.py`).
- O único vínculo é o endereço do recurso `cnpjota` no catálogo de recursos.
- O serviço tem pasta própria, `~/.cnpjota` (variável `CNPJOTA_HOME`), fora do repositório e fora da pasta da estação.
- O projeto não inicia o serviço. Quem opera o site é quem roda `cnpjota servir`. Com o site fora do ar, a ação do projeto falha como falharia com qualquer site de terceiros.

```text
~/.cnpjota/
  cnpjota.sqlite        os dados ingeridos, só de leitura para o site
  contas.sqlite         contas (senha como hash) e sessões
```

## Dados

- **Fonte:** um retrato mensal dos arquivos abertos de CNPJ da Receita Federal. Cada retrato é completo; só um é ingerido.
- **Onde ficam os arquivos:** em `data/`, na raiz do repositório, fora do Git.
- **Dados pessoais:** a base traz nomes de sócios, que são públicos e necessários ao fluxo. Eles ficam só na estação: no banco do serviço e na trilha de quem executa. E-mail e telefone não são ingeridos nem mostrados.
- **Testes:** usam um retrato fictício no mesmo leiaute, gerado por `tests/support/receita.py`.

## Ingestão

`cnpjota ingerir <pasta do retrato> [--uf UF ...]`

- Lê os zips como a Receita os publica: separador `;`, aspas, codificação Latin-1, sem cabeçalho.
- Grava só as colunas que as páginas mostram.
- Sem `--uf`, ingere o Brasil inteiro. Com `--uf`, grava só os estabelecimentos daquelas UFs e as empresas e os sócios deles.
- Grava em `cnpjota.sqlite.parcial` e troca o nome só quando tudo terminou, com os índices criados no fim. Assim o site nunca lê um banco incompleto.
- Pode ser retomada: um arquivo já concluído não é lido de novo, e um arquivo interrompido tem as suas linhas removidas antes de recomeçar. Um recorte de UF diferente do que estava em andamento é recusado.
- Uma linha fora do leiaute é ignorada e contada.

Medida de referência, em 16/11/2026, com o retrato `2026-01` do Brasil inteiro: 69,2 milhões de estabelecimentos, 66,0 milhões de empresas e 26,9 milhões de sócios, em cerca de 6 minutos, em um banco de 20 GB. As consultas das páginas respondem em milissegundos.

| Arquivos | Tabela | Colunas gravadas |
| --- | --- | --- |
| `Estabelecimentos*` | `estabelecimentos` | CNPJ, matriz ou filial, nome fantasia, situação e data, motivo, data de abertura, CNAE principal e secundários, endereço, UF, município. |
| `Empresas*` | `empresas` | CNPJ básico, razão social, natureza jurídica, qualificação do responsável, capital social, porte. |
| `Socios*` | `socios` | CNPJ básico, tipo, nome, qualificação, data de entrada. |
| `Cnaes`, `Municipios`, `Naturezas`, `Qualificacoes`, `Motivos` | tabelas de mesmo nome | Código e descrição. |

A tabela `localidades` é calculada no fim: cada município com a sua UF e o nome usado nos endereços das páginas (`marau`, `sao-paulo`).

## Site

`cnpjota servir [--porta 8790] [--verificacao-apos 60] [--itens-por-pagina 30] [--aviso <início do caminho>] [--substituir]`

O site responde em `http://cnpjota.localhost:<porta>`, só na interface local. O Chrome resolve `cnpjota.localhost` para a própria máquina.

| Página | Endereço | O que mostra |
| --- | --- | --- |
| Entrada | `/entrar` | Formulário com `E-mail`, `Senha` e o botão `Entrar`. Título: "Entre na sua conta". |
| Consulta | `/` e `/buscar?cnpj=` | Campo de CNPJ, que leva à ficha. |
| Ficha | `/<CNPJ sem pontuação>` | Registro, localização, atividades e quadro de sócios e administradores. |
| Filtros | `/lista-de-empresas?cidade=<município>-<uf>&data_abertura_inicio=&data_abertura_fim=` | A contagem de empresas ativas do recorte e o link para o diretório. |
| Diretório | `/empresas/<município>-<uf>[?abertura_ate=AAAA-MM-DD]` | As empresas ativas do município, da mais recente para a mais antiga, com razão social, CNPJ e data de abertura. |

Regras:

- **Mesmo formato de texto.** A ficha, os filtros e o diretório usam os mesmos rótulos e a mesma ordem de linhas do conjunto controlado (`CNPJ:`, `Razão Social:`, `Principal:`, `Aberta em`, `Próxima Página`). O roteiro e a leitura da ficha são os mesmos nos dois modos de dados.
- **Lista completa e paginada.** O diretório não limita o alcance. A "Próxima Página" segue por um marcador da última empresa mostrada, então não repete nem pula empresas. `abertura_ate` faz a lista começar em uma data, e o link da próxima página mantém o filtro (D-56).
- **Só empresas ativas** entram no diretório e na contagem. A ficha mostra qualquer situação.
- **Sem contatos.** Nenhuma página mostra e-mail ou telefone.
- **Visual próprio.** O site tem nome e aparência próprios. Não copia a marca de nenhum site real.

## Conta e verificação de acesso

- **Todo o site exige conta.** Uma página pedida sem sessão leva à entrada, que depois devolve a pessoa à página pedida. Só caminhos do próprio site servem de destino.
- **Contas:** `cnpjota conta criar <e-mail>` cria a conta ou troca a senha. A senha é pedida sem eco, ou vem de `CNPJOTA_SENHA`. Ela é guardada só como hash.
- **Sessão:** um identificador aleatório em um cookie do navegador, válido por 30 dias.
- **Verificação de acesso:** depois de `--verificacao-apos` páginas vistas em uma sessão, toda página responde `403` com o título "Verificação de acesso" e um botão. A verificação não se resolve sozinha: só some quando a pessoa clica no botão, e então a contagem recomeça. `0` desliga a verificação.

O projeto nunca clica nesse botão. Ele pausa e chama o operador (INT-40).

## Serviço no ar

Só um CNPJota responde em cada porta. Antes de subir outro, com outra configuração, é preciso saber o que está no ar e pará-lo (D-115).

- **`/saude`:** responde em JSON, sem conta, com `servico: "cnpjota"`, o `pid` do processo, a `porta`, a configuração com que o site subiu (`verificacao_apos`, `itens_por_pagina` e `aviso`), o `retrato` do banco e o horário de início (`desde`). Esse caminho não conta como página vista para a verificação de acesso.
- **`cnpjota no-ar [--porta 8790]`:** pergunta ao `/saude` daquela porta.
  - Com um CNPJota no ar, mostra o endereço, o PID, a configuração, o retrato e o horário de início, e sai com `0`.
  - Com a porta livre, diz que não há CNPJota no ar e sai com `1`.
  - Com a porta ocupada por outro programa, diz que a porta está ocupada por algo que não é o CNPJota e sai com `2`.
- **`cnpjota parar [--porta 8790]`:** pergunta ao `/saude`, envia o sinal de término (SIGTERM) só ao PID que o próprio CNPJota informou e espera a porta ficar livre, por até 10 segundos.
  - Com a porta livre, diz que não havia CNPJota no ar e sai com `0`.
  - Com a porta ocupada por outro programa, avisa e não para nada. Sai com `2`. Não há opção para forçar.
  - Se a porta não ficar livre no prazo, diz isso e sai com `1`.
- **`servir` confere antes de subir.**
  - Com um CNPJota já no ar na mesma porta, recusa, mostra a configuração dele e sugere `cnpjota parar` ou `--substituir`.
  - Com `--substituir`, para o que está no ar, como `cnpjota parar`, e sobe o novo.
  - Com a porta ocupada por outro programa, recusa sempre, com ou sem `--substituir`.

## Página de novidades

Com `--aviso <início do caminho>`, como `--aviso /empresas/`, as páginas daquele caminho mostram antes uma página de novidades, com status `200`. Ela não é uma verificação de acesso. Traz um link para fora do site, um botão que envia um formulário e o link "Continuar para a página", que leva à página pedida. Depois de seguir esse link, a sessão não vê mais o aviso. Desligada por padrão. Serve para exercitar, ao vivo, a camada de agente do navegador (D-75).

## Comandos

| Comando | O que faz |
| --- | --- |
| `cnpjota ingerir <pasta> [--uf UF ...]` | Monta o banco a partir de um retrato. |
| `cnpjota conta criar <e-mail>` | Cria uma conta ou troca a senha. |
| `cnpjota conta listar` | Mostra os e-mails das contas. |
| `cnpjota servir [--substituir]` | Serve o site. Recusa se já houver um CNPJota na porta, a menos que `--substituir` o pare antes. |
| `cnpjota no-ar [--porta]` | Diz se há um CNPJota no ar naquela porta e com que configuração. |
| `cnpjota parar [--porta]` | Para o CNPJota no ar naquela porta. Não para outro programa. |
| `cnpjota situacao` | Mostra o retrato ingerido e as contas. |
| `cnpjota backup --destino <pasta>` | Grava as contas e o nome do retrato ingerido num `.tar.gz` legível só pelo usuário. O banco não vai: ele é remontado com `ingerir` (D-79). |
| `cnpjota restaurar <arquivo>` | Restaura as contas numa pasta sem contas e mostra o `ingerir` que remonta o banco. |

## Testes

- Ingestão: todas as tabelas, linha fora do leiaute, recorte por UF, retomada sem duplicar, contatos fora do banco.
- Site: página de novidades no caminho escolhido, exigência de conta em toda página, senha errada, volta à página pedida, destino externo ignorado, rótulos da ficha, paginação sem repetir nem pular, filtro de data, contagem, verificação de acesso e liberação.
- Serviço no ar: `/saude` sem conta e fora da contagem; `no-ar` com o site no ar, com a porta livre e com a porta ocupada por outro programa; `parar` só do CNPJota; `servir` recusando um segundo CNPJota e substituindo com `--substituir`.
- Uso pelo projeto, com o site no ar e HTTP real: `tests/aceitacao/test_cnpjota.py`.
