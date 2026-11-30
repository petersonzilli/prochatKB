"""The two bank implementations run the same examples against separate state."""

from __future__ import annotations

import shutil
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from aopkb.gateway.controlado import Controlado
from simbanco.banco import Banco

SEED = Path(__file__).resolve().parents[1] / "seed"
NOW = datetime.fromisoformat("2026-11-01T20:00:00-03:00")


@pytest.fixture
def banks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Banco, Controlado]:
    bank = Banco(tmp_path / "bank", SEED / "simbanco" / "dados.yaml")
    folder = tmp_path / "controlled"
    folder.mkdir()
    shutil.copyfile(SEED / "controlado" / "dados.yaml", folder / "dados.yaml")
    controlled = Controlado(folder, tmp_path / "manual")
    controlled.set_clock(NOW.isoformat())
    monkeypatch.setattr(bank, "now", lambda: NOW)
    return bank, controlled


def test_pix_debit_and_retry_after_a_lost_response(banks: tuple[Banco, Controlado]) -> None:
    bank, controlled = banks
    account = "CD-8765"
    inputs = {"conta": {"id": account}, "chave": "destino@exemplo.com", "valor": 100}
    quote = bank.quote(inputs)
    assert quote == controlled.quote(inputs)
    assert (quote["tarifa"], quote["total"], quote["valida_ate"]) == (10, 110, (NOW + timedelta(minutes=2)).isoformat())
    assert bank.saldo(account) == controlled.saldo(account) == 310
    key = "primeira-transferencia"
    order = dict(inputs, cotacao=quote, chave_idempotencia=key)
    bank.set_failure("pix", True)
    controlled.set_switch("resposta:pix.efetivar", True)
    receipt, dropped = bank.transferir(order)
    assert dropped and "comprovante_pix" in receipt
    assert controlled.handle("pix.efetivar", "simbanco.pix", True, order, key).kind == "indisponivel"
    bank.set_failure("pix", False)
    controlled.set_switch("resposta:pix.efetivar", False)
    assert bank.transferir(order) == (receipt, False)
    assert controlled.handle("pix.efetivar", "simbanco.pix", True, order, key).outputs == receipt
    assert bank.saldo(account) == controlled.saldo(account) == 200
    for when, available in ((NOW, 900), (NOW + timedelta(hours=9, minutes=59), 900), (NOW + timedelta(hours=10), 5000)):
        limit = bank.limite(account, Decimal(901), when)
        assert limit == controlled.limite(account, Decimal(901), when)
        assert (limit["disponivel_agora"], limit["dentro_do_limite"]) == (available, available >= 901)


def test_fee_change_and_expiry_at_the_bank_boundary(banks: tuple[Banco, Controlado], monkeypatch: pytest.MonkeyPatch) -> None:
    bank, controlled = banks
    inputs = {"conta": {"id": "CC-1188"}, "chave": "destino@exemplo.com", "valor": 100}
    original = bank.quote(inputs)
    assert original == controlled.quote(inputs) and original["tarifa"] == 0
    bank.set_failure("cotacao:muda", True)
    controlled.set_switch("cotacao:muda", True)
    updated = bank.quote(inputs)
    assert updated == controlled.quote(inputs) and updated["total"] == 105
    expired_at = datetime.fromisoformat(updated["valida_ate"])
    for quote, when, reason in ((original, NOW, "total incompatível"), (updated, expired_at, "cotação vencida")):
        monkeypatch.setattr(bank, "now", lambda instant=when: instant)
        controlled.set_clock(when.isoformat())
        order = dict(inputs, cotacao=quote, chave_idempotencia=quote["id"])
        refused, _ = bank.transferir(order)
        reply = controlled.handle("pix.efetivar", "simbanco.pix", True, order, quote["id"])
        assert refused["falha"]["tipo"] == reply.error_kind == "cotacao_recusada"
        assert reply.reason is not None and reason in reply.reason
        assert refused["falha"]["motivo"] == reply.reason
    assert bank.saldo("CC-1188") == controlled.saldo("CC-1188") == 5000


def test_statement_and_authorized_charge_windows(banks: tuple[Banco, Controlado]) -> None:
    bank, controlled = banks
    period = bank.periodo_extrato(12)
    assert period == controlled.handle("contas.definir_periodo_extrato", "simbanco.contas", False,
                                      {"ultimos_meses": 12}, "").outputs["periodo_extrato"]
    assert (period["de"], period["ate"], len(period["meses"])) == ("2025-12-01", "2026-11-01", 12)
    charges = bank.charges("C-1001", "Spotify", "2025-11-01", "2026-12-31")
    assert charges == controlled.charges("C-1001", "Spotify", "2025-11-01", "2026-12-31")
    assert (charges["de"], charges["ate"], charges["primeira"], charges["quantidade"]) == (
        "2026-01-01", "2026-11-01", "2026-05-10", 6,
    )
