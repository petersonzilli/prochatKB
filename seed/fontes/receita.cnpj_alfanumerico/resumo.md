---
fonte: receita.cnpj_alfanumerico
origem: https://www.gov.br/receitafederal/pt-br/acesso-a-informacao/acoes-e-programas/programas-e-atividades/cnpj-alfanumerico
recuperado_em: 2026-11-20
autoridade: oficial
---

# CNPJ alfanumérico (resumo da documentação oficial, redigido para a demonstração)

- A partir de julho de 2026 a Receita Federal passa a atribuir CNPJs alfanuméricos a novas inscrições.
- O CNPJ continua com 14 posições. As 12 primeiras (raiz de 8 posições e ordem do estabelecimento de 4)
  aceitam letras maiúsculas de A a Z e dígitos; as 2 últimas, os dígitos verificadores, continuam numéricas.
- Os CNPJs numéricos já existentes continuam válidos e não mudam.
- Cálculo dos dígitos verificadores: cada caractere vale o seu código ASCII menos 48
  (dígitos valem 0 a 9; A vale 17, B vale 18, ..., Z vale 42).
  - Primeiro dígito: pesos 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2 sobre as 12 primeiras posições;
    soma dos produtos; resto da divisão por 11; se o resto for menor que 2, o dígito é 0; senão, 11 menos o resto.
  - Segundo dígito: pesos 6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2 sobre as 12 posições mais o primeiro dígito; mesma regra.
- Exemplo da documentação: 12.ABC.345/01DE-35.
- Sistemas que tratam o CNPJ como número precisam ser adaptados para tratá-lo como texto.
