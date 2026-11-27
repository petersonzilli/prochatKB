"""Validador legado de CNPJ (versão 1).

Converte o CNPJ informado em número inteiro e confere os dígitos verificadores
pelo cálculo numérico. Escrito antes do CNPJ alfanumérico.
"""

PESOS_1 = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
PESOS_2 = [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]


def _digito(numeros, pesos):
    resto = sum(n * p for n, p in zip(numeros, pesos)) % 11
    return 0 if resto < 2 else 11 - resto


def executar(cnpj_informado):
    limpo = cnpj_informado.replace(".", "").replace("/", "").replace("-", "").strip()
    numero = int(limpo)  # o CNPJ é tratado como número
    texto = "%014d" % numero
    if len(texto) != 14:
        return {"cnpj": None, "validacao": {"valido": False, "motivo": "CNPJ com mais de 14 dígitos"}}
    numeros = [int(c) for c in texto]
    d1 = _digito(numeros[:12], PESOS_1)
    d2 = _digito(numeros[:12] + [d1], PESOS_2)
    if [d1, d2] != numeros[12:]:
        return {"cnpj": None, "validacao": {"valido": False, "motivo": "dígitos verificadores não conferem"}}
    return {"cnpj": texto, "validacao": {"valido": True}}
