"""Propostas de revisao: conteudo, estados e armazenamento (docs/specs/aprendizado.md).

As tabelas ficam em `trilha.sqlite` e sao so de acrescimo: o estado de uma
proposta e o do ultimo registro do historico dela. Este modulo nao altera AOP,
catalogo, roteiro nem registro (INT-50, INT-56).
"""

from __future__ import annotations

import builtins
import json
import sqlite3
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from aopkb.core.errors import AopkbError, NotFoundError
from aopkb.core.ports import Clock
from aopkb.core.records import Actor

ALVOS = ("escolha", "etapa", "contrato_de_integracao", "roteiro", "vocabulario", "guardrail")  # INT-52
DECISOES = ("aprovada", "mantida_individual", "rejeitada")  # INT-54
ESTADOS = ("aberta", "em_curadoria", "agrupada", *DECISOES, "publicada")

_TABLES = ("propostas", "proposta_origens", "proposta_eventos")
_SCHEMA = """
CREATE TABLE IF NOT EXISTS propostas (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, proposta_id TEXT NOT NULL UNIQUE, alvo TEXT NOT NULL, aop TEXT NOT NULL,
    versao INTEGER NOT NULL, passo TEXT, linha INTEGER, ocorrido TEXT NOT NULL, solucao TEXT NOT NULL,
    aplica_se_a TEXT NOT NULL, mudanca_sugerida TEXT NOT NULL, usuario TEXT NOT NULL, papel TEXT NOT NULL, criada_em TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS proposta_origens (
    id INTEGER PRIMARY KEY AUTOINCREMENT, proposta_id TEXT NOT NULL, tipo TEXT NOT NULL, execucao TEXT NOT NULL,
    chamada TEXT, evento INTEGER, evidencias TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS proposta_eventos (
    id INTEGER PRIMARY KEY AUTOINCREMENT, proposta_id TEXT NOT NULL, estado TEXT NOT NULL, usuario TEXT NOT NULL,
    papel TEXT NOT NULL, em TEXT NOT NULL, justificativa TEXT, dados TEXT NOT NULL
);
"""


class ProposalError(AopkbError):
    """O ato sobre a proposta foi recusado."""


@dataclass(frozen=True)
class Origin:
    """De onde a proposta veio: a execucao, a chamada, o evento e as evidencias (INT-51)."""

    tipo: str  # intervencao, roteiro_superado ou caso_manual
    execucao: str
    chamada: str | None = None
    evento: int | None = None
    evidencias: tuple[str, ...] = ()


@dataclass(frozen=True)
class Draft:
    """O que o aplicativo preenche a partir da trilha. O operador completa o texto."""

    alvo: str
    aop: str
    versao: int
    passo: str | None
    linha: int | None
    ocorrido: str
    solucao: str
    aplica_se_a: str
    mudanca_sugerida: dict[str, Any]
    origens: tuple[Origin, ...]


@dataclass(frozen=True)
class Change:
    estado: str
    por: Actor
    em: datetime
    justificativa: str | None = None
    dados: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Proposal:
    proposta_id: str
    alvo: str
    aop: str
    versao: int
    passo: str | None
    linha: int | None
    ocorrido: str
    solucao: str
    aplica_se_a: str
    mudanca_sugerida: dict[str, Any]
    autor: Actor
    criada_em: datetime
    origens: tuple[Origin, ...]
    historico: tuple[Change, ...]

    @property
    def estado(self) -> str:
        return self.historico[-1].estado

    @property
    def decisao(self) -> Change | None:
        """A decisao do arquiteto, com a justificativa (INT-54)."""
        return next((change for change in reversed(self.historico) if change.estado in DECISOES), None)

    @property
    def publicacoes(self) -> tuple[dict[str, Any], ...]:
        """As versoes e os commits que atenderam a proposta (INT-55)."""
        return tuple(change.dados for change in self.historico if change.estado == "publicada")

    def as_dict(self) -> dict[str, Any]:
        decisao = self.decisao
        return {
            "proposta_id": self.proposta_id,
            "estado": self.estado,
            "alvo": self.alvo,
            "aop": self.aop,
            "versao": self.versao,
            "passo": self.passo,
            "linha": self.linha,
            "ocorrido": self.ocorrido,
            "solucao": self.solucao,
            "aplica_se_a": self.aplica_se_a,
            "mudanca_sugerida": self.mudanca_sugerida,
            "autor": self.autor.model_dump(),
            "criada_em": self.criada_em.isoformat(),
            "origens": [
                {"tipo": o.tipo, "execucao": o.execucao, "chamada": o.chamada, "evento": o.evento, "evidencias": list(o.evidencias)}
                for o in self.origens
            ],
            "decisao": None
            if decisao is None
            else {
                "decisao": decisao.estado,
                "justificativa": decisao.justificativa,
                "por": decisao.por.model_dump(),
                "em": decisao.em.isoformat(),
            },
            "publicacoes": list(self.publicacoes),
            "historico": [
                {"estado": c.estado, "por": c.por.model_dump(), "em": c.em.isoformat(), "justificativa": c.justificativa}
                for c in self.historico
            ],
        }


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


