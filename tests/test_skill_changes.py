"""A skill change request follows the skill format; a test run with no tests never passes."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
import yaml

from aopkb.skills.changes import ChangeRequests
from aopkb.skills.repo import SkillsRepo
from aopkb.skills.sandbox import Sandbox

from .helpers import SEED

pytestmark = pytest.mark.medium

CODE = "def executar(cnpj_informado):\n    return {'cnpj': None, 'validacao': {'valido': False}}\n"


def _repo(tmp: Path) -> SkillsRepo:
    repo = SkillsRepo(tmp / "skills")
    repo.init_from_seed(SEED / "skills")
    return repo


def test_manifest_out_of_format_is_refused(tmp_path: Path) -> None:
    crs = ChangeRequests(None, _repo(tmp_path), None)
    bad = {"skill.yaml": "nome: cadastros/validar_cnpj\nversao: 2\nentrada: validar_cnpj.py:executar\n"
                         "contrato:\n  entradas: {cnpj_informado: Texto}\n  saidas: {cnpj: 'Cnpj?', validacao: ValidacaoCnpj}\n",
           "validar_cnpj.py": CODE}
    problems = "\n".join(crs.check("cadastros/validar_cnpj", bad))
    for expected in ("'skill'", "'dono'", "'testes'", "modulo:funcao"):
        assert expected in problems
    good = yaml.safe_load((SEED / "controlado" / "aprendizado.yaml").read_text())["candidatos"][0]["mudancas"][0]["arquivos"]
    assert crs.check("cadastros/validar_cnpj", good) == []


def test_a_run_without_tests_fails(tmp_path: Path) -> None:
    folder = tmp_path / "habilidade"
    folder.mkdir()
    (folder / "skill.yaml").write_text("skill: x/y\nversao: 1\nentrada: m:executar\n")
    (folder / "m.py").write_text(CODE)
    res = asyncio.run(Sandbox(_repo(tmp_path), tmp_path / "tmp", tmp_path / "estacao").test(folder=folder))
    assert not res.ok and res.error == "a habilidade não declara testes"
