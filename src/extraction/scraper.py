"""
Scraper de precios para ecommerces deportivos (cualquier plataforma).

Estrategia por tienda (se detecta sola y se cachea):
  0. Detecta la plataforma por huellas en el HTML de la home
  1. VTEX     -> API de catálogo / Intelligent Search (sin navegador)
  1b. SFCC    -> Salesforce Commerce Cloud: Search-UpdateGrid (sin navegador)
  2. Shopify  -> /products.json (rápido, sin navegador)
  2b. Tienda Nube -> /search/?q= + data-variants (sin navegador)
  2c. Magento  -> GraphQL o /catalogsearch/result/ (sin navegador)
  3. Genérico -> navegador real (Playwright) + JSON-LD / meta tags / selectores CSS
                 Sirve para Tienda Nube, WooCommerce, Magento, sitios custom, etc.

Uso:
  python scraper.py                      # usa stores.yaml
  python scraper.py --max 100 --headful  # ver el navegador mientras scrapea
"""

import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor
import logging
import os
import tempfile
import unicodedata
from uuid import uuid4
from zoneinfo import ZoneInfo
import json
import re
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import quote_plus, urljoin, urlparse

import requests
import yaml
from bs4 import BeautifulSoup

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
HEADERS = {"User-Agent": UA, "Accept-Language": "es-AR,es;q=0.9",
           "Accept": "application/json, text/html;q=0.9, */*;q=0.8"}

PRODUCT_LINK_PATTERNS = [
    r"/p/?$", r"/products?/", r"/productos?/", r"/prod/", r"/prods/[^/?]+", r"/item/", r"-p\d+", r"/dp/", r"\.html$",
]


# ----------------------------------------------------------------- utilidades
def pagina_fallida(primera: bool):
    if primera:
        return None  # Permitir la estrategia alternativa del conector.
    raise RuntimeError("Paginación interrumpida, extracción incompleta")


def fetch_cap(max_items):
    """Cuántos productos bajar como máximo por consulta. 0 = sin límite (tope de seguridad 5000)."""
    return max_items or 5000


def parse_price(v):
    """Convierte '$ 189.999,00', '189999.00', 189999 -> 189999.0"""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = re.sub(r"[^\d,\.]", "", str(v))
    if not s:
        return None
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        parts = s.split(",")
        s = s.replace(",", ".") if len(parts) == 2 and len(parts[-1]) <= 2 else s.replace(",", "")
    elif "." in s:
        parts = s.split(".")
        if len(parts) > 2 or len(parts[-1]) == 3:
            s = s.replace(".", "")
    try:
        return float(s)
    except ValueError:
        return None


def product(nombre, marca, precio, precio_lista, disponible, url, raw=None):
    return {
        "nombre": nombre,
        "marca": marca if isinstance(marca, str) else None,
        "precio_raw": precio,            # tal cual lo devolvió la tienda
        "precio_lista_raw": precio_lista,
        "disponible": disponible,
        "url": url,
        "raw": raw,                      # payload original completo (dict / html)
    }


# ----------------------------------------------------------------------- VTEX
def _vtex_to_product(p, base):
    best = None
    for item in p.get("items", []):
        for seller in item.get("sellers", []):
            o = seller.get("commertialOffer") or {}
            if not o.get("Price"):
                continue
            cand = (o.get("AvailableQuantity", 0) > 0, -o["Price"], o)
            if best is None or cand[:2] > best[:2]:
                best = cand
    o = best[2] if best else {}
    link = p.get("link") or f"/{p.get('linkText', '')}/p"
    return product(
        p.get("productName"), p.get("brand"), o.get("Price"), o.get("ListPrice"),
        (o.get("AvailableQuantity", 0) > 0) if o else None,
        urljoin(base + "/", link), raw=p,
    )


def _vtex_legacy(session, base, query, max_items):
    """API de catálogo clásica de VTEX."""
    out, step = [], 50
    for start in range(0, min(fetch_cap(max_items), 2500), step):
        url = (f"{base}/api/catalog_system/pub/products/search"
               f"?ft={quote_plus(query)}&_from={start}&_to={start + step - 1}")
        r = session.get(url, timeout=20)
        if r.status_code not in (200, 206):
            if start == 0:
                logging.warning(f"    · VTEX catálogo: HTTP {r.status_code}")
            else:
                logging.warning(f"    ! VTEX catálogo cortó en el producto {start}: HTTP {r.status_code} (resultado incompleto)")
            return pagina_fallida(start == 0)
        try:
            data = r.json()
        except ValueError:
            return pagina_fallida(start == 0)
        if not isinstance(data, list):
            return pagina_fallida(start == 0)
        if not data:
            break
        out.extend(_vtex_to_product(p, base) for p in data)
        if len(data) < step:
            break
        time.sleep(0.5)
    return out


def _vtex_intelligent_search(session, base, query, max_items):
    """API de Intelligent Search de VTEX (tiendas nuevas / FastStore)."""
    out = []
    for page in range(1, 50):
        url = (f"{base}/api/io/_v/api/intelligent-search/product_search/"
               f"?query={quote_plus(query)}&count=50&page={page}&locale=es-AR")
        r = session.get(url, timeout=20)
        if r.status_code != 200:
            if page == 1:
                logging.warning(f"    · VTEX Intelligent Search: HTTP {r.status_code}")
            return pagina_fallida(page == 1)
        try:
            data = r.json()
        except ValueError:
            return pagina_fallida(page == 1)
        prods = data.get("products") if isinstance(data, dict) else None
        if prods is None:
            return pagina_fallida(page == 1)
        if not prods:
            break
        out.extend(_vtex_to_product(p, base) for p in prods)
        if len(prods) < 50 or len(out) >= fetch_cap(max_items):
            break
        time.sleep(0.5)
    return out


def try_vtex(session, base, query, max_items):
    """Devuelve lista de productos, o None si la tienda no es VTEX."""
    res = _vtex_legacy(session, base, query, max_items)
    if res is None:
        res = _vtex_intelligent_search(session, base, query, max_items)
    return res


# -------------------------------------------------------------------- Shopify
_shopify_cache = {}


