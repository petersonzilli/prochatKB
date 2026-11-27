"""The station's browser (integrations §4.1). Imports nothing from the project (R11).

Two drivers share one page interface:
- `ChromeDriver`: the installed Chrome as its own process, with a persistent
  profile and a local debugging port, driven by Playwright over CDP.
- `HttpDriver`: plain HTTP with cookies, for tests and recorded pages.
"""

from __future__ import annotations

import html as htmllib
import json
import os
import re
import socket
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urljoin, urlparse

import httpx

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
_BLOCK = re.compile(r"<\s*/?\s*(p|div|h[1-6]|li|ul|ol|tr|table|br|section|article|header|footer|form|button)[^>]*>", re.I)


def visible_text(html: str) -> str:
    html = re.sub(r"<(script|style|title)[^>]*>.*?</\1>", "", html, flags=re.S | re.I)
    html = _BLOCK.sub("\n", html)
    text = htmllib.unescape(re.sub(r"<[^>]+>", "", html))
    return "\n".join(ln for ln in (re.sub(r"[ \t]+", " ", x).strip() for x in text.split("\n")) if ln)


@dataclass
class Link:
    index: int
    text: str
    href: str
    kind: str = "link"  # link | button


class Page(Protocol):
    url: str

    async def goto(self, url: str) -> int: ...

    async def text(self) -> str: ...

    async def title(self) -> str: ...

    async def links(self) -> list[Link]: ...

    async def click(self, link: Link) -> int: ...

    async def back(self) -> None: ...

    async def screenshot(self) -> bytes | None: ...

    async def html(self) -> str: ...

    async def fill_and_submit(self, fields: dict[str, str], submit: str) -> int: ...

    def guard(self, allowed_domains: list[str] | None) -> None: ...


def domain_ok(url: str, allowed: list[str] | None) -> bool:
    if not allowed:
        return True
    host = urlparse(url).hostname or ""
    return any(host == d or host.endswith("." + d) for d in allowed)


class HttpPage:
    """A page over plain HTTP: enough for scripts, sign-in forms and simple links."""

    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self.client = client or httpx.AsyncClient(follow_redirects=True, timeout=30)
        self.url = ""
        self._html = ""
        self._title = ""
        self.status = 0
        self.history: list[str] = []
        self.allowed: list[str] | None = None

    def guard(self, allowed_domains: list[str] | None) -> None:
        self.allowed = allowed_domains

    def _load(self, r: httpx.Response) -> int:
        self.url = str(r.url)
        self._html = r.text
        m = re.search(r"<title>(.*?)</title>", self._html, re.S | re.I)
        self._title = htmllib.unescape(m.group(1).strip()) if m else ""
        self.status = r.status_code
        return r.status_code

    async def goto(self, url: str) -> int:
        if self.allowed is not None and not domain_ok(url, self.allowed):
            raise PermissionError(f"navegação fora dos domínios permitidos: {url}")
        if self.url:
            self.history.append(self.url)
        return self._load(await self.client.get(url))

    async def text(self) -> str:
        return visible_text(self._html)

    async def title(self) -> str:
        return self._title

    async def html(self) -> str:
        return self._html

    async def links(self) -> list[Link]:
        out = []
        for m in re.finditer(r"<a\s[^>]*href=['\"]([^'\"]+)['\"][^>]*>(.*?)</a>", self._html, re.S | re.I):
            out.append(Link(len(out) + 1, visible_text(m.group(2)), urljoin(self.url, htmllib.unescape(m.group(1)))))
        for m in re.finditer(r"<form[^>]*action=['\"]([^'\"]*)['\"][^>]*>.*?<button[^>]*>(.*?)</button>", self._html, re.S | re.I):
            out.append(Link(len(out) + 1, visible_text(m.group(2)), urljoin(self.url, htmllib.unescape(m.group(1))), "button"))
        return out

    async def click(self, link: Link) -> int:
        if link.kind == "button":
            if self.allowed is not None:
                raise PermissionError("a camada de agente não envia formulários")
            self.history.append(self.url)
            return self._load(await self.client.post(link.href))
        return await self.goto(link.href)

    async def back(self) -> None:
        if self.history:
            url = self.history.pop()
            self._load(await self.client.get(url))

    async def screenshot(self) -> bytes | None:
        return None

    async def fill_and_submit(self, fields: dict[str, str], submit: str) -> int:
        m = re.search(r"<form[^>]*action=['\"]([^'\"]*)['\"]", self._html, re.I)
        action = urljoin(self.url, m.group(1)) if m else self.url
        data = {}
        for label, value in fields.items():
            lm = re.search(rf"{re.escape(label)}.*?name=['\"]([^'\"]+)['\"]", self._html, re.S | re.I)
            data[lm.group(1) if lm else label] = value
        nm = re.search(r"name=['\"]proximo['\"][^>]*value=['\"]([^'\"]*)['\"]", self._html)
        if nm:
            data["proximo"] = nm.group(1)
        return self._load(await self.client.post(action, data=data))


