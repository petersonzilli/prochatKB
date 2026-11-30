"""S1A-02: every error family is reported in Portuguese with code, line, excerpt and suggestion."""

from __future__ import annotations

import re

import pytest

from aopkb.compiler.compiler import compile_text

from .helpers import DEMO_AOPS, compile_seed, load_catalog

pytestmark = pytest.mark.small

BASE = (DEMO_AOPS / "cadastros.comum.validar_cliente_pj.aop").read_text()
PIX = (DEMO_AOPS / "pagamentos.pix.enviar_pix.aop").read_text()
CAD = (DEMO_AOPS / "cadastros.pj.cadastrar_cliente_pj.aop").read_text()


def v2(text: str) -> str:
    return text.replace("versao: 1", "versao: 2", 1)


def sub(text: str, old: str, new: str) -> str:
    assert old in text, old
    return text.replace(old, new, 1)


CASES = {
    "L001": sub(BASE, "limites:\n  tempo_maquina: 3min\n  espera_humana: 0s\n  chamadas_de_modelo: 0\n", ""),
    "L002": sub(BASE, "nome: Validar cliente PJ", "nome: Validar cliente PJ\nautor: ana"),
    "L003": sub(BASE, "  devolver cliente", "\tdevolver cliente"),
    "L004": sub(BASE, "aop: cadastros.comum/validar_cliente_pj", "aop: Cadastros/ValidarCliente"),
    "L005": sub(CAD, "    outro:\n      # Uma natureza", "    quando \"0\":\n      # Uma natureza"),
    "L006": sub(CAD, 'quando "213-5":', 'quando "206-2":'),
    "L007": sub(BASE, "  devolver cliente", "  consulte receita.consultar_cnpj com cnpj = cnpj\n  devolver cliente"),
    "L008": sub(BASE, "    tentativas: 2\n    prazo: 10s", "    tentativa: 2\n    prazo: 10s"),
    "L009": sub(BASE, "  devolver cliente", "  repetir ate vazio(cnpj):\n    cliente = calcular montar_cliente_pj com cnpj = cnpj, ficha = ficha\n\n  devolver cliente"),
    "L010": sub(BASE, "  devolver cliente", "  coletar cliente\n  devolver cliente"),
    "L011": sub(CAD, "validar_cliente_pj.v1+", "validar_cliente_pj"),
    "L012": BASE + "  # comentário solto\n",
    "L013": sub(BASE, "  se nao validacao.valido:", "  se validacao.valido ==:"),
    "L014": sub(BASE, "  devolver cliente", "  devolver cliente\n  encerrar como cnpj_invalido"),
    "L015": sub(CAD, "      como: PedidosComplementares\n", ""),
    "L016": sub(BASE, "empresa_inapta (recusa)", "empresa_inapta"),
    "L017": sub((DEMO_AOPS / "pagamentos.pix.identificar_destinatario.aop").read_text(), "      campos: destinatario\n",
                "      campos: destinatario, candidatos\n"),
    "L018": sub(CAD, "  autorizar_extensao: operador + gerente", "  autorizar_extensao: operador + gerente, arquiteto"),
    "C101": sub(BASE, "  devolver cliente", "  cliente_x = cliente\n  devolver cliente"),
    "C102": sub(BASE, "executar receita.consultar_cnpj", "executar receita.consultar_cpf"),
    "C103": v2(sub(CAD, "validar_cliente_pj.v1+", "validar_cliente_pj.v7")),
    "C104": sub(BASE, "    com: cnpj = cnpj\n", "    com: cnpj = cnpj, uf = \"SP\"\n"),
    "C105": sub(BASE, "ficha = executar receita.consultar_cnpj", "ficha = buscar receita.consultar_cnpj"),
    "C106": sub((DEMO_AOPS / "transacional.capital_giro.conferir_boleta.aop").read_text(),
                "cadastros.comum/validar_cliente_pj.v1+", "cadastros.pj/cadastrar_cliente_pj.v1"),
    "C151": re.sub(r'    instrucao: "Escreva em até três frases[^\n]*\n', "", CAD),
    "C152": sub(CAD, "    pos_condicao: comprovante.cnpj == cliente.cnpj\n", ""),
    "C201": sub(BASE, "    com: cnpj = cnpj\n", "    com: cnpj = validacao\n"),
    "C202": sub(BASE, "  se nao validacao.valido:", "  se cnpj:"),
    "C203": sub(BASE, "  cliente = calcular montar_cliente_pj com cnpj = cnpj, ficha = ficha\n  devolver cliente",
                "  devolver cliente"),
    "C204": sub(BASE, "  devolver cliente", "  devolver ficha"),
    "C205": sub(BASE, "  devolver cliente", "  checkpoint \"fim\""),
    "C206": sub((DEMO_AOPS / "cadastros.pj.processar_fila_cadastro_pj.aop").read_text(),
                "    coletar resultado_cadastro", "    solicitacoes = solicitacoes\n    coletar resultado_cadastro"),
    "C207": sub(BASE, "    encerrar como empresa_inapta", "    encerrar como empresa_extinta"),
    "C208": sub(CAD, "      como: PedidosComplementares", "      como: ClientePJ"),
    "C302": sub(BASE, "  cliente = calcular", "  se nao ficha.encontrado:\n    encerrar como cnpj_invalido\n\n"
                "  se ficha.situacao != \"ATIVA\":\n    encerrar como empresa_inapta\n\n  cliente = calcular"),
    "C401": sub(BASE, "recursos: skills.cadastros, receita.cnpjota", "recursos: skills.cadastros"),
    "C402": sub(BASE, "recursos: skills.cadastros, receita.cnpjota", "recursos: skills.cadastros, receita.cnpjota, simbanco.listas"),
    "C403": sub(CAD, "      alcada: escolher_checklist\n", "      alcada: decidir_sozinho\n"),
    "C451": sub(CAD, "      como: PedidosComplementares\n", "      como: PedidosComplementares\n      com: cliente = cliente\n"),
    "C501": sub(PIX, "    prazo: 5min\n    ao_expirar: encerrar como nao_confirmado\n", ""),
    "C502": sub(BASE, "  tempo_maquina: 3min", "  tempo_maquina: 1min"),
    "C503": sub(CAD, "  investigacao: tempo_maquina 10min, chamadas_de_modelo 20, acoes 30\n", ""),
    "C602": sub((DEMO_AOPS / "cadastros.pj.processar_fila_cadastro_pj.aop").read_text(), "em paralelo ate 4", "em paralelo ate 9"),
    "C702": sub(PIX, "    pre_condicao: limite.dentro_do_limite e saldo.disponivel >= cotacao_pix.total\n", ""),
    "C802": sub(PIX, "  confirmar com solicitante:\n    mostrar: valor, destinatario.nome_exibicao, destinatario.chave_mascarada, conta_origem.apelido, cotacao_pix.tarifa, cotacao_pix.total\n"
                     "    autenticar: sim\n    prazo: 5min\n    ao_expirar: encerrar como nao_confirmado\n    ao_recusar: encerrar como cancelado\n\n", ""),
}