def try_shopify(session, base, query, max_items):
    """Shopify no filtra por query en products.json: bajamos el catálogo una vez y filtramos."""
    if base in _shopify_cache:
        return _shopify_cache[base]
    out = []
    for page in range(1, 21):
        r = session.get(f"{base}/products.json?limit=250&page={page}", timeout=20)
        if r.status_code != 200:
            return pagina_fallida(page == 1)
        try:
            data = r.json()
        except ValueError:
            return pagina_fallida(page == 1)
        prods = data.get("products") if isinstance(data, dict) else None
        if prods is None:
            return pagina_fallida(page == 1)
        if not prods:
            break
        for p in prods:
            variants = p.get("variants", [])
            avail = [v for v in variants if v.get("available")]
            pool = avail or variants
            v = min(pool, key=lambda x: parse_price(x.get("price")) or 1e18) if pool else {}
            out.append(product(
                p.get("title"), p.get("vendor"), v.get("price"), v.get("compare_at_price"),
                bool(avail), f"{base}/products/{p.get('handle')}", raw=p,
            ))
        if len(out) >= fetch_cap(max_items):
            break
        time.sleep(0.5)
    _shopify_cache[base] = out
    return out


# -------------------------------------------------------- Genérico (Playwright)
class Renderer:
    def __init__(self, headful=False):
        from playwright.sync_api import sync_playwright
        self.pw = sync_playwright().start()
        try:
            self.browser = self.pw.chromium.launch(headless=not headful)
        except Exception:
            self.pw.stop()
            raise
        self.ctx = self.browser.new_context(user_agent=UA, locale="es-AR")

    def get(self, url, scroll=True):
        page = self.ctx.new_page()
        try:
            response = page.goto(url, wait_until="domcontentloaded", timeout=45000)
            if not response or response.status >= 400:
                raise RuntimeError(f"HTTP {response.status if response else None}")
            page.wait_for_timeout(2500)
            if scroll:  # dispara lazy-load / infinite scroll
                for _ in range(6):
                    page.mouse.wheel(0, 3000)
                    page.wait_for_timeout(700)
            return page.content()
        except Exception as e:
            logging.warning(f"    ! Error cargando {url}: {e}")
            raise
        finally:
            page.close()

    def close(self):
        self.browser.close()
        self.pw.stop()


def extract_jsonld(html):
    soup = BeautifulSoup(html, "html.parser")
    found = []
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(tag.string or tag.get_text())
        except (json.JSONDecodeError, TypeError):
            continue
        stack = [data]
        while stack:
            node = stack.pop()
            if isinstance(node, list):
                stack.extend(node)
                continue
            if not isinstance(node, dict):
                continue
            t = node.get("@type")
            if "Product" in (t if isinstance(t, list) else [t]):
                found.append(node)
            for k in ("@graph", "itemListElement", "item", "mainEntity"):
                if k in node:
                    stack.append(node[k])
    return found


def product_from_ld(node, page_url):
    offers = node.get("offers") or {}
    if isinstance(offers, list):
        offers = offers[0] if offers else {}
    if isinstance(offers.get("offers"), list) and offers["offers"]:
        offers = {**offers, **offers["offers"][0]}
    brand = node.get("brand")
    if isinstance(brand, dict):
        brand = brand.get("name")
    avail = str(offers.get("availability", "")).lower()
    return product(
        node.get("name"), brand,
        offers.get("price") or offers.get("lowPrice"), offers.get("highPrice"),
        ("instock" in avail) if avail else None,
        urljoin(page_url, node.get("url") or offers.get("url") or page_url), raw=node,
    )


def product_from_meta(html, url):
    soup = BeautifulSoup(html, "html.parser")

    def meta(*names):
        for n in names:
            tag = (soup.find("meta", attrs={"property": n}) or soup.find("meta", attrs={"name": n})
                   or soup.find(attrs={"itemprop": n}))
            if tag:
                return tag.get("content") or tag.get_text(strip=True)
        return None

    price = meta("product:price:amount", "og:price:amount", "price")
    if parse_price(price) is None:
        return None
    name = meta("og:title", "name") or (soup.title.string if soup.title else "")
    todos = {k: m.get("content") for m in soup.find_all("meta")
             for k in [m.get("property") or m.get("name") or m.get("itemprop")] if k and m.get("content")}
    return product(name, meta("product:brand", "brand"), price, None, None, url, raw={"meta": todos})


def extract_css(html, page_url, sel):
    soup = BeautifulSoup(html, "html.parser")
    out = []
    for card in soup.select(sel["card"]):
        n = card.select_one(sel["nombre"])
        p = card.select_one(sel["precio"])
        pl = card.select_one(sel["precio_lista"]) if sel.get("precio_lista") else None
        a = card if (card.name == "a" and card.get("href")) else card.select_one(sel.get("link", "a"))
        mk = card.select_one(sel["marca"]) if sel.get("marca") else None
        if not (n and p):
            continue
        out.append(product(
            n.get_text(" ", strip=True), mk.get_text(" ", strip=True) if mk else "", p.get_text(" ", strip=True),
            pl.get_text(" ", strip=True) if pl else None, None,
            urljoin(page_url, a["href"]) if a and a.get("href") else page_url,
            raw={"html": str(card), "attrs": dict(card.attrs)},
        ))
    return out


def candidate_links(html, base, extra_pattern=None):
    soup = BeautifulSoup(html, "html.parser")
    host = urlparse(base).netloc
    patterns = [re.compile(p, re.I) for p in PRODUCT_LINK_PATTERNS + ([extra_pattern] if extra_pattern else [])]
    seen, links = set(), []
    for a in soup.find_all("a", href=True):
        href = urljoin(base, a["href"]).split("#")[0]
        u = urlparse(href)
        if u.netloc != host or href in seen:
            continue
        if any(p.search(u.path) for p in patterns):
            seen.add(href)
            links.append(href)
    return links


class ListadoHTTP:
    """Lee páginas con tarjetas HTML sin requerir Chromium en Serverless."""

    def __init__(self, session):
        self.session = session

    def get(self, url):
        respuesta = self.session.get(url, headers={"Accept": "text/html"}, timeout=25)
        respuesta.raise_for_status()
        return respuesta.text


