"""Browser adapter (integrations §4): script layer, agent layer, operator layer."""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse

from aopkb.browser import Link, Page, domain_ok
from aopkb.core.ports import ActionRequest, Evidence, Observation

FILTERS: dict[str, Callable[[str], str]] = {
    "slug": lambda s: re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-"),
    "minusculas": str.lower,
    "data_br": lambda s: "/".join(reversed(s[:10].split("-"))) if re.match(r"\d{4}-\d{2}-\d{2}", s) else s,
    "sem_pontuacao": lambda s: re.sub(r"[^0-9A-Za-z]", "", s).upper(),
}

Proposer = Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]


def fill(template: str, values: dict[str, Any]) -> str:
    def rep(m: re.Match[str]) -> str:
        name, _, flt = m.group(1).partition("|")
        v: Any = values
        for part in name.split("."):
            v = v.get(part, "") if isinstance(v, dict) else ""
        v = str(v)
        return FILTERS[flt](v) if flt in FILTERS else v

    return re.sub(r"\{([a-zA-Z_][\w.]*(?:\|\w+)?)\}", rep, template)


def is_access_check(text: str, status: int) -> bool:
    return status == 403 or "Verificação de acesso" in text or "Confirme que você é uma pessoa" in text


def deterministic_proposer(ctx: dict[str, Any]) -> dict[str, Any]:
    """Controlled mode: follows a link that continues to the service; otherwise gives up."""
    for link in ctx["links"]:
        if re.search(r"continuar|prosseguir|seguir", link["texto"], re.I):
            return {"acao": "clicar", "alvo": link["n"], "motivo": "a página de avisos pede para continuar"}
    return {"acao": "desistir", "motivo": "nenhuma ação permitida leva ao objetivo"}


class BrowserPort:
    def __init__(self, *, catalog: Any, page_factory: Callable[[ActionRequest], Awaitable[Page]],
                 base_for: Callable[[str, str], str], secret: Callable[[str, str], dict[str, Any] | None],
                 proposer: Callable[[ActionRequest], Proposer], release: Callable[[Page, bool], Awaitable[None]] | None = None) -> None:
        self.catalog = catalog
        self.page_factory = page_factory
        self.base_for = base_for
        self.secret = secret
        self.proposer = proposer
        self.release = release

    async def invoke(self, request: ActionRequest) -> Observation:
        spec = request.integration
        script = self.catalog.scripts.get(spec.roteiro or "")
        if script is None:
            return Observation("falha", reason=f"roteiro desconhecido: {spec.roteiro}", error_kind="nao_declarado")
        page = await self.page_factory(request)
        obs: Observation | None = None
        try:
            obs = await Run(self, request, script, page).go()
            return obs
        finally:
            if self.release is not None:
                await self.release(page, obs is not None and obs.result == "assistencia")


