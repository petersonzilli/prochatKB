from __future__ import annotations

import argparse
from pathlib import Path

from .app import GatewayConfig
from .server import DEFAULT_PORT, serve

parser = argparse.ArgumentParser(prog="aopkb.gateway", description="Servico local do gateway de integracoes.")
parser.add_argument("--home", type=Path, required=True)
parser.add_argument("--port", type=int, default=DEFAULT_PORT)
arguments = parser.parse_args()
serve(GatewayConfig(home=arguments.home, port=arguments.port))