def scrape_generic(store, query, renderer, max_items, plat=None):
    base = store["url"].rstrip("/")
    default_tpl = {
        "tiendanube": "/search/?q={q}",
        "woocommerce": "/?s={q}&post_type=product",
        "magento": "/catalogsearch/result/?q={q}",
    }.get(plat, "/search?q={q}")
    tpl = store.get("search_url") or base + default_tpl
    url = tpl.replace("{q}", quote_plus(query))
    html = renderer.get(url)
    if not html:
        return []

    def listado(h, u):
        if store.get("selectores"):
            return extract_css(h, u, store["selectores"])
        # 1) JSON-LD en el listado
        ps = [product_from_ld(n, u) for n in extract_jsonld(h)]
        ps = [p for p in ps if parse_price(p["precio_raw"])]
        if ps:
            return ps
        # 2) Heurística de tarjetas (link de producto + precio cercano)
        return extract_cards_heuristic(h, base, store.get("patron_producto"))

    prods = listado(html, url)
    if prods or store.get("selectores"):
        pag = store.get("paginacion")  # ej: "&page={n}"
        if pag and prods and len(prods) < fetch_cap(max_items):
            vistos = {p["url"] for p in prods}
            for n in range(2, 101):
                time.sleep(0.5)
                h = renderer.get(url + pag.replace("{n}", str(n)))
                nuevos = [p for p in listado(h, url) if p["url"] not in vistos] if h else []
                if not nuevos:
                    break
                vistos.update(p["url"] for p in nuevos)
                prods.extend(nuevos)
                if len(prods) >= fetch_cap(max_items):
                    break
        return prods

    # 3) Entrar a cada producto y leer JSON-LD / meta tags
    out = []
    for link in candidate_links(html, base, store.get("patron_producto"))[:fetch_cap(max_items)]:
        h = renderer.get(link, scroll=False)
        ld = [product_from_ld(n, link) for n in extract_jsonld(h)]
        p = next((x for x in ld if parse_price(x["precio_raw"])), None) or product_from_meta(h, link)
        if p:
            p["url"] = link
            out.append(p)
        time.sleep(0.3)
    return out


# -------------------------------------------------- detección de plataforma
FINGERPRINTS = [
    ("sfcc", ["/on/demandware.store/", "demandware.static"]),
    ("vtex", ["vteximg", "vtexassets", "vtex.com", "__RUNTIME__"]),
    ("shopify", ["cdn.shopify.com", "shopify.theme"]),
    ("tiendanube", ["tiendanube", "nuvemshop", "mitiendanube"]),
    ("woocommerce", ["woocommerce"]),
    ("magento", ["x-magento-init", "mage/cookies", "magento_", "mage-init"]),
]


def detect_platform(session, base):
    try:
        html = session.get(base, timeout=20, headers={"Accept": "text/html"}).text.lower()
    except Exception as e:
        logging.warning(f"    · No se pudo abrir la home: {e}")
        return "desconocida"
    for name, marks in FINGERPRINTS:
        if any(m in html for m in marks):
            return name
    return "desconocida"


# ------------------------------------------- Salesforce Commerce Cloud (SFCC)
def parse_sfcc_tiles(html, base):
    soup = BeautifulSoup(html, "html.parser")
    out, seen = [], set()
    for tile in soup.select(".product-tile, .product[data-pid]"):
        a = None
        for s in (".pdp-link a", ".product-name a", "a.link"):
            a = tile.select_one(s)
            if a:
                break
        a = a or tile.select_one("a[href]")
        if not a or not a.get("href"):
            continue
        url = urljoin(base + "/", a["href"]).split("#")[0]
        if url in seen:
            continue
        name = a.get("title") or a.get_text(" ", strip=True)
        if not name:
            img = tile.select_one("img[alt]")
            name = img["alt"] if img else ""

        def val(*sels):
            for s in sels:
                el = tile.select_one(s)
                if el:
                    return el.get("content") or el.get_text(" ", strip=True)
            return None

        precio = val(".price .sales .value", ".price .sales", ".price .value")
        lista = val(".price .strike-through .value", ".price .list .value", ".price del .value")
        if parse_price(precio) is None:
            continue
        seen.add(url)
        out.append(product(name, None, precio, lista, None, url,
                           raw={"html": str(tile), "attrs": dict(tile.attrs)}))
    return out


def try_sfcc(session, base, query, max_items):
    home = session.get(base, timeout=20, headers={"Accept": "text/html"}).text
    m = re.search(r"/on/demandware\.store/(Sites-[^/]+)/([^/\"']+)/", home)
    if not m:
        return None
    site, locale = m.groups()
    out, sz = [], 48
    for start in range(0, fetch_cap(max_items), sz):
        url = (f"{base}/on/demandware.store/{site}/{locale}/Search-UpdateGrid"
               f"?q={quote_plus(query)}&start={start}&sz={sz}")
        r = session.get(url, timeout=25, headers={"Accept": "text/html"})
        page = parse_sfcc_tiles(r.text, base) if r.status_code == 200 else []
        if start == 0 and query == CONTROL_QUERY and r.status_code == 200 and not page:
            # Una búsqueda sintética vacía no requiere consultar /search.
            return []
        if not page and start == 0:
            # Fallback: página de búsqueda normal
            logging.warning(f"    · SFCC UpdateGrid: HTTP {r.status_code}, pruebo /search")
            r2 = session.get(f"{base}/search?q={quote_plus(query)}", timeout=25,
                             headers={"Accept": "text/html"})
            r2.raise_for_status()
            page = parse_sfcc_tiles(r2.text, base) or extract_cards_heuristic(r2.text, base)
            out.extend(page)
            break
        r.raise_for_status()
        if not page:
            break
        out.extend(page)
        if len(page) < sz:
            break
        time.sleep(0.5)
    return out


