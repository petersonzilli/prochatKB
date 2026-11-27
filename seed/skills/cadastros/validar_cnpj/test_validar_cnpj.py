from validar_cnpj import executar


def test_numerico_valido():
    out = executar("31.415.926/0001-71")
    assert out["validacao"]["valido"] and out["cnpj"] == "31415926000171"


def test_numerico_invalido():
    assert not executar("31.415.926/0001-72")["validacao"]["valido"]
