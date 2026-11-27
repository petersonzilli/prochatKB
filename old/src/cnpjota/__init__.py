"""CNPJota: um site local de consulta de CNPJ, sobre a base aberta da Receita Federal.

E um servico separado do `aopkb` (docs/specs/cnpjota.md). Nao importa `aopkb`
e nao e importado por ele: o unico vinculo e o endereco no catalogo de recursos.
"""

from __future__ import annotations

import os
from pathlib import Path

DEFAULT_PORT = 8790
HOST = "cnpjota.localhost"


def home_dir() -> Path:
    """A pasta do servico: o banco de dados e as contas. Fica fora do repositorio."""
    return Path(os.environ.get("CNPJOTA_HOME", Path.home() / ".cnpjota"))
