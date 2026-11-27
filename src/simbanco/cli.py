"""simbanco command line: servir, no-ar, parar, situacao, relogio, codigo, falha."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import httpx

SEED = Path(__file__).resolve().parents[2] / "seed" / "simbanco" / "dados.yaml"
DEFAULT_PORT = 8791


def home() -> Path:
    return Path(os.environ.get("SIMBANCO_HOME") or Path.home() / ".simbanco").expanduser()


def url(port: int | None = None) -> str:
    if port is None:
        info = home() / "servico.json"
        port = json.loads(info.read_text())["porta"] if info.exists() else DEFAULT_PORT
    return f"http://127.0.0.1:{port}"


def call(method: str, path: str, **kw: object) -> dict:
    try:
        r = httpx.request(method, url() + path, timeout=5, **kw)  # type: ignore[arg-type]
    except httpx.HTTPError:
        print("simbanco fora do ar", file=sys.stderr)
        sys.exit(1)
    return r.json()


def main() -> None:
    p = argparse.ArgumentParser(prog="simbanco", description="Sistemas do banco simulados.")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("servir")
    s.add_argument("--porta", type=int, default=DEFAULT_PORT)
    s.add_argument("--substituir", action="store_true")
    sub.add_parser("no-ar")
    sub.add_parser("parar")
    sub.add_parser("situacao")
    r = sub.add_parser("relogio")
    r.add_argument("acao", choices=["definir", "real"])
    r.add_argument("agora", nargs="?")
    c = sub.add_parser("codigo")
    c.add_argument("--cliente", required=True)
    f = sub.add_parser("falha")
    f.add_argument("sistema")
    g = f.add_mutually_exclusive_group(required=True)
    g.add_argument("--ligar", action="store_true")
    g.add_argument("--desligar", action="store_true")
    a = p.parse_args()

    if a.cmd == "servir":
        if a.substituir:
            try:
                httpx.post(f"http://127.0.0.1:{a.porta}/admin/parar", timeout=2)
                time.sleep(0.8)
            except httpx.HTTPError:
                pass
        h = home()
        h.mkdir(parents=True, exist_ok=True)
        (h / "servico.json").write_text(json.dumps({"pid": os.getpid(), "porta": a.porta}))
        import uvicorn

        from .app import create_app

        print(f"simbanco em http://127.0.0.1:{a.porta} · dados em {h}")
        uvicorn.run(create_app(h, SEED, a.porta), host="127.0.0.1", port=a.porta, log_level="warning")
    elif a.cmd == "no-ar":
        print(json.dumps(call("GET", "/saude"), ensure_ascii=False, indent=1))
    elif a.cmd == "parar":
        call("POST", "/admin/parar")
        print("simbanco parando")
    elif a.cmd == "situacao":
        st = call("GET", "/admin/estado")
        print(f"clientes cadastrados: {len(st['clientes'])} · transferências: {len(st['transferencias'])} · "
              f"agendamentos: {len(st['agendamentos'])} · falhas: {st['falhas']}")
        print("Caixa de saída:")
        for m in st["saidas"]:
            print(f"  {m['mensagem_id']} → {m['destinatario']} · {m.get('tipo')} · {m.get('assunto') or m.get('parecer') or ''}")
    elif a.cmd == "relogio":
        out = call("POST", "/admin/relogio", json={"agora": a.agora if a.acao == "definir" else None})
        print(f"relógio do simbanco: {out['relogio']} ({'fixado' if out['fixo'] else 'real'})")
    elif a.cmd == "codigo":
        out = call("GET", f"/admin/codigo?cliente={a.cliente}")
        if "codigo" not in out:
            print(out.get("motivo", "sem código"), file=sys.stderr)
            sys.exit(1)
        print(out["codigo"])
    elif a.cmd == "falha":
        print(call("POST", "/admin/falha", json={"sistema": a.sistema, "ligar": a.ligar}))


if __name__ == "__main__":
    main()