# ---------------------------------------------------------------- Tienda Nube
def parse_tiendanube_items(html, base):
    """Tienda Nube renderiza el listado en el servidor y deja los precios en data-variants."""
    soup = BeautifulSoup(html, "html.parser")
    out, seen = [], set()
    for it in soup.select(".js-item-product, .item-product, [data-product-id]"):
        a = it.select_one('a[href*="/productos/"]') or it.select_one("a[href]")
        if not a:
            continue
        url = urljoin(base + "/", a["href"]).split("#")[0].split("?")[0]
        if url in seen:
            continue
        name_el = it.select_one(".js-item-name, .item-name")
        name = (name_el.get_text(" ", strip=True) if name_el else "") or a.get("title") \
            or a.get("aria-label") or a.get_text(" ", strip=True)

        precio = lista = disp = None
        holder = it if it.has_attr("data-variants") else it.select_one("[data-variants]")
        if holder:
            try:
                variants = json.loads(holder["data-variants"])
            except (json.JSONDecodeError, TypeError):
                variants = []
            avail = [v for v in variants if v.get("available")]
            pool = avail or variants
            if pool:
                v = min(pool, key=lambda x: x.get("price_number") or 1e18)
                precio = v.get("price_number") or v.get("price_short")
                lista = v.get("compare_at_price_number") or v.get("compare_at_price_short")
                disp = bool(avail)
        if parse_price(precio) is None:
            el = it.select_one(".js-price-display, .item-price, .price")
            precio = el.get_text(" ", strip=True) if el else None
            cl = it.select_one(".js-compare-price-display, .price-compare")
            lista = cl.get_text(" ", strip=True) if cl else None
        p = product(name, None, precio, lista, disp, url,
                    raw={"html": str(it), "attrs": dict(it.attrs)})
        if parse_price(p["precio_raw"]) is None or not p["nombre"]:
            continue
        seen.add(url)
        out.append(p)
    return out


def try_tiendanube(session, base, query, max_items):
    out, urls = [], set()
    for page in range(1, 101):
        url = f"{base}/search/?q={quote_plus(query)}" + (f"&page={page}" if page > 1 else "")
        r = session.get(url, timeout=25, headers={"Accept": "text/html"})
        if r.status_code != 200:
            if page == 1:
                logging.warning(f"    · Tienda Nube búsqueda: HTTP {r.status_code}")
            raise RuntimeError(f"HTTP {r.status_code} página {page}")
        nuevos = [p for p in parse_tiendanube_items(r.text, base) if p["url"] not in urls]
        if not nuevos:  # sin paginación o última página
            break
        urls.update(p["url"] for p in nuevos)
        out.extend(nuevos)
        if len(out) >= fetch_cap(max_items):
            break
        time.sleep(0.5)
    return out


# -------------------------------------------------------------------- Magento
MAGENTO_GQL = """query($q: String!, $ps: Int!, $cp: Int!) {
  products(search: $q, pageSize: $ps, currentPage: $cp) {
    items { name url_key stock_status
      price_range { minimum_price { final_price { value } regular_price { value } } } }
  }
}"""


MAGENTO_GQL_RICA = """query($q: String!, $ps: Int!, $cp: Int!) {
  products(search: $q, pageSize: $ps, currentPage: $cp) {
    total_count
    items { __typename name sku url_key stock_status
      special_price special_from_date special_to_date new_from_date new_to_date
      meta_title meta_description
      short_description { html }
      description { html }
      image { url label }
      categories { name url_path }
      price_range {
        minimum_price { regular_price { value currency } final_price { value currency }
                        discount { amount_off percent_off } }
        maximum_price { regular_price { value currency } final_price { value currency } } } }
  }
}"""

_magento_gql_off = set()


def _gql_post(session, base, gql, query, ps, cp):
    r = session.post(f"{base}/graphql", timeout=25,
                     json={"query": gql, "variables": {"q": query, "ps": ps, "cp": cp}},
                     headers={"Content-Type": "application/json", "Accept": "application/json"})
    return r, r.json()


def _magento_graphql(session, base, query, max_items):
    if base in _magento_gql_off:
        return None
    out, ps, gql, cp = [], 50, MAGENTO_GQL_RICA, 1
    while cp <= 100:
        try:
            r, data = _gql_post(session, base, gql, query, ps, cp)
        except Exception as exc:
            logging.warning("Magento GraphQL p?gina %s: %s: %s", cp, type(exc).__name__, exc)
            if cp == 1:
                logging.warning("    · Magento GraphQL: no disponible, uso el listado HTML")
                _magento_gql_off.add(base)
            return pagina_fallida(cp == 1)
        if data and data.get("errors") and data.get("data"):
            raise RuntimeError("Respuesta GraphQL parcial")
        items = (((data or {}).get("data") or {}).get("products") or {}).get("items")
        if items is None:
            if cp == 1 and gql is MAGENTO_GQL_RICA:
                gql = MAGENTO_GQL      # la tienda no soporta algún campo: pruebo la consulta básica
                continue
            if cp == 1:
                logging.warning(f"    · Magento GraphQL: HTTP {r.status_code}, uso el listado HTML")
                _magento_gql_off.add(base)
            return pagina_fallida(cp == 1)
        for it in items:
            mp = (it.get("price_range") or {}).get("minimum_price") or {}
            out.append(product(
                it.get("name"), None,
                (mp.get("final_price") or {}).get("value"), (mp.get("regular_price") or {}).get("value"),
                it.get("stock_status") == "IN_STOCK",
                urljoin(base + "/", f"{it.get('url_key', '')}.html"), raw=it,
            ))
        if len(items) < ps or len(out) >= fetch_cap(max_items):
            break
        cp += 1
        time.sleep(0.5)
    return out


def parse_magento_tiles(html, base):
    soup = BeautifulSoup(html, "html.parser")
    out, seen = [], set()
    for it in soup.select("li.product-item, .product-item"):
        a = it.select_one("a.product-item-link") or it.select_one("a[href]")
        if not a:
            continue
        url = urljoin(base + "/", a["href"]).split("#")[0]
        if url in seen:
            continue
        final = it.select_one('[data-price-type="finalPrice"]')
        old = it.select_one('[data-price-type="oldPrice"]')
        precio = final.get("data-price-amount") if final else None
        if parse_price(precio) is None:
            el = it.select_one(".special-price .price, .price")
            precio = el.get_text(" ", strip=True) if el else None
        lista = old.get("data-price-amount") if old else None
        p = product(a.get_text(" ", strip=True) or a.get("title"), None, precio, lista, None, url,
                    raw={"html": str(it), "attrs": dict(it.attrs)})
        if parse_price(p["precio_raw"]) is None or not p["nombre"]:
            continue
        seen.add(url)
        out.append(p)
    return out