class ChromeDriver:
    """The station's Chrome: launched once with a persistent profile; Playwright connects over CDP."""

    def __init__(self, profile: Path, state_file: Path) -> None:
        self.profile = profile
        self.state_file = state_file
        self._pw: Any = None
        self._browser: Any = None

    def running(self) -> dict[str, Any] | None:
        if not self.state_file.exists():
            return None
        info = json.loads(self.state_file.read_text())
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", int(info["porta"]))) == 0:
                return info
        return None

    def launch(self) -> dict[str, Any]:
        info = self.running()
        if info:
            return info
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = int(s.getsockname()[1])
        self.profile.mkdir(parents=True, exist_ok=True)
        argv = [CHROME, f"--remote-debugging-port={port}", f"--user-data-dir={self.profile}", "--no-first-run",
                "--no-default-browser-check", "about:blank"]
        if os.environ.get("AOPKB_NAVEGADOR_SEM_JANELA") == "1":
            argv.insert(1, "--headless=new")
        proc = subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        info = {"pid": proc.pid, "porta": port}
        self.state_file.write_text(json.dumps(info))
        for _ in range(100):
            if self.running():
                return info
            time.sleep(0.1)
        raise RuntimeError("o Chrome da estação não subiu")

    async def page(self) -> Page:
        info = self.launch()
        from playwright.async_api import async_playwright

        self._pw = await async_playwright().start()
        self._browser = await self._pw.chromium.connect_over_cdp(f"http://127.0.0.1:{info['porta']}")
        ctx = self._browser.contexts[0] if self._browser.contexts else await self._browser.new_context()
        pg = await ctx.new_page()  # one tab per action: parallel items never share a page
        return ChromePage(pg)

    async def close(self) -> None:
        if self._browser is not None:
            await self._browser.close()  # disconnects; the Chrome process stays for the operator
        if self._pw is not None:
            await self._pw.stop()

    def stop(self) -> None:
        info = self.running()
        if info:
            try:
                os.kill(int(info["pid"]), 15)
            except ProcessLookupError:
                pass
        self.state_file.unlink(missing_ok=True)


class ChromePage:
    def __init__(self, page: Any) -> None:
        self.p = page
        self.allowed: list[str] | None = None
        self._routed = False

    @property
    def url(self) -> str:
        return str(self.p.url)

    def guard(self, allowed_domains: list[str] | None) -> None:
        self.allowed = allowed_domains

    async def _route(self) -> None:
        if self._routed:
            return
        self._routed = True

        async def handler(route: Any) -> None:
            req = route.request
            if self.allowed is not None and (req.method != "GET" or not domain_ok(req.url, self.allowed)):
                await route.abort()
            else:
                await route.continue_()

        await self.p.route("**/*", handler)

    async def goto(self, url: str) -> int:
        await self._route()
        if self.allowed is not None and not domain_ok(url, self.allowed):
            raise PermissionError(f"navegação fora dos domínios permitidos: {url}")
        resp = await self.p.goto(url, wait_until="domcontentloaded")
        return int(resp.status) if resp else 0

    async def text(self) -> str:
        return str(await self.p.inner_text("body"))

    async def title(self) -> str:
        return str(await self.p.title())

    async def html(self) -> str:
        return str(await self.p.content())

    async def links(self) -> list[Link]:
        items = await self.p.eval_on_selector_all(
            "a, button", "els => els.filter(e => e.offsetParent !== null).slice(0, 60)"
                         ".map(e => [e.tagName, e.innerText.trim(), e.href || ''])")
        return [Link(i + 1, t, h, "button" if tag == "BUTTON" else "link") for i, (tag, t, h) in enumerate(items)]

    async def click(self, link: Link) -> int:
        loc = self.p.locator("a, button").filter(has_text=link.text).first
        async with self.p.expect_navigation(wait_until="domcontentloaded", timeout=15000):
            await loc.click()
        return 200

    async def back(self) -> None:
        await self.p.go_back()

    async def close(self) -> None:
        await self.p.close()

    async def screenshot(self) -> bytes | None:
        return bytes(await self.p.screenshot(full_page=True))

    async def fill_and_submit(self, fields: dict[str, str], submit: str) -> int:
        for label, value in fields.items():
            await self.p.get_by_label(label).fill(value)
        async with self.p.expect_navigation(wait_until="domcontentloaded", timeout=15000):
            await self.p.get_by_role("button", name=submit).click()
        return 200
