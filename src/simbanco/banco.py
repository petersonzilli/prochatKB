"""simbanco: the bank's systems, simulated (spec simulated-services.md §2).
A third party for the platform: imports nothing from aopkb or cnpjota (R12)."""

from __future__ import annotations

import hashlib
import json
import random
import re
import threading
import unicodedata
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml

SYSTEMS = ("cadastro", "listas", "gerentes", "comunicacao", "operacoes", "contas", "pix", "dict", "conhecimento", "canal",
           "extrato", "cotacao")
CODE_TTL = timedelta(minutes=5)
NAMED_QUERIES = ("clientes_por_cnpj", "solicitacoes_por_cnpj", "solicitacoes_por_data")


def plain(text: str) -> str:
    return re.sub(r"[^0-9A-Za-z]", "", text or "").upper()


def norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower().replace("th", "t")
    return re.sub(r"[^a-z0-9 ]", " ", text).strip()


def score(a: str, b: str) -> float:
    ta, tb = set(norm(a).split()), set(norm(b).split())
    return len(ta & tb) / max(len(ta), len(tb)) if ta and tb else 0.0


class Banco:
    def __init__(self, home: Path, seed: Path) -> None:
        self.home = home
        self.home.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        data_file = home / "dados.yaml"
        if not data_file.exists() and seed.exists():
            data_file.write_text(seed.read_text(encoding="utf-8"), encoding="utf-8")
        self.data: dict[str, Any] = yaml.safe_load(data_file.read_text(encoding="utf-8")) if data_file.exists() else {}
        self.state_file = home / "estado.json"

    # -- state ------------------------------------------------------------------------
    def state(self) -> dict[str, Any]:
        if self.state_file.exists():
            return json.loads(self.state_file.read_text(encoding="utf-8"))
        return {"escritas": {}, "clientes": [], "saidas": [], "transferencias": [], "agendamentos": [], "ajustes": [],
                "falhas": {}, "relogio": None, "codigos": {}, "seq": 0}

    def save(self, st: dict[str, Any]) -> None:
        tmp = self.state_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(st, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        tmp.replace(self.state_file)

    def now(self) -> datetime:
        fixed = self.state().get("relogio")
        if fixed:
            base, set_at = fixed["base"], fixed["definido_em"]
            elapsed = datetime.now(UTC) - datetime.fromisoformat(set_at)
            return datetime.fromisoformat(base) + elapsed
        return datetime.now(UTC).astimezone()

    def set_clock(self, iso: str | None) -> None:
        with self.lock:
            st = self.state()
            st["relogio"] = {"base": iso, "definido_em": datetime.now(UTC).isoformat()} if iso else None
            self.save(st)

    def set_failure(self, system: str, on: bool) -> None:
        with self.lock:
            st = self.state()
            if system in ("cotacao:muda", "cotacao:expira") and bool(st["falhas"].get(system)) != on:
                st["cotacoes"] = {}
            st["falhas"][system] = on
            self.save(st)

    def failing(self, system: str) -> bool:
        return bool(self.state()["falhas"].get(system))

    def write(self, system: str, key: str, fn: Any) -> tuple[dict[str, Any], bool]:
        """Idempotent write: a repeated key returns the first result. Returns (result, drop_response)."""
        with self.lock:
            st = self.state()
            done = st["escritas"].get(key)
            if done is not None:
                return done, False
            result = fn(st)
            if "falha" not in result:
                st["escritas"][key] = result
            self.save(st)
            return result, self.failing(system)

    @staticmethod
    def seq(st: dict[str, Any]) -> int:
        st["seq"] = int(st.get("seq", 0)) + 1
        return st["seq"]

    # -- cadastro --------------------------------------------------------------------------
    def solicitacoes(self, day: str) -> list[dict[str, Any]]:
        return [dict(s, data=day) for s in (self.data.get("solicitacoes") or {}).get(day, [])]

    def registrar(self, body: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        def fn(st: dict[str, Any]) -> dict[str, Any]:
            n = self.seq(st)
            reg = {"codigo_cliente": f"PJ-{n:05d}", "cnpj": body["cliente"]["cnpj"], "checklist": body["checklist"],
                   "registrado_em": self.now().isoformat()}
            st["clientes"].append({**reg, "razao_social": body["cliente"].get("razao_social")})
            return {"registro": reg}
        return self.write("cadastro", body["chave_idempotencia"], fn)

    def sql(self, consulta: str, params: dict[str, Any]) -> dict[str, Any]:
        if consulta not in NAMED_QUERIES:
            return {"falha": {"tipo": "consulta_desconhecida", "motivo": f"só consultas nomeadas: {', '.join(NAMED_QUERIES)}"}}
        st = self.state()
        if consulta == "clientes_por_cnpj":
            rows = [c for c in st["clientes"] if c["cnpj"] == plain(params.get("cnpj", ""))]
        elif consulta == "solicitacoes_por_cnpj":
            rows = [dict(s, data=d) for d, ss in (self.data.get("solicitacoes") or {}).items() for s in ss
                    if plain(s["cnpj_informado"]) == plain(params.get("cnpj", ""))]
        else:
            rows = self.solicitacoes(params.get("data", ""))
        return {"linhas": rows[:200]}

    # -- listas, gerentes, comunicação ---------------------------------------------------------
    def triagem(self, cnpj: str, quadro: list[dict[str, Any]]) -> list[dict[str, Any]]:
        found = []
        for e in self.data.get("listas", []):
            if plain(e.get("documento", "")) == plain(cnpj):
                found.append({"lista": e["lista"], "entrada": e["entrada"], "nome": e["nome"], "alvo": "empresa", "pontuacao": 1.0})
            for s in quadro or []:
                sc = score(s["nome"], e["nome"])
                if sc >= 0.6:
                    found.append({"lista": e["lista"], "entrada": e["entrada"], "nome": s["nome"], "alvo": "socio",
                                  "pontuacao": round(sc, 2)})
        return found

    def gerente(self, cnpj: str) -> dict[str, Any] | None:
        gs = self.data.get("gerentes", [])
        g = next((x for x in gs if x["cnpj"] == plain(cnpj)), None) or next((x for x in gs if x["cnpj"] == "*"), None)
        return {k: g[k] for k in ("matricula", "nome", "caixa_interna")} if g else None

    def documento(self, body: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        dest = str(body.get("destinatario", ""))
        if not dest.endswith("@banco.interno"):
            return {"falha": {"tipo": "destinatario_externo", "motivo": f"o canal interno recusa endereços externos: {dest}"}}, False

        def fn(st: dict[str, Any]) -> dict[str, Any]:
            msg = {"mensagem_id": f"MSG-{self.seq(st):05d}", "destinatario": dest, "entregue": True}
            st["saidas"].append({**msg, "assunto": body.get("assunto"), "tipo": "documento", "em": self.now().isoformat()})
            return {"envio": msg}
        return self.write("comunicacao", body["chave_idempotencia"], fn)

    def notificar(self, body: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        def fn(st: dict[str, Any]) -> dict[str, Any]:
            msg = {"mensagem_id": f"MSG-{self.seq(st):05d}", "entregue": True}
            sol = body.get("solicitacao") or {}
            st["saidas"].append({**msg, "destinatario": f"{sol.get('gerente_comercial')}@banco.interno", "tipo": "aviso",
                                 "parecer": body.get("parecer"), "em": self.now().isoformat()})
            return {"aviso": msg}
        return self.write("comunicacao", body["chave_idempotencia"], fn)

    # -- contas, DICT e Pix ---------------------------------------------------------------------
    def cliente(self, cid: str) -> dict[str, Any] | None:
        return next((c for c in self.data.get("clientes", []) if c["id"] == cid), None)

    def conta(self, conta_id: str) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        for c in self.data.get("clientes", []):
            for k in c.get("contas", []):
                if k["id"] == conta_id:
                    return c, k
        return None, None

    def saldo(self, conta_id: str) -> Decimal:
        _, k = self.conta(conta_id)
        base = Decimal(str(k["saldo"])) if k else Decimal(0)
        for t in self.state()["transferencias"]:
            if t["conta_id"] == conta_id:
                base -= Decimal(str(t.get("total", t["valor"])))
        return base

    def contas(self, cid: str) -> list[dict[str, Any]] | None:
        c = self.cliente(cid)
        if c is None:
            return None
        return [{"id": k["id"], "cliente_id": cid, "tipo": k["tipo"], "final": k["final"], "apelido": k["apelido"]}
                for k in c.get("contas", [])]

    def periodo_extrato(self, months: int) -> dict[str, Any]:
        """The last `months` months by the bank's clock, counting the current one."""
        now = self.now()
        months = max(1, min(int(months), 24))
        y, m = now.year, now.month
        keys = []
        for _ in range(months):
            keys.append(f"{y:04d}-{m:02d}")
            y, m = (y - 1, 12) if m == 1 else (y, m - 1)
        keys.reverse()
        return {"de": f"{keys[0]}-01", "ate": now.date().isoformat(), "meses": keys}

    def lancamentos(self, cid: str, mes: str, merchant: str, instrument: str) -> dict[str, Any]:
        """One month of the statement up to today, filtered by merchant and instrument (`todos` keeps every one)."""
        today = self.now().date().isoformat()
        rows = [dict(p) for p in (self.data.get("extrato") or {}).get(cid, []) if str(p["data"]).startswith(mes)
                and str(p["data"]) <= today and norm(p["estabelecimento"]) == norm(merchant)
                and (instrument == "todos" or p["instrumento"] == instrument)]
        return {"mes": mes, "lancamentos": sorted(rows, key=lambda p: str(p["data"]))}

    def charges(self, customer: str, merchant: str, start: str, end: str) -> dict[str, Any]:
        start = max(start, "2026-01-01")
        end = min(end, self.now().date().isoformat())
        postings = (self.data.get("extrato") or {}).get(customer, [])
        charges = [dict(posting) for posting in postings if posting.get("id")
                   and start <= str(posting["data"]) <= end
                   and norm(posting["estabelecimento"]) == norm(merchant)]
        charges.sort(key=lambda item: item["data"])
        return {"de": start, "ate": end, "cobrancas": charges, "quantidade": len(charges),
                 "primeira": charges[0]["data"] if charges else None}

    def contatos(self, cid: str, termo: str) -> list[dict[str, Any]]:
        t = norm(termo)
        out = []
        for c in (self.cliente(cid) or {}).get("contatos", []):
            nome = norm(c["nome_exibicao"])
            if t and (t in nome or any(w in nome.split() for w in t.split()) or t == norm(c["chave"])):
                out.append(dict(c))
        exact = [c for c in out if norm(c["nome_exibicao"]) == t or norm(c["chave"]) == t]
        return exact or out  # a full name or a key names one contact

    def periodo(self, when: datetime) -> tuple[str, Decimal, datetime, datetime]:
        cfg = self.data.get("pix", {})
        h_ini = int(str(cfg.get("noturno_de", "20:00")).split(":")[0])
        h_fim = int(str(cfg.get("noturno_ate", "06:00")).split(":")[0])
        day = when.replace(hour=0, minute=0, second=0, microsecond=0)
        noturno = Decimal(str(cfg.get("limite_noturno", 1000)))
        if when.hour >= h_ini:
            return "noturno", noturno, day.replace(hour=h_ini), day.replace(hour=h_fim) + timedelta(days=1)
        if when.hour < h_fim:
            return "noturno", noturno, day.replace(hour=h_ini) - timedelta(days=1), day.replace(hour=h_fim)
        return "diurno", Decimal(str(cfg.get("limite_diurno", 5000))), day.replace(hour=h_fim), day.replace(hour=h_ini)

    def limite(self, conta_id: str, valor: Decimal, when: datetime) -> dict[str, Any]:
        periodo, lim, start, end = self.periodo(when)
        used = sum((Decimal(str(t["valor"])) for t in self.state()["transferencias"]
                    if t["conta_id"] == conta_id and start <= datetime.fromisoformat(t["em"]) < end), Decimal(0))
        disponivel = max(Decimal(0), lim - used)
        return {"dentro_do_limite": valor <= disponivel, "periodo": periodo, "limite_periodo": float(lim),
                "disponivel_agora": float(disponivel), "proximo_periodo_inicio": end.isoformat()}

    @staticmethod
    def quote_key(account: str, pix_key: str, amount: Decimal) -> str:
        return json.dumps([account, pix_key, str(amount.normalize())])

    @staticmethod
    def pix_fee(account: str, switches: dict[str, bool]) -> Decimal:
        fee = Decimal(10 if account == "CD-8765" else 0)
        return fee + 5 if switches.get("cotacao:muda") else fee

    def quote(self, inputs: dict[str, Any]) -> dict[str, Any]:
        account, pix_key = inputs["conta"]["id"], inputs["chave"]
        amount = Decimal(str(inputs["valor"]))
        with self.lock:
            st = self.state()
            now = self.now()
            fee = self.pix_fee(account, st["falhas"])
            key = self.quote_key(account, pix_key, amount)
            quotes = st.setdefault("cotacoes", {})
            previous = quotes.get(key)
            if previous and now < datetime.fromisoformat(previous["valida_ate"]):
                return previous
            expires = now if st["falhas"].get("cotacao:expira") else now + timedelta(minutes=2)
            quote = {"id": f"COT-{self.seq(st):06d}", "conta_id": account, "chave": pix_key,
                     "valor": float(amount), "tarifa": float(fee), "total": float(amount + fee),
                     "valida_ate": expires.isoformat()}
            quotes[key] = quote
            self.save(st)
            return quote

    def quote_refusal(self, st: dict[str, Any], inputs: dict[str, Any], amount: Decimal) -> str | None:
        account, pix_key = inputs["conta"]["id"], inputs["chave"]
        quote = inputs.get("cotacao")
        if not isinstance(quote, dict):
            return "cotação ausente"
        if (quote.get("conta_id"), quote.get("chave"), quote.get("valor")) != (account, pix_key, float(amount)):
            return "cotação de outra conta, chave ou valor"
        issued = st.get("cotacoes", {}).get(self.quote_key(account, pix_key, amount))
        if issued is None:
            return "cotação desconhecida, substituída ou alterada"
        if quote.get("total") != float(amount + Decimal(str(issued["tarifa"]))):
            return "total incompatível com o valor e a tarifa da cotação"
        if issued != quote:
            return "cotação desconhecida, substituída ou alterada"
        if self.now() >= datetime.fromisoformat(issued["valida_ate"]):
            return "cotação vencida"
        return None

    @staticmethod
    def mask(chave: str) -> str:
        if "@" in chave:
            u, d = chave.split("@", 1)
            return f"{u[:2]}***@{d}"
        return chave[:4] + "****" + chave[-4:]

    def transferir(self, body: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        conta_id, valor = body["conta"]["id"], Decimal(str(body["valor"]))

        def fn(st: dict[str, Any]) -> dict[str, Any]:
            refusal = self.quote_refusal(st, body, valor)
            if refusal:
                return {"falha": {"tipo": "cotacao_recusada", "motivo": refusal}}
            quote = body["cotacao"]
            lim = self.limite(conta_id, valor, self.now())
            if not lim["dentro_do_limite"]:
                return {"falha": {"tipo": "limite_excedido", "motivo": f"disponível agora {lim['disponivel_agora']}",
                                  "limite": lim}}
            if self.saldo(conta_id) < Decimal(str(quote["total"])):
                return {"falha": {"tipo": "saldo_insuficiente", "motivo": "saldo insuficiente"}}
            comp = {"id": f"PIX-{self.seq(st):06d}", "conta_id": conta_id, "valor": float(valor),
                    "tarifa": quote["tarifa"], "total": quote["total"],
                    "chave_mascarada": self.mask(body["chave"]), "efetivado_em": self.now().isoformat()}
            st["transferencias"].append({"conta_id": conta_id, "valor": float(valor), "em": self.now().isoformat(),
                                         "tarifa": quote["tarifa"], "total": quote["total"], "chave_idempotencia": body["chave_idempotencia"],
                                         "comprovante": comp})
            return {"comprovante_pix": comp}
        return self.write("pix", body["chave_idempotencia"], fn)

    def transferencia(self, chave: str) -> dict[str, Any] | None:
        return next((t["comprovante"] for t in self.state()["transferencias"] if t["chave_idempotencia"] == chave), None)

    def agendar(self, body: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        def fn(st: dict[str, Any]) -> dict[str, Any]:
            ag = {"id": f"AG-{self.seq(st):06d}", "conta_id": body["conta"]["id"], "valor": float(Decimal(str(body["valor"]))),
                  "quando": str(body["quando"]), "chave_mascarada": self.mask(body["chave"])}
            st["agendamentos"].append(ag)
            return {"agendamento": ag}
        return self.write("pix", body["chave_idempotencia"], fn)

    def ajuste(self, body: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        def fn(st: dict[str, Any]) -> dict[str, Any]:
            prazo = str(self.data.get("pix", {}).get("prazo_ajuste_limite", "24h"))
            hours = int(re.sub(r"\D", "", prazo) or 24)
            pedido = {"protocolo": f"LIM-{self.seq(st):05d}", "novo_limite": float(Decimal(str(body["novo_limite"]))),
                      "vale_a_partir_de": (self.now() + timedelta(hours=hours)).isoformat()}
            st["ajustes"].append(pedido)
            return {"pedido_limite": pedido}
        return self.write("pix", body["chave_idempotencia"], fn)

    # -- channel: one-time codes of the strong confirmation, sent to the customer's simulated app ------
    def emitir_codigo(self, body: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        def fn(st: dict[str, Any]) -> dict[str, Any]:
            previous = st["codigos"].get(body["cliente_id"], {}).get("codigo")
            rng = random.SystemRandom()
            code = f"{rng.randrange(1_000_000):06d}"
            while code == previous:
                code = f"{rng.randrange(1_000_000):06d}"
            st["codigos"][body["cliente_id"]] = {
                "codigo": code, "em": self.now().isoformat(), "usado": False, "desafio": body["desafio"],
            }
            return {"envio_codigo": {"canal": "app", "enviado_em": self.now().isoformat()}}
        return self.write("canal", body["chave_idempotencia"], fn)

    def verificar_codigo(self, body: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        def fn(st: dict[str, Any]) -> dict[str, Any]:
            reg = st["codigos"].get(body["cliente_id"])
            motivo = None
            if reg is None:
                motivo = "nenhum código emitido"
            elif reg.get("desafio") != body["desafio"]:
                motivo = "código de outra confirmação"
            elif reg.get("usado"):
                motivo = "código já usado"
            elif self.now() - datetime.fromisoformat(reg["em"]) > CODE_TTL:
                motivo = "código vencido"
            elif str(body.get("codigo", "")).strip() != reg["codigo"]:
                motivo = "código incorreto"
            if motivo:
                return {"verificacao_codigo": {"valido": False, "motivo": motivo}}
            reg["usado"] = True
            return {"verificacao_codigo": {"valido": True}}
        return self.write("canal", body["chave_idempotencia"], fn)

    def ultimo_codigo(self, cliente: str) -> str | None:
        reg = self.state()["codigos"].get(cliente)
        return reg["codigo"] if reg else None

    def busca(self, q: str) -> list[dict[str, Any]]:
        docs = self.data.get("conhecimento", [])
        scored = sorted(((score(q, d["titulo"] + " " + d["texto"]), d) for d in docs), key=lambda x: -x[0])
        return [{"id": d["id"], "titulo": d["titulo"], "trecho": d["texto"].strip()[:600], "autoridade": d["autoridade"],
                 "pontuacao": round(s, 2)} for s, d in scored if s > 0][:5]

    def key_of(self, body: dict[str, Any], header: str | None) -> str:
        return str(body.get("chave") or header or hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest())