class Run:
    def __init__(self, port: BrowserPort, req: ActionRequest, script: dict[str, Any], page: Page) -> None:
        self.port = port
        self.req = req
        self.script = script
        self.page = page
        self.resource = port.catalog.resources.get(req.integration.recurso)
        self.values: dict[str, Any] = dict(req.inputs)
        self.values["base"] = port.base_for(req.integration.recurso, req.data_mode)
        self.values["agora"] = datetime.now(UTC).isoformat(timespec="seconds")
        self.values["evidencia"] = {}
        self.evidence: list[Evidence] = []
        self.allowed = list(script.get("dominios_permitidos") or [])
        host = urlparse(self.values["base"]).hostname
        if host and host not in self.allowed:
            self.allowed.append(host)
        self.superseded: list[dict[str, Any]] = []

    # -- recording -----------------------------------------------------------------------
    async def record(self, layer: str, action: str, target: str = "", **extra: Any) -> None:
        shots: list[Evidence] = []
        rec = self.req.recorder
        if rec is not None:
            png = await self.page.screenshot()
            if png:
                shots.append(rec.evidence(png, kind="captura", media_type="image/png", label=f"{action} {target}"[:80]))
            shots.append(rec.evidence((await self.page.text()).encode(), kind="pagina", media_type="text/plain",
                                      label=self.page.url[:120]))
            self.evidence.extend(shots)
            rec.cua_action(layer=layer, action=action, target=target, address=self.page.url, evidence=shots, **extra)

    # -- layers ----------------------------------------------------------------------------
    async def go(self) -> Observation:
        steps = list(self.script.get("passos") or [])
        start = int((self.req.resume_point or {}).get("passo", 0))
        if self.req.resume_point and self.req.resume_point.get("url"):
            await self.page.goto(self.req.resume_point["url"])
            await self.record("operador", "retomar", self.req.resume_point["url"])
        i = start
        while i < len(steps):
            step = steps[i]
            kind, arg = next(iter(step.items()))
            res = await self.do(kind, arg, i)
            if isinstance(res, Observation):
                return res
            i += 1
        out = {}
        for name, tmpl in (self.script.get("saidas") or {}).items():
            out[name] = {k: fill(v, self.values) for k, v in tmpl.items()} if isinstance(tmpl, dict) else fill(tmpl, self.values)
        meta = {"superseded": self.superseded} if self.superseded else {}
        return Observation("ok", output=out, evidence=self.evidence, observed_at=self.values["agora"], meta=meta)

    async def do(self, kind: str, arg: Any, i: int) -> Observation | None:
        if kind == "abrir":
            url = fill(str(arg), self.values)
            if not domain_ok(url, self.allowed):
                return Observation("falha", reason=f"endereço fora dos domínios permitidos: {url}", error_kind="escopo")
            status = await self.page.goto(url)
            await self.record("roteiro", "abrir", url, status=status)
            return await self.after_open(i, url)
        if kind == "conferir":
            wanted = [fill(str(x), self.values) for x in (arg if isinstance(arg, list) else [arg])]
            text = await self.page.text()
            if all(w in text for w in wanted):
                return None
            if is_access_check(text, getattr(self.page, "status", 200)):
                return self.assist("verificacao_de_acesso", i)
            return await self.agent(wanted, i)
        if kind == "ler":
            text = await self.page.text()
            for name, rx in (arg or {}).items():
                m = re.search(rx, text)
                if not m:
                    return Observation("falha", reason=f"não encontrei {name} na página", error_kind="nao_declarado")
                self.values[name] = m.group(1).strip()
            return None
        if kind == "capturar":
            rec = self.req.recorder
            if rec is not None:
                png = await self.page.screenshot()
                content = png or (await self.page.html()).encode()
                ev = rec.evidence(content, kind="captura" if png else "pagina_html",
                                  media_type="image/png" if png else "text/html", label=str(arg))
                txt = rec.evidence((await self.page.text()).encode(), kind="pagina", media_type="text/plain", label=str(arg))
                self.evidence += [ev, txt]
                self.values["evidencia"][str(arg)] = ev.sha256
                rec.cua_action(layer="roteiro", action="capturar", target=str(arg), address=self.page.url, evidence=[ev, txt])
            return None
        if kind == "repetir_por_pagina":
            return await self.paginate(arg, i)
        return Observation("falha", reason=f"passo de roteiro desconhecido: {kind}", error_kind="nao_declarado")

    async def after_open(self, i: int, opened: str) -> Observation | None:
        """Signs in when the page asks for it, then returns to the address the script opened
        (a site may have redirected to its sign-in page)."""
        text = await self.page.text()
        entrada = (self.resource.entrada if self.resource else None) or {}
        if entrada and entrada.get("pagina", "Entre na sua conta") in text:
            secret = self.port.secret(entrada.get("segredo", ""), self.req.integration.domain)
            if not secret:
                await self.record("roteiro", "entrar", "", conta=None, aceito=False, motivo="sem segredo")
                return self.assist("entrada_no_site", i)
            await self.page.fill_and_submit({entrada.get("usuario", "E-mail"): secret.get("conta", ""),
                                             entrada.get("senha", "Senha"): secret.get("valor", "")}, entrada.get("enviar", "Entrar"))
            text = await self.page.text()
            accepted = entrada.get("pagina", "Entre na sua conta") not in text
            await self.record("roteiro", "entrar", "", segredo=entrada.get("segredo"), conta=secret.get("conta"), aceito=accepted)
            if not accepted:
                return self.assist("entrada_no_site", i)
            if self.page.url != opened:
                await self.page.goto(opened)
        return None

    def assist(self, reason: str, i: int) -> Observation:
        return Observation("assistencia", reason=reason, evidence=self.evidence,
                           resume_point={"url": self.page.url, "passo": i})

    async def agent(self, wanted: list[str], i: int) -> Observation | None:
        cfg = self.script.get("agente") or {}
        max_actions = int(cfg.get("max_acoes", 5))
        if max_actions == 0:
            return self.assist("conferencia_falhou", i)
        propose = self.port.proposer(self.req)
        done: list[dict[str, Any]] = []
        self.page.guard(self.allowed)
        try:
            for _ in range(max_actions):
                links = await self.page.links()
                ctx = {"objetivo": self.script.get("objetivo", ""), "motivo": f"a página não mostra: {', '.join(wanted)}",
                       "endereco": self.page.url, "titulo": await self.page.title(), "texto": (await self.page.text())[:4000],
                       "links": [{"n": lk.index, "texto": lk.text, "tipo": lk.kind} for lk in links[:60]],
                       "acoes_anteriores": done, "dominios_permitidos": self.allowed}
                proposal = await propose(ctx)
                act = proposal.get("acao")
                done.append(proposal)
                if act == "desistir":
                    await self.record("agente", "desistir", "", motivo=proposal.get("motivo"))
                    break
                try:
                    if act == "clicar":
                        link = next((lk for lk in links if lk.index == int(proposal.get("alvo", 0))), None)
                        if link is None or link.kind != "link":
                            raise PermissionError("a camada de agente só segue links")
                        await self.page.click(link)
                        await self.record("agente", "clicar", link.text, motivo=proposal.get("motivo"))
                    elif act == "abrir":
                        await self.page.goto(str(proposal.get("alvo")))
                        await self.record("agente", "abrir", str(proposal.get("alvo")), motivo=proposal.get("motivo"))
                    elif act == "voltar":
                        await self.page.back()
                        await self.record("agente", "voltar", "", motivo=proposal.get("motivo"))
                    else:
                        raise PermissionError(f"ação não permitida: {act}")
                except PermissionError as exc:
                    await self.record("agente", "recusada", str(proposal.get("alvo", "")), motivo=str(exc))
                    continue
                text = await self.page.text()
                if is_access_check(text, getattr(self.page, "status", 200)):
                    return self.assist("verificacao_de_acesso", i)
                if all(w in text for w in wanted):
                    self.superseded.append({"passo": i, "feito_em_vez": [d for d in done]})
                    await self.record("agente", "resolvido", "", superseded={"passo": i, "acoes": done})
                    return None
        finally:
            self.page.guard(None)
        return self.assist("conferencia_falhou", i)

    async def paginate(self, arg: dict[str, Any], i: int) -> Observation | None:
        items: list[dict[str, Any]] = []
        pages = 0
        partial = False
        for _ in range(int(arg.get("max", 10))):
            text = await self.page.text()
            if is_access_check(text, getattr(self.page, "status", 200)):
                return self.assist("verificacao_de_acesso", i)
            pages += 1
            for m in re.finditer(arg.get("itens", r"(.+)"), text):
                item = m.groupdict() or {"valor": m.group(1)}
                if not arg.get("manter") or re.search(arg["manter"], str(item)):
                    items.append(item)
            if arg.get("parar_quando") and re.search(arg["parar_quando"], text):
                break
            nxt: Link | None = next((lk for lk in await self.page.links() if re.search(arg.get("proxima", "Próxima"), lk.text)), None)
            if nxt is None:
                break
            await self.page.click(nxt)
        else:
            partial = True
        self.values[arg.get("guardar", "itens")] = items
        self.values["paginas"] = pages
        self.values["parcial"] = partial
        return None