def try_magento(session, base, query, max_items):
    res = _magento_graphql(session, base, query, max_items)
    if res:
        return res
    out, urls = [], set()
    for page in range(1, 101):
        url = (f"{base}/catalogsearch/result/?q={quote_plus(query)}"
               f"&product_list_limit=36&p={page}")
        r = session.get(url, timeout=25, headers={"Accept": "text/html"})
        if r.status_code != 200:
            if page == 1:
                logging.warning(f"    · Magento búsqueda: HTTP {r.status_code}")
            raise RuntimeError(f"HTTP {r.status_code} página {page}")
        nuevos = [p for p in parse_magento_tiles(r.text, base) if p["url"] not in urls]
        if not nuevos:
            break
        urls.update(p["url"] for p in nuevos)
        out.extend(nuevos)
        if len(out) >= fetch_cap(max_items):
            break
        time.sleep(0.5)
    return out


# --------------------------------------- heurística de tarjetas (cualquier web)
PRICE_RE = re.compile(r"\$\s?\d{1,3}(?:[.,]\d{3})+(?:[.,]\d{1,2})?|\$\s?\d+(?:[.,]\d{1,2})?")


def extract_cards_heuristic(html, base, extra_pattern=None):
    """Para cada link de producto, sube por el HTML hasta encontrar su precio."""
    soup = BeautifulSoup(html, "html.parser")
    host = urlparse(base).netloc
    patterns = [re.compile(p, re.I) for p in PRODUCT_LINK_PATTERNS + ([extra_pattern] if extra_pattern else [])]

    def norm(href):
        return urljoin(base + "/", href).split("#")[0]

    def is_prod(href):
        u = urlparse(href)
        return u.netloc == host and any(p.search(u.path) for p in patterns)

    anchors = {}
    for a in soup.find_all("a", href=True):
        href = norm(a["href"])
        if is_prod(href):
            anchors.setdefault(href, []).append(a)

    out = []
    for href, items in anchors.items():
        titles = [a["title"] for a in items if a.get("title")]
        texts = [a.get_text(" ", strip=True) for a in items if a.get_text(strip=True)]
        name = titles[0] if titles else (min(texts, key=len) if texts else "")
        node, prices, texto = items[0], [], ""
        for a_ in items:  # tarjeta completa dentro del <a>
            t = a_.get_text(" ", strip=True)
            if PRICE_RE.search(t):
                texto, prices = t, PRICE_RE.findall(t)
                break
        for _ in range(0 if prices else 8):
            node = node.parent
            if node is None or node.name in ("body", "html"):
                break
            prods_inside = {h for h in (norm(x["href"]) for x in node.find_all("a", href=True)) if is_prod(h)}
            if len(prods_inside) > 1:  # la tarjeta ya abarca otro producto: cortar
                break
            texto = node.get_text(" ", strip=True)
            prices = PRICE_RE.findall(texto)
            if prices:
                break
        if not prices or not name:
            continue
        # precio de lista solo si hay "$X | $Y" o un segundo precio mayor (evita confundirlo con la cuota)
        m = re.search(r"(\$\s?[\d.,]+)\s*\|\s*(\$\s?[\d.,]+)", texto)
        if m:
            precio_r, lista_r = m.group(1), m.group(2)
        else:
            precio_r, lista_r = prices[0], None
            if len(prices) == 2 and (parse_price(prices[1]) or 0) > (parse_price(prices[0]) or 0):
                lista_r = prices[1]
        out.append(product(name, None, precio_r, lista_r, None, href,
                           raw={"precios_encontrados": prices, "texto_tarjeta": texto[:600]}))
    return out


# ------------------------------------------------------------ Bronce (JSON Lines)
CONTROL_QUERY = "zzqxwv"  # búsqueda inexistente: lo que devuelve es relleno de la tienda


def _todos_los_jsonld(html):
    out = []
    for tag in BeautifulSoup(html, "html.parser").find_all("script", type="application/ld+json"):
        try:
            out.append(json.loads(tag.string or tag.get_text()))
        except (json.JSONDecodeError, TypeError):
            continue
    return out


DESC_SELECTORS = ('[itemprop="description"]', '.description', '#product_details .info',
                  '[class*="escrip"]', '[id*="escrip"]')


def _limpio(el):
    return re.sub(r"\s+", " ", el.get_text(" ", strip=True)) if el else ""


def extraer_atributos(soup):
    """Ficha técnica / 'Información adicional' como dict {etiqueta: valor}.
    Cubre Magento (div.attibute y tabla), WooCommerce/genéricas (tablas th/td) y listas dt/dd."""
    attrs = {}

    def add(k, v):
        k, v = (k or "").strip().rstrip(":"), (v or "").strip()
        if k and v and k not in attrs:
            attrs[k] = v[:1000]

    for box in soup.select(".product.attibute, .product.attribute"):   # Magento (sic: 'attibute')
        add(_limpio(box.select_one(".label, .type")), _limpio(box.select_one(".content, .value")))
    for tr in soup.select("table#product-attribute-specs-table tr, table.additional-attributes tr, "
                          "table.woocommerce-product-attributes tr, table.shop_attributes tr"):
        add(_limpio(tr.find("th")), _limpio(tr.find("td")))
    for dl in soup.select("dl"):
        for dt in dl.find_all("dt"):
            dd = dt.find_next_sibling("dd")
            add(_limpio(dt), _limpio(dd))
    return attrs


