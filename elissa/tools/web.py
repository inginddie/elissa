"""Web search (DuckDuckGo via ddgs, no API key) and page reading.

Both go through an approval card. Whatever goes out is chosen by the model, and what it read before (an email, a
file, another page) may carry hidden instructions: a search or an address can smuggle your data out in its text
(https://evil.example/?d=…). The card shows the exact query or address, so nothing leaves without your click.
"""
import io
import re
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup

from . import ToolRegistry, msg

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"
PAGE_CHARS = 12000


def web_search(query: str, max_results: int = 6) -> str:
    from ddgs import DDGS
    results = DDGS().text(query, region="co-es", max_results=max(1, min(max_results, 10)))
    if not results:
        return "Sin resultados."
    return "\n\n".join(f"{r.get('title')}\n{r.get('href')}\n{r.get('body')}" for r in results)


def web_url(url: str) -> str:
    """The address as it will be requested: https:// added when missing; only http(s) with a host."""
    url = (url or "").strip()
    if "://" not in url:
        url = "https://" + url
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("Solo abro direcciones web (http o https).")
    return url


def search_preview(query: str, max_results: int = 6) -> dict:
    if not (query or "").strip():
        raise ValueError("La búsqueda está vacía.")
    return {"title": msg("Buscar en internet"), "kind": "action",
            "lines": [msg("Búsqueda: {query}", query=query.strip()),
                      msg("La búsqueda se envía a DuckDuckGo.")]}


def read_preview(url: str) -> dict:
    url = web_url(url)
    return {"title": msg("Leer una página web"), "kind": "action",
            "lines": [msg("Dirección: {url}", url=url),
                      msg("Lo que lea se enviará a tu proveedor de IA para responderte.")]}


def read_webpage(url: str) -> str:
    url = web_url(url)
    r = httpx.get(url, headers={"User-Agent": UA, "Accept-Language": "es-CO,es;q=0.9,en;q=0.5"},
                  follow_redirects=True, timeout=20)
    r.raise_for_status()
    ctype = r.headers.get("content-type", "")
    if "pdf" in ctype:
        from pypdf import PdfReader
        text = "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(r.content)).pages)
    else:
        soup = BeautifulSoup(r.text, "html.parser")
        for tag in soup(["script", "style", "noscript", "nav", "footer", "header", "aside", "form", "svg"]):
            tag.decompose()
        title = soup.title.get_text(strip=True) if soup.title else ""
        main = soup.find("main") or soup.find("article") or soup.body or soup
        text = title + "\n" + main.get_text("\n", strip=True)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text[:PAGE_CHARS] + ("\n…(página recortada)" if len(text) > PAGE_CHARS else "")


def register(reg: ToolRegistry) -> None:
    reg.add("buscar_web", "Busca en internet (noticias, precios, datos actuales). Devuelve títulos, enlaces y "
            "fragmentos; usa leer_pagina para el detalle.", "Buscando en la web…", web_search,
            {"query": {"type": "string"}, "max_results": {"type": "integer"}}, ["query"], preview=search_preview)
    reg.add("leer_pagina", "Descarga una página web (o PDF en línea) y devuelve su texto.", "Leyendo la página…",
            read_webpage, {"url": {"type": "string"}}, ["url"], preview=read_preview)
