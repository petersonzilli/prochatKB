# Cola da demonstração · 20 min

Referência `47.658.148/0001-81` · Vera Cruz/RS · período de 3 dias, de 22 a 24/08/2022 · três empresas: prevenção a incêndio (43.22-3-03), transporte de carga (49.30-2-01) e entrega rápida (53.20-2-02). O roteiro completo está em [demonstracao.md](demonstracao.md).

**Antes:** `~/.aopkb` só com `segredos.yaml` · `uv run cnpjota servir --verificacao-apos 8` · Devin respondendo · espaço na tela para a janela do Chrome · nenhuma consulta ao CNPJota antes da E-0002.

| Min | Papel | Onde | Faça | Diga |
| --- | --- | --- | --- | --- |
| 0 | — | Terminal | `uv run aopkb iniciar --primeiro-usuario demo` → `entrar demo` → `usuario papeis demo` com os 4 papéis → laço de `aop publicar` → `uv run aopkb painel` | A estação é local. Cada ato fica na trilha. |
| 2 | operador | Executar | Período, v1, a referência, **ao vivo** | — |
| 3 | operador | E-0001 | Espere "aguardando": Bombeiros terminou, duas perguntas | CNAE sem rota é pergunta, não erro. Só aquela empresa espera. |
| 4 | operador | Entrega rápida → Ajustar | Linha 61: `Escreva uma frase com a rota, o CNAE e o resultado. Não cite a razão social nem nomes de pessoas.` | Vale só para esta empresa. Nada é publicado. |
| 5 | operador | Pendências | As duas: `perfil_basico` + justificativa | — |
| 6 | operador | E-0001 → Saídas | Mostre as `apresentacao` lado a lado | O ajuste está só na entrega rápida. |
| 7 | operador | Transporte → Abrir proposta | Mudança: `"49.30-2-01", "53.20-2-02" -> perfil_basico` → **P-0001** | Quem opera sugere, não muda a AOP. |
| 8 | operador | Entrega rápida → do ajuste local | Alvo `etapa` → **P-0002**. Da resposta, sem mudar → **P-0003** | — |
| 9 | operador | Propostas | Encaminhar as três | — |
| 10 | arquiteto | Propostas | Aprovar P-0001 e P-0002. Rejeitar P-0003: `Repete a P-0001.` | Aprovar não publica. Nem toda proposta vira regra. |
| 11 | arquiteto | P-0001 → Abrir nova versão | Dois CNAEs no caso do perfil básico. Linha 61 com a instrução nova + `Use só os dados recebidos.` | A P-0002 aparece no editor. |
| 13 | arquiteto | Comparar → Publicar | Marque P-0001 e P-0002 e "abrir dependentes" | Cada versão é um commit, ligado às propostas. |
| 14 | arquiteto | Rascunho da principal | Resumo: `Cite cada empresa pelo CNAE e pela rota, nunca pela razão social nem por nomes de pessoas.` → publicar | A E-0001 continua na v1. |
| 15 | operador | Executar | Mesma referência, v2, ao vivo | — |
| 15 | operador | Chrome + pendência | Verificação: clique em "Sou uma pessoa" na janela → "Concluí na janela: liberar esta" | O aplicativo nunca contorna a verificação. |
| 16 | operador | E-0002 | Conclui **sem pergunta**. Textos curtos, sem nomes | Aprendeu. |
| 17 | operador | Indicadores | Antes e depois | — |
| 18 | auditoria | Auditoria → E-0001 | Resumo, Revisões (o ajuste), Replay → passo a passo → "Até pergunta" | Daqui a um ano, refaz com o que ficou gravado, sem contatar nada. |

**Se perguntarem:** passo a passo (J-O9) · reinício com pendência, que continua lá (J-O5) · usuários (Estação) · catálogos · backup e conferência · Testar o candidato, só no modo controlado · rascunho por instruções.

**Se algo sair do roteiro:** se a verificação vier antes, resolva na janela e libere. Se uma chamada parar porque o guardrail recusou um nome de pessoa duas vezes, mostre o motivo e use "Retomar": é a proteção funcionando (V-20). Se o agente demorar, a tela se atualiza sozinha. Se a sessão expirar, entre de novo: nada se perde.