def marca_desde_detalle(d):
    """Marca a partir del detalle: atributo 'Marca' o brand de JSON-LD."""
    if not isinstance(d, dict):
        return None
    for k, v in (d.get("atributos") or {}).items():
        if k.strip().lower() in ("marca", "brand"):
            return v
    stack = list(d.get("jsonld") or [])
    while stack:
        n = stack.pop()
        if isinstance(n, list):
            stack.extend(n)
        elif isinstance(n, dict):
            b = n.get("brand")
            b = b.get("name") if isinstance(b, dict) else b
            if isinstance(b, str) and b.strip():
                return b.strip()
            stack.extend(v for v in n.values() if isinstance(v, (list, dict)))
    return None


def obtener_detalle(session, url):
    """Los detalles son opcionales. No abrir un navegador ante una denegación HTTP."""
    try:
        r = session.get(url, timeout=25, headers={"Accept": "text/html"})
    except requests.RequestException as exc:
        return {"error": type(exc).__name__}
    if r.status_code != 200 or not r.text.strip():
        return {"http": r.status_code, "error": "Respuesta sin detalle"}
    html = r.text
    soup = BeautifulSoup(html, "html.parser")
    meta = {k: m.get("content") for m in soup.find_all("meta")
            for k in [m.get("property") or m.get("name") or m.get("itemprop")] if k and m.get("content")}
    jsonld = _todos_los_jsonld(html)
    # Bloques de descripción (donde muchas tiendas escriben "CÓDIGO: XXXX")
    descripcion = []
    for sel in DESC_SELECTORS:
        for el in soup.select(sel)[:5]:
            t = re.sub(r"\s+", " ", el.get_text(" ", strip=True))
            if t and t not in descripcion:
                descripcion.append(t[:5000])
    if not descripcion and meta.get("description"):
        descripcion.append(meta["description"])
    atributos = extraer_atributos(soup)
    title = soup.title.string.strip() if soup.title and soup.title.string else None
    for t in soup(["script", "style", "noscript"]):
        t.decompose()
    texto = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))[:15000]
    return {"http": 200, "title": title, "jsonld": jsonld, "meta": meta,
            "descripcion": descripcion, "atributos": atributos, "texto": texto}


def _dump(obj):
    return None if obj is None else json.dumps(obj, ensure_ascii=False, default=str)


VOLUME = "/Volumes/bootcamp/landing/price_monitor"
ZONA = ZoneInfo("America/Argentina/Buenos_Aires")


def ahora() -> datetime:
    return datetime.now(ZONA)


def nombre_tienda(store: dict) -> str:
    return store.get("nombre") or urlparse(store["url"]).netloc


def slug_tienda(nombre: str) -> str:
    limpio = unicodedata.normalize("NFKD", nombre).encode("ascii", "ignore").decode()
    slug = "".join(c for c in limpio.lower() if c.isalnum())
    if not slug:
        raise ValueError(f"Nombre inválido: {nombre}")
    return slug


def seleccionar(cfg: dict, tiendas: str) -> list:
    stores = cfg["tiendas"] or []
    if tiendas.lower() != "todas":
        pedidos = {slug_tienda(t) for t in tiendas.split(",")}
        stores = [s for s in stores if slug_tienda(nombre_tienda(s)) in pedidos]
        faltantes = pedidos - {slug_tienda(nombre_tienda(s)) for s in stores}
        if faltantes:
            raise ValueError(f"Tiendas no activas: {sorted(faltantes)}")
    if not stores or len({slug_tienda(nombre_tienda(s)) for s in stores}) != len(stores):
        raise ValueError("Lista vacía o nombres de tienda duplicados")
    return stores


def subir(remoto, local: Path, relativo: Path) -> str:
    files, raiz = remoto
    ruta = f"{raiz}/{relativo.as_posix()}"
    files.create_directory(ruta.rsplit("/", 1)[0])
    with local.open("rb") as datos:
        files.upload(ruta, datos, overwrite=False)
    if files.get_metadata(ruta).content_length != local.stat().st_size:
        raise IOError(f"Tamaño incorrecto en {ruta}")
    return ruta


def publicar(raiz, remoto, relativo: Path, escribir):
    destino = Path(raiz) / relativo
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp = destino.with_suffix(destino.suffix + ".tmp")
    with tmp.open("x", encoding="utf-8", newline="\n") as f:
        resultado = escribir(f)
        f.flush()
        os.fsync(f.fileno())
    # En Windows rename falla si existe. En POSIX el enlace evita el reemplazo.
    if os.name == "nt":
        tmp.rename(destino)
    else:
        os.link(tmp, destino)
        tmp.unlink()
    ruta = subir(remoto, destino, relativo) if remoto else str(destino)
    if remoto and relativo.suffix == ".jsonl":
        from io import BytesIO
        marca = json.dumps({"bytes": destino.stat().st_size}).encode()
        remoto[0].upload(ruta + ".ready", BytesIO(marca), overwrite=False)
    return resultado, ruta


def procesar(stores, extraer, salida, remoto, lote, inicio, job_run_id=None):
    corrida = f"{inicio:%Y%m%d_%H%M%S}_{lote}"
    resumen = []
    for store in stores:
        comienzo = ahora()
        tienda = nombre_tienda(store)
        slug = slug_tienda(tienda)
        ejecucion = f"{slug}_{comienzo:%Y%m%d_%H%M%S}_{lote}"
        relativo = Path(slug) / f"fecha={comienzo:%Y-%m-%d}" / f"{ejecucion}.jsonl"
        info = dict(tienda=tienda, id_ejecucion=ejecucion, inicio=comienzo.isoformat(),
                    registros=0, estado="error")
        logging.info("Inicio tienda=%s ejecución=%s fecha=%s", tienda, ejecucion, comienzo)
        try:
            def escribir(f):
                return extraer(store, tienda, f, corrida, inicio.isoformat(timespec="seconds"))

            datos, ruta = publicar(salida, remoto, relativo, escribir)
            info.update(datos, archivo=ruta, estado="ok")
        except Exception as exc:
            logging.exception("Fallo en %s", ejecucion)
            info["error"] = str(exc)
        fin = ahora()
        info.update(fin=fin.isoformat(), segundos=(fin-comienzo).total_seconds())
        logging.info("Fin tienda %s", {k: v for k, v in info.items() if k != "errores_detalle"})
        resumen.append(info)

    errores = sum(t["estado"] == "error" for t in resumen)
    estado = "ok" if not errores else ("error_total" if errores == len(stores) else "error_parcial")
    advertencias = [t["tienda"] for t in resumen if t.get("detalles_fallidos")]
    if advertencias:
        logging.warning("Catálogo publicado con detalles incompletos: %s", advertencias)
    fin = ahora()
    meta = dict(tiendas_con_detalle_incompleto=advertencias,
                corrida_id=corrida, id_lote=lote, job_run_id=job_run_id, fecha_ingesta=inicio.isoformat(),
                fin=fin.isoformat(), segundos=(fin-inicio).total_seconds(), estado=estado,
                total=sum(t["registros"] for t in resumen), tiendas=resumen)
    logging.info("Fin lote=%s estado=%s fin=%s segundos=%.2f registros=%d",
                 lote, estado, fin, meta["segundos"], meta["total"])
    publicar(salida, remoto, Path("_corridas") / f"corrida_{corrida}.json",
             lambda f: json.dump(meta, f, ensure_ascii=False, indent=2))
    return meta


