"""Web plugin: search (SearXNG, or DuckDuckGo), read a page, the weather at home (Open-Meteo).

Part of the web search service, not a plugin of its own: the SearXNG address is the service's (SEARXNG, Settings >
Services), the results come in Aurora's language (LANGUAGE). An install without Docker has no SearXNG: the hub sets
SEARCH_ENGINE=duckduckgo, and a SearXNG that does not answer falls back to DuckDuckGo too. The home location
comes from the hub's settings (HOME_LAT, HOME_LON).
"""

import html
import http.client
import ipaddress
import json
import os
import re
import socket
import sys
import urllib.error
import urllib.parse
import urllib.request

from aurora_plugin import Plugin

srv = Plugin("web")
SEARXNG = (srv.settings.get("searxng") or os.environ.get("SEARXNG") or "http://127.0.0.1:8080").rstrip("/")
LANGUAGE = srv.settings.get("language") or os.environ.get("LANGUAGE") or "en"
ENGINE = (srv.settings.get("engine") or os.environ.get("SEARCH_ENGINE") or "searxng").lower()
HOME_LAT = os.environ.get("HOME_LAT")
HOME_LON = os.environ.get("HOME_LON")


def _get_json(url, timeout=10):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"Accept": "application/json"}),
                                timeout=timeout) as r:
        return json.load(r)


@srv.tool("Search the web. Returns direct answers, an infobox and the top results (title, snippet, url).",
          {"query": {"type": "string"},
           "time_range": {"type": "string", "enum": ["day", "week", "month", "year"],
                          "description": "only recent pages, e.g. day for today's news or results"}},
          required=["query"])
def search(query, time_range=None):
    if ENGINE == "duckduckgo":
        return duckduckgo(query, time_range)
    params = {"q": query, "format": "json", "language": LANGUAGE}
    if time_range in ("day", "week", "month", "year"):
        params["time_range"] = time_range
    try:
        data = _get_json(f"{SEARXNG}/search?{urllib.parse.urlencode(params)}")
    except (urllib.error.URLError, OSError) as e:      # SearXNG not running (an install without Docker)
        print(f"searxng: {e}; DuckDuckGo instead", file=sys.stderr)
        return duckduckgo(query, time_range)
    results = [{"title": r.get("title", "")[:120], "snippet": (r.get("content") or "")[:300], "url": r.get("url")}
               for r in data.get("results", [])[:8]]
    answers = [a if isinstance(a, str) else a.get("answer", "") for a in data.get("answers", [])][:2]
    infobox = [{"title": b.get("infobox"), "text": (b.get("content") or "")[:500]}
               for b in data.get("infoboxes", [])[:1]]
    return {"answers": answers, "infobox": infobox, "results": results}


# DuckDuckGo's HTML page: the search of an install without Docker (SearXNG needs Docker), no key and no account.
DDG_URL = "https://html.duckduckgo.com/html/"
DDG_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
DDG_TITLE = re.compile(r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>', re.S)
DDG_SNIPPET = re.compile(r'<a[^>]+class="result__snippet"[^>]*>(.*?)</a>', re.S)
DDG_TIME = {"day": "d", "week": "w", "month": "m", "year": "y"}


def _text(fragment):
    return html.unescape(re.sub(r"<[^>]+>", "", fragment or "")).strip()


DDG_LITE = "https://lite.duckduckgo.com/lite/"
DDG_LITE_LINK = re.compile(r"<a[^>]+href=[\"']([^\"']+)[\"'][^>]*class=[\"']result-link[\"'][^>]*>(.*?)</a>", re.S)
DDG_LITE_SNIPPET = re.compile(r"<td[^>]*class=[\"']result-snippet[\"'][^>]*>(.*?)</td>", re.S)
_ddg_cache = {}                                            # (query, time range) -> (time, result): 10 minutes


class SearchLimited(Exception):
    pass


def _ddg_get(url, data=None):
    """A page of DuckDuckGo, or None when it answers with its bot check (202 "anomaly": too many searches)."""
    # A browser's User-Agent: DuckDuckGo answered "Aurora hub" with its bot check (2026-11-24)
    req = urllib.request.Request(url, data=data, headers={"User-Agent": DDG_AGENT, "Accept": "text/html",
                                                          "Accept-Language": f"{LANGUAGE},en;q=0.8"})
    with urllib.request.urlopen(req, timeout=10) as r:
        page = r.read().decode("utf-8", "replace")
        return None if r.status == 202 or "anomaly" in page[:20000].lower() else page


def _ddg_url(href):
    url = html.unescape(href)
    if url.startswith("//"):
        url = "https:" + url
    if "duckduckgo.com/l/?" in url:                       # a redirect link: the address is in uddg=
        url = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query).get("uddg", [url])[0]
    return None if "duckduckgo.com/y.js" in url else url  # y.js: an ad