@pytest.fixture(scope="module")
def env(tmp_path_factory: pytest.TempPathFactory) -> tuple:
    cat = load_catalog(tmp_path_factory.mktemp("cat"))
    return cat, compile_seed(cat)


@pytest.mark.parametrize("code", sorted(CASES))
def test_error_family_reported_with_line_excerpt_and_suggestion(code: str, env: tuple, monkeypatch: pytest.MonkeyPatch) -> None:
    cat, src = env
    if code == "C451":   # the seed model resource accepts every class; this one accepts only public and internal data
        monkeypatch.setattr(cat.models["modelo"], "classes", ["publico", "interno"])
    text = CASES[code]
    if code.startswith("C") and code not in ("C103", "C106"):
        text = v2(text)
    res = compile_text(text, cat, src, published=list(src.bps.values()))
    problems = res.errors + res.findings
    found = [p for p in problems if p.code == code]
    assert found, f"{code} não reportado; veio: {[p.render() for p in problems][:4]}"
    p = found[0]
    if code not in ("L001",):
        assert p.line > 0 and p.excerpt, p.render()
    assert p.hints and p.message, p.render()
    rendered = p.render()
    assert rendered.startswith(f"{code} · ")


def test_unknown_instruction_suggests_closest_verb() -> None:
    from aopkb.language.errors import AopSyntaxError
    from aopkb.language.parser import read

    with pytest.raises(AopSyntaxError) as exc:
        read(CASES["L007"])
    p = exc.value.problems[0]
    assert p.code == "L007" and 'Você quis dizer "executar"?' in p.render() and "^^^^^^^^" in p.render()


def test_cycle_is_rejected(env: tuple) -> None:
    cat, src = env
    caller = """aop: cadastros.pj/ciclo_x
versao: 1
nome: Ciclo X
descricao: Chama o validador.
entradas: cnpj_informado
saidas: cliente
desfechos: cnpj_invalido (recusa), empresa_inapta (recusa)
recursos: skills.cadastros, receita.cnpjota
limites:
  tempo_maquina: 30min
  espera_humana: 0s
  chamadas_de_modelo: 0

passos:
  cliente = chamar cadastros.comum/validar_cliente_pj.v1+ com cnpj_informado = cnpj_informado
  devolver cliente
"""
    res = compile_text(caller, cat, src, published=list(src.bps.values()))
    assert res.blueprint is not None, res.render()
    src.add(res.blueprint)
    body = BASE[BASE.index("passos:"):]
    text = v2(BASE.replace(body, "passos:\n  cliente = chamar cadastros.pj/ciclo_x.v1 com cnpj_informado = cnpj_informado\n"
                                 "  devolver cliente\n"))
    res = compile_text(text, cat, src, published=list(src.bps.values()))
    cyc = [p for p in res.errors if p.code == "C301"]
    assert cyc and cyc[0].line > 0 and cyc[0].hints
