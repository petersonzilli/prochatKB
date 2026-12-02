"""`aopkb estacao nova` and `aopkb estacao demo` (station §3)."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from aopkb.catalog.loader import validate
from aopkb.core.errors import AopkbError
from aopkb.gateway.server import stop
from aopkb.station.lifecycle import demo, nova
from aopkb.station.station import SEED, Station

PASSWORD = "senha-demo-2026"


def test_a_minimal_station_has_the_catalogs_and_one_engineer_but_no_drafts(tmp_path: Path) -> None:
    out = nova(tmp_path / "min", "eng", PASSWORD)
    st = Station(tmp_path / "min")
    try:
        assert out["primeiro_usuario"] == {"usuario": "eng", "papeis": ["engenharia"]}
        assert st.users.count() == 1
        assert not list(st.drafts.glob("*.aop")) and not (st.base / "testes").exists()
        assert not list((st.home / "controlado").iterdir())
        assert not st.registry.all_latest()
        assert validate(st.catalog(), functions_in_code=st.functions.names(), skill_exists=st.skills.exists) == []
    finally:
        st.close()


def test_a_demo_station_has_the_roteiro_users_and_the_seed_drafts(tmp_path: Path) -> None:
    out = demo(tmp_path / "demo", PASSWORD)
    users = yaml.safe_load((SEED / "demo" / "usuarios.yaml").read_text(encoding="utf-8"))
    st = Station(tmp_path / "demo")
    try:
        assert [u["usuario"] for u in out["usuarios"]] == [u["usuario"] for u in users]
        for u in users:
            user = st.users.get(u["usuario"])
            assert user is not None and user.grants == u["papeis"]
            st.users.authenticate(u["usuario"], PASSWORD)           # no password change asked first
        assert len(list(st.drafts.glob("*.aop"))) == len(list((SEED / "rascunhos").glob("*.aop")))
        assert out["publicadas"] == [] and not st.registry.all_latest()
    finally:
        st.close()


def test_a_published_demo_station_has_every_seed_aop(tmp_path: Path) -> None:
    try:
        out = demo(tmp_path / "demo", PASSWORD, publish=True)
        st = Station(tmp_path / "demo")
        try:
            assert len(out["publicadas"]) == len(list((SEED / "rascunhos").glob("*.aop")))
            assert len(st.registry.all_latest()) == len(out["publicadas"])
        finally:
            st.close()
    finally:
        stop(tmp_path / "demo")                  # publishing started the station's gateway


def test_both_refuse_a_folder_that_is_not_empty(tmp_path: Path) -> None:
    (tmp_path / "x").mkdir()
    (tmp_path / "x" / "algo.txt").write_text("")
    with pytest.raises(AopkbError, match="nova ou vazia"):
        nova(tmp_path / "x", "eng", PASSWORD)
    with pytest.raises(AopkbError, match="nova ou vazia"):
        demo(tmp_path / "x", PASSWORD)