def duckduckgo(query, time_range=None):
    """The top results from DuckDuckGo, in the same shape as SearXNG's (no answers or infobox there). Its HTML
    page first, the lite page when that one is limited; the same search within 10 minutes comes from memory.
    DuckDuckGo limits many searches in a row for a few minutes: then SearchLimited says so."""
    import time
    key = (query.strip().lower(), time_range)
    hit = _ddg_cache.get(key)
    if hit and time.time() - hit[0] < 600:
        return hit[1]
    form = {"q": query, "kl": f"{LANGUAGE}-{LANGUAGE}" if LANGUAGE != "en" else "us-en"}
    if time_range in DDG_TIME:
        form["df"] = DDG_TIME[time_range]
    pairs = []
    page = _ddg_get(f"{DDG_URL}?{urllib.parse.urlencode(form)}")
    if page is not None:
        titles = list(DDG_TITLE.finditer(page))
        for i, m in enumerate(titles):                    # each result: its title link up to the next one
            block = page[m.end(): titles[i + 1].start() if i + 1 < len(titles) else len(page)]
            sn = DDG_SNIPPET.search(block)
            pairs.append((m.group(1), m.group(2), sn.group(1) if sn else ""))
    else:
        page = _ddg_get(DDG_LITE, urllib.parse.urlencode(form).encode())
        if page is None:
            raise SearchLimited("DuckDuckGo is limiting searches from this network for a few minutes; "
                                "try again a little later")
        links, snippets = DDG_LITE_LINK.findall(page), DDG_LITE_SNIPPET.findall(page)
        pairs = [(h, t, snippets[i] if i < len(snippets) else "") for i, (h, t) in enumerate(links)]
    results = []
    for href, title, snippet in pairs:
        url = _ddg_url(href)
        if url:
            results.append({"title": _text(title)[:120], "snippet": _text(snippet)[:300], "url": url})
        if len(results) == 8:
            break
    out = {"answers": [], "infobox": [], "results": results, "engine": "duckduckgo"}
    _ddg_cache[key] = (time.time(), out)
    if len(_ddg_cache) > 200:
        _ddg_cache.pop(next(iter(_ddg_cache)))
    return out


class NotPublic(Exception):
    pass


def _public(addr):
    ip = ipaddress.ip_address(addr.split("%")[0])
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


def _check_host(host, port):
    """Every address the name resolves to must be on the public internet (no connection is tried otherwise)."""
    try:
        addrs = {a[4][0] for a in socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)}
    except socket.gaierror as e:
        raise urllib.error.URLError(e)
    bad = [a for a in addrs if not _public(a)]
    if bad:
        raise NotPublic(f"{host} is {bad[0]}, not a public address")


def _check_peer(sock):
    """Checked again on the connected socket, so a DNS answer that changes between the lookups (rebinding)
    cannot reach the home network or this host either. Redirects go through connect() again."""
    peer = sock.getpeername()[0]
    if not _public(peer):
        sock.close()
        raise NotPublic(f"{peer} is not a public address")


class _PublicHTTP(http.client.HTTPConnection):
    def connect(self):
        _check_host(self.host, self.port)
        super().connect()
        _check_peer(self.sock)


class _PublicHTTPS(http.client.HTTPSConnection):
    def connect(self):
        _check_host(self.host, self.port)
        super().connect()
        _check_peer(self.sock)


class _PublicHandler(urllib.request.HTTPHandler, urllib.request.HTTPSHandler):
    def http_open(self, req):
        return self.do_open(_PublicHTTP, req)

    def https_open(self, req):
        return self.do_open(_PublicHTTPS, req, context=self._context)


class _NoProxy(urllib.request.ProxyHandler):
    def __init__(self):
        super().__init__({})


PUBLIC = urllib.request.build_opener(_NoProxy, _PublicHandler)


@srv.tool("Read the text of a web page on the public internet (first 3000 characters).",
          {"url": {"type": "string"}}, required=["url"])
def read_page(url):
    if not re.match(r"^https?://", url or ""):
        return {"error": "not an http(s) url"}
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (X11; Linux aarch64)",
                                               "Accept-Language": f"{LANGUAGE},en;q=0.8"})
    try:
        r = PUBLIC.open(req, timeout=8)
    except NotPublic as e:
        return {"error": f"only public web pages can be read: {e}"}
    except urllib.error.URLError as e:
        if isinstance(e.reason, NotPublic):
            return {"error": f"only public web pages can be read: {e.reason}"}
        raise
    with r:
        raw = r.read(600_000).decode(r.headers.get_content_charset() or "utf-8", "replace")
    raw = re.sub(r"(?is)<(script|style|noscript|svg|head)\b.*?</\1>", " ", raw)
    text = html.unescape(re.sub(r"<[^>]+>", " ", raw))
    return {"url": url, "text": " ".join(text.split())[:3000]}


@srv.tool("Current weather and the next two days at home (WMO weather codes).")
def weather():
    if not (HOME_LAT and HOME_LON):
        return {"error": "home location is not configured"}
    q = urllib.parse.urlencode({
        "latitude": HOME_LAT, "longitude": HOME_LON, "timezone": "auto", "forecast_days": 3,
        "current": "temperature_2m,apparent_temperature,weather_code,wind_speed_10m,precipitation",
        "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code"})
    d = _get_json(f"https://api.open-meteo.com/v1/forecast?{q}")
    return {"current": d.get("current"), "daily": d.get("daily")}


if __name__ == "__main__":
    srv.run()
