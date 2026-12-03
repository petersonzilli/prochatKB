"""Controlled mode: fixtures served by the gateway in the same formats as the live
systems, with failure switches. Data come from `controlado/dados.yaml`, copied
from the seed. Writes keep state in `controlado/estado.json`, keyed by the
idempotency key."""

from __future__ import annotations

import hashlib
import json
import re
import threading
import unicodedata
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml

from .common import Reply, fail, ok


def norm_text(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
    text = text.replace("th", "t")
    return re.sub(r"[^a-z0-9 ]", " ", text).strip()


def cnpj_plain(text: str) -> str:
    return re.sub(r"[^0-9A-Za-z]", "", text or "").upper()


def name_score(a: str, b: str) -> float:
    ta, tb = set(norm_text(a).split()), set(norm_text(b).split())
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / max(len(ta), len(tb))


def masked_cnpj(c: str) -> str:
    c = cnpj_plain(c)
    return f"{c[:2]}.{c[2:5]}.{c[5:8]}/{c[8:12]}-{c[12:]}" if len(c) == 14 else c


def statement_period(now: datetime, months: int) -> dict[str, Any]:
    """The last `months` months by the bank's clock, counting the current one: from the first day of the oldest
    month to today."""
    months = max(1, min(int(months), 24))
    y, m = now.year, now.month
    keys = []
    for _ in range(months):
        keys.append(f"{y:04d}-{m:02d}")
        y, m = (y - 1, 12) if m == 1 else (y, m - 1)
    keys.reverse()
    return {"de": f"{keys[0]}-01", "ate": now.date().isoformat(), "meses": keys}


def month_postings(postings: list[dict[str, Any]], mes: str, now: datetime, merchant: str, instrument: str) -> dict[str, Any]:
    """One month of the statement up to today, filtered by merchant and by instrument (`todos` keeps every one)."""
    today = now.date().isoformat()
    out = [dict(p) for p in postings if str(p["data"]).startswith(mes) and str(p["data"]) <= today
           and norm_text(p["estabelecimento"]) == norm_text(merchant)
           and (instrument == "todos" or p["instrumento"] == instrument)]
    return {"mes": mes, "lancamentos": sorted(out, key=lambda p: str(p["data"]))}


class Controlado:
    """The controlled backend: one instance per gateway process."""

    def __init__(self, folder: Path, manual_dir: Path) -> None:
        self.folder = folder
        self.manual_dir = manual_dir
        self.lock = threading.RLock()
        self._data: dict[str, Any] = {}
        self._mtime = -1.0
        self.state_path = folder / "estado.json"

    @property
    def data(self) -> dict[str, Any]:
        path = self.folder / "dados.yaml"
        mtime = path.stat().st_mtime if path.exists() else 0.0
        if mtime != self._mtime:
            self._data = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
            self._mtime = mtime
        return self._data

    # -- state ------------------------------------------------------------------------
    def state(self) -> dict[str, Any]:
        if self.state_path.exists():
            return json.loads(self.state_path.read_text(encoding="utf-8"))
        return {"escritas": {}, "saidas": [], "transferencias": [], "falhas": {}, "seq": 0}

    def save(self, st: dict[str, Any]) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(st, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        tmp.replace(self.state_path)

    def switches(self) -> dict[str, bool]:
        return self.state().get("falhas", {})

    def set_switch(self, name: str, on: bool) -> None:
        with self.lock:
            st = self.state()
            if name in ("cotacao:muda", "cotacao:expira") and bool(st["falhas"].get(name)) != on:
                st["cotacoes"] = {}
            st.setdefault("falhas", {})[name] = on
            if not on:
                st["falhas"].pop(name, None)
            self.save(st)

    def now(self) -> datetime:
        """The controlled clock: set by `aopkb controlado relogio`, otherwise the data's fixed time."""
        return datetime.fromisoformat(self.state().get("relogio") or self.data.get("relogio", "2026-11-30T10:00:00-03:00"))

    # -- entry -------------------------------------------------------------------------
    def handle(self, integration: str, resource: str, writes: bool, inputs: dict[str, Any], key: str) -> Reply:
        switches = self.switches()
        if switches.get(f"permissao:{resource}"):
            return Reply("falha", reason=f"o usuário de serviço não tem permissão em {resource}", error_kind="permissao")
        cnpj = inputs.get("cnpj")
        if switches.get(f"contrato:{integration}") or (cnpj and switches.get(f"contrato:{integration}:{cnpj}")):
            return fail("contrato", "A consulta controlada devolveu um resultado fora do contrato.")
        lost_pix = switches.get("resposta:pix.efetivar") and integration in {
            "pix.efetivar", "pix.consultar_transferencia",
        }
        if switches.get(resource) or lost_pix:
            if writes:
                # accepts the write and drops the response: exercises uncertain results
                with self.lock:
                    self._write(integration, inputs, key)
            return Reply("indisponivel", status=503, reason=f"recurso {resource} com falha ligada")
        handler = getattr(self, "h_" + integration.replace(".", "__"), None)
        if handler is None:
            return Reply("indisponivel", status=404, reason=f"sem dado controlado para {integration}")
        if writes:
            with self.lock:
                return self._write(integration, inputs, key)
        return handler(inputs, key)

    def _write(self, integration: str, inputs: dict[str, Any], key: str) -> Reply:
        st = self.state()
        done = st["escritas"].get(key)
        if done is not None:
            return Reply(**done)
        handler = getattr(self, "h_" + integration.replace(".", "__"))
        reply = handler(inputs, key, st)
        if reply.kind in ("ok", "falha"):
            st["escritas"][key] = reply.to_obj()
        self.save(st)
        return reply

    def next_seq(self, st: dict[str, Any]) -> int:
        st["seq"] = int(st.get("seq", 0)) + 1
        return st["seq"]

    # -- Cadastros -------------------------------------------------------------------------
    def empresa(self, cnpj: str) -> dict[str, Any] | None:
        c = cnpj_plain(cnpj)
        for e in self.data.get("empresas", []):
            if e["cnpj"] == c:
                return e
        return None

    def ficha(self, e: dict[str, Any] | None) -> dict[str, Any]:
        if e is None:
            return {"encontrado": False}
        return {"encontrado": True, "cnpj": e["cnpj"], "razao_social": e["razao_social"],
                "natureza_juridica": e["natureza_juridica"], "natureza_descricao": e["natureza_descricao"],
                "situacao": e["situacao"], "data_abertura": e["data_abertura"], "municipio": e.get("municipio"),
                "uf": e.get("uf"), "quadro_societario": [dict(s) for s in e.get("socios", [])]}

    def h_cadastros__listar_solicitacoes(self, inputs: dict[str, Any], key: str) -> Reply:
        day = str(inputs["data"])
        sols = [dict(s, data=day) for s in (self.data.get("solicitacoes", {}) or {}).get(day, [])]
        return ok({"solicitacoes": sols})

    def h_cadastros__registrar_cliente_pj(self, inputs: dict[str, Any], key: str, st: dict[str, Any] | None = None) -> Reply:
        assert st is not None
        n = self.next_seq(st)
        cli = inputs["cliente"]
        registro = {"codigo_cliente": f"PJ-{n:05d}", "cnpj": cli["cnpj"], "checklist": inputs["checklist"],
                    "registrado_em": self.now().isoformat()}
        st.setdefault("clientes", []).append(registro)
        return ok({"registro": registro})

    def h_cadastros__consultar_sql_leitura(self, inputs: dict[str, Any], key: str) -> Reply:
        consulta = inputs.get("consulta", "")
        params = inputs.get("parametros") or {}
        st = self.state()
        if consulta == "clientes_por_cnpj":
            rows = [c for c in st.get("clientes", []) if c["cnpj"] == cnpj_plain(params.get("cnpj", ""))]
            return ok({"linhas": rows})
        if consulta == "solicitacoes_por_cnpj":
            rows = [dict(s, data=d) for d, ss in (self.data.get("solicitacoes") or {}).items() for s in ss
                    if cnpj_plain(s["cnpj_informado"]) == cnpj_plain(params.get("cnpj", ""))]
            return ok({"linhas": rows})
        return fail("consulta_desconhecida", f"consulta nomeada desconhecida: {consulta}")

    def h_receita__consultar_cnpj(self, inputs: dict[str, Any], key: str) -> Reply:
        return ok({"ficha": self.ficha(self.empresa(inputs["cnpj"]))}, origin=f"/controlado/cnpjota/{cnpj_plain(inputs['cnpj'])}")

    h_receita__consultar_cnpj_contingencia = h_receita__consultar_cnpj

    def h_receita__pesquisar_cnpj(self, inputs: dict[str, Any], key: str) -> Reply:
        termo = cnpj_plain(inputs["termo"])
        found = [self.ficha(e) for e in self.data.get("empresas", []) if termo and termo in e["cnpj"]]
        return ok({"fichas": found}, origin=f"/controlado/cnpjota/pesquisar?termo={termo}")

    def h_listas__triar(self, inputs: dict[str, Any], key: str) -> Reply:
        found = []
        for entry in self.data.get("listas", []):
            if cnpj_plain(entry.get("documento", "")) == cnpj_plain(inputs["cnpj"]):
                found.append({"lista": entry["lista"], "entrada": entry["entrada"], "nome": entry["nome"], "alvo": "empresa",
                              "pontuacao": 1.0})
            for socio in inputs.get("quadro") or []:
                score = name_score(socio["nome"], entry["nome"])
                if score >= 0.6:
                    found.append({"lista": entry["lista"], "entrada": entry["entrada"], "nome": socio["nome"], "alvo": "socio",
                                  "pontuacao": round(score, 2)})
        return ok({"ocorrencias": found})

    def h_gerentes__localizar_responsavel(self, inputs: dict[str, Any], key: str) -> Reply:
        c = cnpj_plain(inputs["cnpj"])
        ger = next((g for g in self.data.get("gerentes", []) if g["cnpj"] == c), None) or next(
            (g for g in self.data.get("gerentes", []) if g["cnpj"] == "*"), None)
        if ger is None:
            return fail("nao_encontrado", "gerente não encontrado")
        return ok({"gerente": {k: ger[k] for k in ("matricula", "nome", "caixa_interna")}})

    def h_comunicacao__enviar_documento_interno(self, inputs: dict[str, Any], key: str, st: dict[str, Any] | None = None) -> Reply:
        assert st is not None
        dest = str(inputs["destinatario"])
        if not dest.endswith("@banco.interno"):
            return fail("destinatario_externo", f"o canal interno recusa endereços externos: {dest}")
        n = self.next_seq(st)
        msg = {"mensagem_id": f"MSG-{n:05d}", "destinatario": dest, "entregue": True}
        st["saidas"].append({**msg, "assunto": inputs.get("assunto"), "tipo": "documento"})
        return ok({"envio": msg})

    def h_comunicacao__notificar_gerente(self, inputs: dict[str, Any], key: str, st: dict[str, Any] | None = None) -> Reply:
        assert st is not None
        n = self.next_seq(st)
        sol = inputs["solicitacao"]
        msg = {"mensagem_id": f"MSG-{n:05d}", "entregue": True}
        st["saidas"].append({**msg, "destinatario": f"{sol.get('gerente_comercial')}@banco.interno", "tipo": "aviso",
                             "parecer": inputs.get("parecer")})
        return ok({"aviso": msg})

    def h_manual__entregar_caso(self, inputs: dict[str, Any], key: str, st: dict[str, Any] | None = None) -> Reply:
        protocolo = "MAN-" + hashlib.sha256(key.encode()).hexdigest()[:8].upper()
        self.manual_dir.mkdir(parents=True, exist_ok=True)
        pkg = {"protocolo": protocolo, "chave": key, "motivo": inputs.get("motivo"), "caso": inputs.get("caso"),
               "evidencias": inputs.get("evidencias"), "entregue_em": self.now().isoformat()}
        (self.manual_dir / f"{protocolo}.json").write_text(json.dumps(pkg, ensure_ascii=False, indent=2, default=str),
                                                          encoding="utf-8")
        return ok({"protocolo": {"protocolo": protocolo, "destino": "cadastro manual", "entregue_em": self.now().isoformat()}})

    # -- Transacional --------------------------------------------------------------------------
    def h_operacoes__consultar_operacao(self, inputs: dict[str, Any], key: str) -> Reply:
        op = next((o for o in self.data.get("operacoes", []) if o["numero"] == inputs["numero"]), None)
        if op is None:
            return fail("nao_encontrado", f"operação não encontrada: {inputs['numero']}")
        return ok({"operacao": dict(op)})

    # -- Contas, DICT e Pix ------------------------------------------------------------------------
    def cliente(self, cid: str) -> dict[str, Any] | None:
        return next((c for c in self.data.get("clientes", []) if c["id"] == cid), None)

    def conta(self, conta_id: str) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        for c in self.data.get("clientes", []):
            for k in c.get("contas", []):
                if k["id"] == conta_id:
                    return c, k
        return None, None

    def conta_obj(self, cli: dict[str, Any], k: dict[str, Any]) -> dict[str, Any]:
        return {"id": k["id"], "cliente_id": cli["id"], "tipo": k["tipo"], "final": k["final"], "apelido": k["apelido"]}

    def saldo(self, conta_id: str) -> Decimal:
        _, k = self.conta(conta_id)
        base = Decimal(str(k["saldo"])) if k else Decimal(0)
        for t in self.state().get("transferencias", []):
            if t["conta_id"] == conta_id and t["tipo"] == "pix":
                base -= Decimal(str(t.get("total", t["valor"])))
        return base

    def h_contas__listar_contas(self, inputs: dict[str, Any], key: str) -> Reply:
        cli = self.cliente(inputs["cliente_id"])
        if cli is None:
            return fail("nao_encontrado", "cliente não encontrado")
        return ok({"contas": [self.conta_obj(cli, k) for k in cli.get("contas", [])]})

    def h_contas__consultar_saldo(self, inputs: dict[str, Any], key: str) -> Reply:
        conta_id = inputs["conta"]["id"]
        return ok({"saldo": {"conta_id": conta_id, "disponivel": float(self.saldo(conta_id)),
                             "observado_em": self.now().isoformat()}}, observed_at=self.now().isoformat())

    def h_contas__definir_periodo_extrato(self, inputs: dict[str, Any], key: str) -> Reply:
        return ok({"periodo_extrato": statement_period(self.now(), int(inputs["ultimos_meses"]))},
                  observed_at=self.now().isoformat())

    def charges(self, customer: str, merchant: str, start: str, end: str) -> dict[str, Any]:
        start = max(start, "2026-01-01")
        end = min(end, self.now().date().isoformat())
        postings = (self.data.get("extrato") or {}).get(customer, [])
        charges = [dict(posting) for posting in postings if posting.get("id")
                   and start <= str(posting["data"]) <= end
                   and norm_text(posting["estabelecimento"]) == norm_text(merchant)]
        charges.sort(key=lambda item: item["data"])
        return {"de": start, "ate": end, "cobrancas": charges, "quantidade": len(charges),
                 "primeira": charges[0]["data"] if charges else None}

    def h_contas__buscar_cobrancas(self, inputs: dict[str, Any], key: str) -> Reply:
        result = self.charges(inputs["cliente_id"], inputs["estabelecimento"], inputs["de"], inputs["ate"])
        return ok({"janela": result}, observed_at=self.now().isoformat())

    def h_contas__listar_lancamentos(self, inputs: dict[str, Any], key: str) -> Reply:
        mes = str(inputs["mes"])
        if self.switches().get(f"extrato:{mes}"):      # one month of the statement fails (CNV-17: what was obtained)
            return Reply("indisponivel", status=503, reason=f"extrato de {mes} indisponível")
        postings = (self.data.get("extrato") or {}).get(inputs["cliente_id"]) or []
        return ok({"lote_mes": month_postings(postings, mes, self.now(), inputs["estabelecimento"], inputs["instrumento"])})

    def h_contatos__buscar_destinatarios(self, inputs: dict[str, Any], key: str) -> Reply:
        cli = self.cliente(inputs["cliente_id"])
        termo = norm_text(inputs["termo"])
        found = []
        for c in (cli or {}).get("contatos", []):
            nome = norm_text(c["nome_exibicao"])
            if termo and (termo in nome or any(t in nome.split() for t in termo.split()) or termo == norm_text(c["chave"])):
                found.append(dict(c))
        exact = [c for c in found if norm_text(c["nome_exibicao"]) == termo or norm_text(c["chave"]) == termo]
        return ok({"candidatos": exact or found})

    def periodo(self, when: datetime) -> tuple[str, Decimal, datetime, datetime]:
        cfg = self.data.get("pix", {})
        local = when
        h_ini = int(str(cfg.get("noturno_de", "20:00")).split(":")[0])
        h_fim = int(str(cfg.get("noturno_ate", "06:00")).split(":")[0])
        day = local.replace(hour=0, minute=0, second=0, microsecond=0)
        if local.hour >= h_ini:
            start, end = day.replace(hour=h_ini), day.replace(hour=h_fim) + timedelta(days=1)
            return "noturno", Decimal(str(cfg.get("limite_noturno", 1000))), start, end
        if local.hour < h_fim:
            start, end = day.replace(hour=h_ini) - timedelta(days=1), day.replace(hour=h_fim)
            return "noturno", Decimal(str(cfg.get("limite_noturno", 1000))), start, end
        start, end = day.replace(hour=h_fim), day.replace(hour=h_ini)
        return "diurno", Decimal(str(cfg.get("limite_diurno", 5000))), start, end

    def limite(self, conta_id: str, valor: Decimal, when: datetime) -> dict[str, Any]:
        periodo, lim, start, end = self.periodo(when)
        used = Decimal(0)
        for t in self.state().get("transferencias", []):
            at = datetime.fromisoformat(t["em"])
            if t["conta_id"] == conta_id and start <= at < end:
                used += Decimal(str(t["valor"]))
        disponivel = max(Decimal(0), lim - used)
        return {"dentro_do_limite": valor <= disponivel, "periodo": periodo, "limite_periodo": float(lim),
                "disponivel_agora": float(disponivel), "proximo_periodo_inicio": end.isoformat()}

    def h_pix__consultar_limite(self, inputs: dict[str, Any], key: str) -> Reply:
        return ok({"limite": self.limite(inputs["conta"]["id"], Decimal(str(inputs["valor"])), self.now())},
                  observed_at=self.now().isoformat())

    def h_pix__consultar_limite_agendado(self, inputs: dict[str, Any], key: str) -> Reply:
        when = datetime.fromisoformat(str(inputs["quando"]))
        return ok({"limite_agendado": self.limite(inputs["conta"]["id"], Decimal(str(inputs["valor"])), when)},
                  observed_at=self.now().isoformat())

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
            quote = {"id": f"COT-{self.next_seq(st):06d}", "conta_id": account, "chave": pix_key,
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

    def h_pix__cotar(self, inputs: dict[str, Any], key: str) -> Reply:
        return ok({"cotacao_pix": self.quote(inputs)}, observed_at=self.now().isoformat())

    def h_pix__efetivar(self, inputs: dict[str, Any], key: str, st: dict[str, Any] | None = None) -> Reply:
        assert st is not None
        conta_id = inputs["conta"]["id"]
        valor = Decimal(str(inputs["valor"]))
        refusal = self.quote_refusal(st, inputs, valor)
        if refusal:
            return fail("cotacao_recusada", refusal)
        quote = inputs["cotacao"]
        lim = self.limite(conta_id, valor, self.now())
        if not lim["dentro_do_limite"]:
            return fail("limite_excedido", f"acima do limite em vigor; disponível agora {lim['disponivel_agora']}")
        if self.saldo(conta_id) < Decimal(str(quote["total"])):
            return fail("saldo_insuficiente", "saldo insuficiente")
        n = self.next_seq(st)
        comp = {"id": f"PIX-{n:06d}", "conta_id": conta_id, "valor": float(valor), "chave_mascarada": self.mask(inputs["chave"]),
                "tarifa": quote["tarifa"], "total": quote["total"], "efetivado_em": self.now().isoformat()}
        st["transferencias"].append({"tipo": "pix", "conta_id": conta_id, "valor": float(valor), "em": self.now().isoformat(),
                                     "tarifa": quote["tarifa"], "total": quote["total"],
                                     "chave_idempotencia": key, "comprovante": comp})
        return ok({"comprovante_pix": comp})

    def h_pix__consultar_transferencia(self, inputs: dict[str, Any], key: str) -> Reply:
        for t in self.state().get("transferencias", []):
            if t.get("chave_idempotencia") == inputs["chave_idempotencia"]:
                return ok({"comprovante_pix": t["comprovante"]})
        return ok({"comprovante_pix": None})

    # -- channel: strong-confirmation codes (fixed per sequence, so tests and scripts can read them) --------
    def h_canal__emitir_codigo(self, inputs: dict[str, Any], key: str, st: dict[str, Any] | None = None) -> Reply:
        assert st is not None
        n = self.next_seq(st)
        code = f"{(n * 7919 + 104729) % 1000000:06d}"
        st.setdefault("codigos", {})[inputs["cliente_id"]] = {"codigo": code, "usado": False, "desafio": inputs["desafio"]}
        return ok({"envio_codigo": {"canal": "app", "enviado_em": self.now().isoformat()}})

    def h_canal__verificar_codigo(self, inputs: dict[str, Any], key: str, st: dict[str, Any] | None = None) -> Reply:
        assert st is not None
        reg = st.setdefault("codigos", {}).get(inputs["cliente_id"])
        if reg is not None and reg.get("desafio") != inputs["desafio"]:
            return ok({"verificacao_codigo": {"valido": False, "motivo": "código de outra confirmação"}})
        if reg is None or reg.get("usado") or str(inputs.get("codigo", "")).strip() != reg["codigo"]:
            motivo = "nenhum código emitido" if reg is None else ("código já usado" if reg.get("usado") else "código incorreto")
            return ok({"verificacao_codigo": {"valido": False, "motivo": motivo}})
        reg["usado"] = True
        return ok({"verificacao_codigo": {"valido": True}})

    def last_code(self, cliente: str) -> str | None:
        reg = self.state().get("codigos", {}).get(cliente)
        return reg["codigo"] if reg else None

    def set_clock(self, iso: str | None) -> None:
        with self.lock:
            st = self.state()
            st["relogio"] = iso
            self.save(st)

    def h_pix__agendar(self, inputs: dict[str, Any], key: str, st: dict[str, Any] | None = None) -> Reply:
        assert st is not None
        n = self.next_seq(st)
        ag = {"id": f"AG-{n:06d}", "conta_id": inputs["conta"]["id"], "valor": float(Decimal(str(inputs["valor"]))),
              "quando": str(inputs["quando"]), "chave_mascarada": self.mask(inputs["chave"])}
        st.setdefault("agendamentos", []).append(ag)
        return ok({"agendamento": ag})

    def h_pix__solicitar_ajuste_limite(self, inputs: dict[str, Any], key: str, st: dict[str, Any] | None = None) -> Reply:
        assert st is not None
        n = self.next_seq(st)
        vale = self.now() + timedelta(hours=24)
        pedido = {"protocolo": f"LIM-{n:05d}", "novo_limite": float(Decimal(str(inputs["novo_limite"]))),
                  "vale_a_partir_de": vale.isoformat()}
        st.setdefault("ajustes", []).append(pedido)
        return ok({"pedido_limite": pedido})

    @staticmethod
    def mask(chave: str) -> str:
        if "@" in chave:
            user, dom = chave.split("@", 1)
            return f"{user[:2]}***@{dom}"
        return chave[:4] + "****" + chave[-4:]

    def outbox(self) -> list[dict[str, Any]]:
        return self.state().get("saidas", [])

    def reset_now(self) -> str:
        return datetime.now(UTC).isoformat()