class _UtcClock:
    """O relogio do computador, quando ninguem passa outro."""

    def now(self) -> datetime:
        return datetime.now(UTC)

    async def sleep(self, seconds: float) -> None:
        raise NotImplementedError("as propostas nao esperam")


class ProposalStore:
    def __init__(self, db_path: Path, clock: Clock | None = None) -> None:
        """`clock` e a porta `core.ports.Clock`: a estacao passa a dela, e os testes, um relogio fixo (A-12)."""
        self._clock = clock or _UtcClock()
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(db_path, isolation_level=None, timeout=30)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(_SCHEMA)
        for table in _TABLES:  # o historico e so de acrescimo
            for action in ("UPDATE", "DELETE"):
                self._db.execute(
                    f"CREATE TRIGGER IF NOT EXISTS {table}_no_{action.lower()} BEFORE {action} ON {table} "
                    "BEGIN SELECT RAISE(ABORT, 'propostas so de acrescimo'); END"
                )

    def close(self) -> None:
        self._db.close()

    # --- leitura ---

    def get(self, proposta_id: str) -> Proposal:
        row = self._db.execute("SELECT * FROM propostas WHERE proposta_id = ?", (proposta_id,)).fetchone()
        if row is None:
            raise NotFoundError(f"proposta nao encontrada: {proposta_id}")
        origins = tuple(
            Origin(o["tipo"], o["execucao"], o["chamada"], o["evento"], tuple(json.loads(o["evidencias"])))
            for o in self._db.execute("SELECT * FROM proposta_origens WHERE proposta_id = ? ORDER BY id", (proposta_id,))
        )
        history = tuple(
            Change(
                c["estado"],
                Actor(usuario=c["usuario"], papel=c["papel"]),
                datetime.fromisoformat(c["em"]),
                c["justificativa"],
                json.loads(c["dados"]),
            )
            for c in self._db.execute("SELECT * FROM proposta_eventos WHERE proposta_id = ? ORDER BY id", (proposta_id,))
        )
        return Proposal(
            proposta_id=row["proposta_id"],
            alvo=row["alvo"],
            aop=row["aop"],
            versao=row["versao"],
            passo=row["passo"],
            linha=row["linha"],
            ocorrido=row["ocorrido"],
            solucao=row["solucao"],
            aplica_se_a=row["aplica_se_a"],
            mudanca_sugerida=json.loads(row["mudanca_sugerida"]),
            autor=Actor(usuario=row["usuario"], papel=row["papel"]),
            criada_em=datetime.fromisoformat(row["criada_em"]),
            origens=origins,
            historico=history,
        )

    def list(self, estado: str | None = None) -> list[Proposal]:
        ids = [row[0] for row in self._db.execute("SELECT proposta_id FROM propostas ORDER BY seq")]
        found = [self.get(proposta_id) for proposta_id in ids]
        return [proposal for proposal in found if estado is None or proposal.estado == estado]

    # --- gravacao ---

    def _change(
        self, proposta_id: str, estado: str, actor: Actor, justificativa: str | None = None, dados: dict[str, Any] | None = None
    ) -> None:
        self._db.execute(
            "INSERT INTO proposta_eventos (proposta_id, estado, usuario, papel, em, justificativa, dados) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                proposta_id,
                estado,
                actor.usuario,
                actor.papel,
                self._clock.now().astimezone(UTC).isoformat(timespec="seconds"),
                justificativa,
                _json(dados or {}),
            ),
        )

    def _origins(self, proposta_id: str, origins: tuple[Origin, ...]) -> None:
        for origin in origins:
            self._db.execute(
                "INSERT INTO proposta_origens (proposta_id, tipo, execucao, chamada, evento, evidencias) VALUES (?, ?, ?, ?, ?, ?)",
                (proposta_id, origin.tipo, origin.execucao, origin.chamada, origin.evento, _json(list(origin.evidencias))),
            )

    def open(self, draft: Draft, actor: Actor) -> Proposal:
        """Registra a proposta, no estado `aberta`."""
        if draft.alvo not in ALVOS:
            raise ProposalError(f"alvo desconhecido: {draft.alvo}. Use um de: {', '.join(ALVOS)}.")
        missing = [name for name in ("ocorrido", "solucao", "aplica_se_a") if not getattr(draft, name).strip()]
        if missing:
            raise ProposalError(f"a proposta precisa de: {', '.join(missing)} (INT-51).")
        if not draft.origens:
            raise ProposalError("a proposta precisa de ao menos uma origem (INT-51).")
        self._db.execute("BEGIN IMMEDIATE")
        try:
            number = self._db.execute("SELECT COALESCE(MAX(seq), 0) + 1 FROM propostas").fetchone()[0]
            proposta_id = f"P-{number:04d}"
            self._db.execute(
                "INSERT INTO propostas (proposta_id, alvo, aop, versao, passo, linha, ocorrido, solucao, aplica_se_a,"
                " mudanca_sugerida, usuario, papel, criada_em) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    proposta_id,
                    draft.alvo,
                    draft.aop,
                    draft.versao,
                    draft.passo,
                    draft.linha,
                    draft.ocorrido.strip(),
                    draft.solucao.strip(),
                    draft.aplica_se_a.strip(),
                    _json(draft.mudanca_sugerida),
                    actor.usuario,
                    actor.papel,
                    self._clock.now().astimezone(UTC).isoformat(timespec="seconds"),
                ),
            )
            self._origins(proposta_id, draft.origens)
            self._change(proposta_id, "aberta", actor)
            self._db.execute("COMMIT")
        except Exception:
            self._db.execute("ROLLBACK")
            raise
        return self.get(proposta_id)

    def forward(self, proposta_id: str, actor: Actor, *, group: tuple[str, ...] = ()) -> Proposal:
        """Curadoria: passa a `em_curadoria` e junta propostas com o mesmo alvo e a mesma mudanca sugerida."""
        proposal = self.get(proposta_id)
        if proposal.estado != "aberta":
            raise ProposalError(f"{proposta_id} esta `{proposal.estado}`. So uma proposta aberta e encaminhada.")
        others = [self.get(other) for other in group]
        for other in others:
            if other.proposta_id == proposta_id or other.estado not in ("aberta", "em_curadoria"):
                raise ProposalError(f"{other.proposta_id} nao pode ser agrupada: esta `{other.estado}`.")
            if (other.alvo, other.mudanca_sugerida) != (proposal.alvo, proposal.mudanca_sugerida):
                raise ProposalError(
                    f"{other.proposta_id} propoe outra mudanca. So propostas com o mesmo alvo e a mesma mudanca sao agrupadas."
                )
        self._db.execute("BEGIN IMMEDIATE")
        try:
            for other in others:
                self._origins(proposta_id, other.origens)  # o grupo mantem todas as origens
                self._change(other.proposta_id, "agrupada", actor, dados={"em": proposta_id})
            self._change(proposta_id, "em_curadoria", actor, dados={"agrupadas": [other.proposta_id for other in others]})
            self._db.execute("COMMIT")
        except Exception:
            self._db.execute("ROLLBACK")
            raise
        return self.get(proposta_id)

    def decide(self, proposta_id: str, decisao: str, justificativa: str, actor: Actor) -> Proposal:
        """A decisao do arquiteto: vira regra, segue individual ou e recusada (INT-54)."""
        if actor.papel != "arquiteto":
            raise ProposalError(f"so o arquiteto decide uma proposta. O papel `{actor.papel}` nao pode decidir.")
        if decisao not in DECISOES:
            raise ProposalError(f"decisao desconhecida: {decisao}. Use uma de: {', '.join(DECISOES)}.")
        if not justificativa.strip():
            raise ProposalError("a decisao exige justificativa.")
        proposal = self.get(proposta_id)
        if proposal.estado != "em_curadoria":
            raise ProposalError(f"{proposta_id} esta `{proposal.estado}`. So uma proposta em curadoria e decidida.")
        self._change(proposta_id, decisao, actor, justificativa.strip())
        return self.get(proposta_id)

    def check_publishable(self, ids: tuple[str, ...]) -> None:
        """Antes de publicar: so uma proposta aprovada pode ser atendida por uma versao."""
        for proposta_id in ids:
            estado = self.get(proposta_id).estado
            if estado not in ("aprovada", "publicada"):
                raise ProposalError(f"{proposta_id} esta `{estado}`. So uma proposta aprovada e atendida por uma publicacao.")

    def mark_published(self, ids: tuple[str, ...], *, aop: str, versao: int, commit: str, actor: Actor) -> None:
        """Liga cada proposta a versao e ao commit que a atenderam (INT-55). Chamado pelo `studio`, depois do commit."""
        self.check_publishable(ids)
        for proposta_id in ids:
            self._change(proposta_id, "publicada", actor, dados={"aop": aop, "versao": versao, "commit": commit})

    def mark_catalog_published(self, ids: tuple[str, ...], *, files: builtins.list[str], commit: str, actor: Actor) -> None:
        """Liga cada proposta aos arquivos de catalogo e ao commit que a atenderam: um roteiro, uma integracao (INT-55)."""
        self.check_publishable(ids)
        for proposta_id in ids:
            self._change(proposta_id, "publicada", actor, dados={"catalogo": files, "commit": commit})
