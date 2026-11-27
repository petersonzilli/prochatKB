"""cnpjota command line."""

from __future__ import annotations

import argparse
import getpass
import json
import os
import socket
import sys
import time
from pathlib import Path

import httpx
import yaml

from .site import Store, create_app

DEFAULT_PORT = 8790


def home() -> Path:
    return Path(os.environ.get("CNPJOTA_HOME") or Path.home() / ".cnpjota").expanduser()


def port() -> int:
    info = home() / "servico.json"
    return json.loads(info.read_text())["porta"] if info.exists() else DEFAULT_PORT


def main() -> None:
    p = argparse.ArgumentParser(prog="cnpjota", description="Site local de consulta de CNPJ (Receita simulada).")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("complementar")
    c.add_argument("arquivo")
    i = sub.add_parser("ingerir")
    i.add_argument("pasta")
    i.add_argument("--uf", action="append")
    conta = sub.add_parser("conta")
    conta.add_argument("acao", choices=["criar", "listar"])
    conta.add_argument("email", nargs="?")
    s = sub.add_parser("servir")
    s.add_argument("--porta", type=int, default=DEFAULT_PORT)
    s.add_argument("--verificacao-apos", type=int, default=0)
    s.add_argument("--aviso")
    s.add_argument("--substituir", action="store_true")
    sub.add_parser("no-ar")
    sub.add_parser("parar")
    sub.add_parser("situacao")
    a = p.parse_args()
    store = Store(home())
    if a.cmd == "complementar":
        data = yaml.safe_load(Path(a.arquivo).read_text(encoding="utf-8"))
        n = store.add_companies(data.get("empresas", []))
        print(f"{n} empresas sintéticas no CNPJota ({home()})")
    elif a.cmd == "ingerir":
        print("A ingestão do retrato de dados abertos é opcional e não faz parte desta versão; "
              "as demonstrações usam só o complemento sintético.", file=sys.stderr)
        sys.exit(1)
    elif a.cmd == "conta":
        if a.acao == "criar":
            if not a.email:
                p.error("informe o e-mail")
            pwd = os.environ.get("CNPJOTA_SENHA") or getpass.getpass(f"Senha de {a.email}: ")
            store.add_account(a.email, pwd)
            print(f"Conta criada: {a.email}")
        else:
            for e in store.accounts():
                print(e)
    elif a.cmd == "servir":
        if a.substituir:
            try:
                httpx.post(f"http://127.0.0.1:{a.porta}/admin/parar", timeout=2)
                time.sleep(0.8)
            except httpx.HTTPError:
                pass
        (home() / "servico.json").write_text(json.dumps({"pid": os.getpid(), "porta": a.porta}))
        import uvicorn

        app = create_app(home(), check_after=a.verificacao_apos, notice=a.aviso, port=a.porta)
        socks = []
        for fam, addr in ((socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1")):
            sk = socket.socket(fam, socket.SOCK_STREAM)
            sk.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sk.bind((addr, a.porta))
            socks.append(sk)
        print(f"CNPJota em http://cnpjota.localhost:{a.porta} · dados em {home()}")
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        server.run(sockets=socks)
    elif a.cmd in ("no-ar", "situacao"):
        try:
            print(json.dumps(httpx.get(f"http://127.0.0.1:{port()}/saude", timeout=3).json(), ensure_ascii=False, indent=1))
        except httpx.HTTPError:
            print("cnpjota fora do ar", file=sys.stderr)
            sys.exit(1)
    elif a.cmd == "parar":
        try:
            httpx.post(f"http://127.0.0.1:{port()}/admin/parar", timeout=3)
            print("cnpjota parando")
        except httpx.HTTPError:
            print("cnpjota fora do ar", file=sys.stderr)


if __name__ == "__main__":
    main()
