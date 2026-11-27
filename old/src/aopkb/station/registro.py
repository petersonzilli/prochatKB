"""O registro de operacao da estacao: o que as tarefas em segundo plano fizeram e o que deu errado (A-10).

Nao e a trilha. A trilha guarda o que cada execucao fez e vale para a auditoria; o registro de operacao serve para a
engenharia entender uma falha que aconteceu sem ninguem olhando, como um backup automatico ou uma conducao do painel.
Fica em `aopkb.log`, na pasta da estacao, com tres arquivos de ate 1 MB, e nao entra no backup.
"""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

FILE = "aopkb.log"
_MARK = "_aopkb_registro"


def start(home: Path) -> None:
    """Liga o registro em `home/aopkb.log`. Chamar de novo, com a mesma pasta, nao duplica as linhas."""
    logger = logging.getLogger("aopkb")
    path = (Path(home) / FILE).resolve()
    if any(getattr(handler, _MARK, None) == path for handler in logger.handlers):
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(path, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    setattr(handler, _MARK, path)
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