def run(config_path, max_items, headful, detalle, max_detalle, salida,
        tiendas="todas", remoto=None, job_run_id=None):
    args = (config_path, max_items, headful, detalle, max_detalle, salida, tiendas, remoto, job_run_id)
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        pass
    else:
        # Playwright síncrono debe abrirse, usarse y cerrarse en el mismo hilo sin loop activo.
        with ThreadPoolExecutor(max_workers=1) as worker:
            return worker.submit(_run_sync, *args).result()
    return _run_sync(*args)


def _run_sync(config_path, max_items, headful, detalle, max_detalle, salida,
        tiendas="todas", remoto=None, job_run_id=None):
    inicio, lote = ahora(), uuid4().hex[:8]
    logging.info("Inicio lote=%s fecha=%s job_run_id=%s", lote, inicio, job_run_id)
    cfg = yaml.safe_load(Path(config_path).read_text(encoding="utf-8-sig"))
    stores = seleccionar(cfg, tiendas)
    _shopify_cache.clear()
    _magento_gql_off.clear()

    queries = cfg["marcas"]
    session = requests.Session()
    session.headers.update(HEADERS)
    from requests.adapters import HTTPAdapter
    from urllib3.util.retry import Retry
    retry = Retry(total=5, backoff_factor=2, status_forcelist=[429, 500, 502, 503, 504],
                  allowed_methods=["GET", "POST"], raise_on_status=False)
    session.mount("https://", HTTPAdapter(max_retries=retry))
    session.mount("http://", HTTPAdapter(max_retries=retry))
    state = {"renderer": None, "renderer_error": None}

    def get_renderer():
        if state["renderer"] is None and state["renderer_error"] is None:
            try:
                state["renderer"] = Renderer(headful)
            except Exception as e:
                state["renderer_error"] = e
                logging.warning("No se pudo iniciar Playwright: %s", e)
        return state["renderer"]

    def fetch(store, base, plat, q, es_control):
        prods, fuente = None, plat
        if store.get("listado_http") and store.get("selectores"):
            prods = scrape_generic(store, q, ListadoHTTP(session), max_items, plat)
            fuente = f"{plat}/html"
        elif plat == "sfcc":
            prods = try_sfcc(session, base, q, max_items)
        elif plat == "tiendanube":
            prods = try_tiendanube(session, base, q, max_items)
        elif plat == "magento":
            prods = try_magento(session, base, q, max_items)
        elif plat in ("vtex", "desconocida"):
            prods = try_vtex(session, base, q, max_items)
            if prods is not None:
                fuente = "vtex"
        if prods is None and plat in ("shopify", "desconocida"):
            prods = try_shopify(session, base, q, max_items)
            if prods is not None:
                fuente = "shopify"
        # Una búsqueda de control sin coincidencias es válida.
        if es_control and prods == []:
            return prods, fuente
        if prods is None or (not prods and fuente not in ("vtex", "shopify")):
            fuente = f"{plat}/navegador"
            rend = get_renderer()
            if not rend:
                raise RuntimeError(f"Error de Playwright: {state['renderer_error']}") from state["renderer_error"]
            prods = scrape_generic(store, q, rend, max_items, plat)
        return prods, fuente

    def extraer(store, tienda, f, corrida, fecha_ingesta):
        base = store["url"].rstrip("/")
        forced = store.get("plataforma", "auto").lower()
        logging.info("Tienda %s (%s)", tienda, base)
        plat = forced if forced != "auto" else detect_platform(session, base)
        logging.info("Plataforma %s", plat)

        consultas = [(q, q) for q in store.get("marcas", queries)]
        if store.get("control", True):
            consultas.insert(0, ("__control__", CONTROL_QUERY))
        fallos_detalle = []
        fallos_seguidos = 0
        omitidas = set()
        pausa_detalle = False
        detalle_cache, n_tienda, por_consulta = {}, 0, {}

        for etiqueta, q in consultas:
            logging.info("Consulta %s", etiqueta)
            prods, fuente = fetch(store, base, plat, q, etiqueta == "__control__")
            if max_items:
                prods = prods[:max_items]
            if fuente in ("vtex", "shopify"):
                plat = fuente
            if fuente == "shopify":   # Shopify baja el catálogo entero de una vez
                etiqueta = "__catalogo_completo__"

            if detalle and fuente not in ("vtex", "shopify"):
                for p in prods:
                    # (Magento GraphQL ya trae descripción, pero no marca ni "Información adicional")
                    u = p["url"]
                    if u not in detalle_cache:
                        if pausa_detalle or (max_detalle and len(detalle_cache) >= max_detalle):
                            omitidas.add(u)
                            continue
                        resultado = obtener_detalle(session, u)
                        time.sleep(0.4)
                        if resultado.get("http") != 200 or resultado.get("error"):
                            fallos_detalle.append({"url": u, **resultado})
                            logging.warning("Detalle omitido %s: %s", u, resultado)
                            fallos_seguidos += 1
                            # Ante rechazo sostenido, dejar de solicitar detalles de esta tienda.
                            pausa_detalle = fallos_seguidos >= 3 or resultado.get("http") == 429
                            detalle_cache[u] = None
                        else:
                            fallos_seguidos = 0
                            detalle_cache[u] = resultado
                    if detalle_cache[u] is None:
                        continue
                    p["detalle"] = detalle_cache[u]
                    if not p.get("marca"):
                        p["marca"] = marca_desde_detalle(p["detalle"])

            for p in prods:
                f.write(json.dumps({
                    "corrida_id": corrida,
                    "fecha_ingesta": fecha_ingesta,
                    "tienda": tienda,
                    "url_tienda": base,
                    "plataforma": plat,
                    "fuente": fuente,
                    "consulta": etiqueta,
                    "url": p.get("url"),
                    "nombre": p.get("nombre"),
                    "marca": p.get("marca"),
                    "precio_raw": None if p.get("precio_raw") is None else str(p["precio_raw"]),
                    "precio_lista_raw": None if p.get("precio_lista_raw") is None else str(p["precio_lista_raw"]),
                    "disponible": p.get("disponible"),
                    "raw": _dump(p.get("raw")),          # JSON como texto: lo parseás en Silver
                    "detalle": _dump(p.get("detalle")),
                }, ensure_ascii=False, default=str) + "\n")
            n_tienda += len(prods)
            por_consulta[etiqueta] = len(prods)
            logging.info("[%s] %s: %d registros", fuente, etiqueta, len(prods))
            if fuente == "shopify":
                break

        if n_tienda == por_consulta.get("__control__", 0):
            raise RuntimeError("Sin registros, revisar conectividad y selectores")
        return dict(plataforma=plat, registros=n_tienda, por_consulta=por_consulta,
                    detalles_solicitados=len(detalle_cache), detalles_fallidos=len(fallos_detalle),
                    detalles_omitidos=len(omitidas), pausa_detalle=pausa_detalle,
                    errores_detalle=fallos_detalle)

    try:
        return procesar(stores, extraer, salida, remoto, lote, inicio, job_run_id)
    finally:
        session.close()
        if state["renderer"]:
            state["renderer"].close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Extractor crudo de catálogos (Landing)")
    # Databricks usa exec sin __file__, pero compile conserva la ruta del script.
    ap.add_argument("--config", default=Path(run.__code__.co_filename).with_name("stores.yaml"))
    ap.add_argument("--max", type=int, default=0, help="tope de productos por tienda y consulta (0 = todos)")
    ap.add_argument("--headful", action="store_true", help="mostrar el navegador")
    ap.add_argument("--detalle", action="store_true",
                    help="entrar a cada producto y guardar JSON-LD y meta tags (más lento, más datos)")
    ap.add_argument("--max-detalle", type=int, default=0, help="tope de páginas de detalle por tienda (0 = todas)")
    ap.add_argument("--salida", default=None)
    ap.add_argument("--entorno", choices=["local", "databricks", "externo"], default="local")
    ap.add_argument("--job-run-id", help="ID de ejecución de Databricks para auditoría")
    ap.add_argument("--tiendas", default="todas")
    ap.add_argument("--volume", default=VOLUME, help="Destino remoto en modo externo")
    ap.add_argument("--perfil", help="Perfil CLI para ejecución externa")
    ap.add_argument("--log", choices=["DEBUG", "INFO", "WARNING", "ERROR"], default="INFO")
    ap.add_argument("--modo", choices=["extraer", "red", "escritura"], default="extraer")
    a = ap.parse_args()
    logging.basicConfig(level=a.log, format="%(levelname)s %(message)s", force=True)
    if min(a.max, a.max_detalle) < 0:
        ap.error("Los límites deben ser positivos o cero")
    if a.modo == "red":
        cfg = yaml.safe_load(Path(a.config).read_text(encoding="utf-8-sig"))
        fallos = []
        for store in seleccionar(cfg, a.tiendas):
            try:
                with requests.get(store["url"], headers=HEADERS, stream=True,
                                  timeout=15, allow_redirects=False) as r:
                    logging.info("%s HTTP %s", store["url"], r.status_code)
                    r.raise_for_status()
            except requests.RequestException:
                logging.exception("Error de red %s", store["url"])
                fallos.append(store["url"])
        if fallos:
            raise RuntimeError(f"Dominios con errores: {fallos}")
    else:
        remoto = None
        if a.entorno != "local":
            from databricks.sdk import WorkspaceClient
            volumen = (a.salida or VOLUME) if a.entorno == "databricks" else a.volume
            if not volumen.startswith("/Volumes/") or ".." in volumen.split("/"):
                ap.error("Se requiere una ruta de Unity Catalog /Volumes/...")
            cliente = WorkspaceClient(profile=a.perfil if a.entorno == "externo" else None)
            remoto = (cliente.files, volumen.rstrip("/"))
        with tempfile.TemporaryDirectory() as temporal:
            raiz = temporal if a.entorno == "databricks" else (a.salida or "landing")
            if a.modo == "escritura":
                prueba = Path("_pruebas") / f"{uuid4().hex}.txt"
                _, ruta = publicar(raiz, remoto, prueba, lambda f: f.write("price-monitor-ar"))
                if remoto:
                    from databricks.sdk.errors import ResourceAlreadyExists, AlreadyExists
                    with cliente.files.download(ruta).contents as contenido:
                        if contenido.read() != b"price-monitor-ar":
                            raise IOError("Lectura remota incorrecta")
                    try:
                        subir(remoto, Path(raiz) / prueba, prueba)
                    except (ResourceAlreadyExists, AlreadyExists):
                        logging.info("Colisión rechazada")
                    else:
                        raise RuntimeError("El Volume permitió sobrescribir la prueba")
                logging.info("Prueba correcta %s", ruta)
            else:
                meta = run(a.config, a.max, a.headful, a.detalle, a.max_detalle,
                           raiz, a.tiendas, remoto, a.job_run_id)
                if meta["estado"] != "ok":
                    raise RuntimeError(meta["estado"])
