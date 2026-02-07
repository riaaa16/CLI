from bs4 import BeautifulSoup
import requests
from urllib.parse import urlsplit, parse_qs, unquote

_DDGS = None
try:
    # prefer the maintained package top-level symbol
    from ddgs import DDGS as _DDGS
except Exception:
    _DDGS = None


class DuckDuckGoSearcher:
    """Search DuckDuckGo and return a list of result URLs."""

    def __init__(self, headers=None, timeout: int = 15):
        self.headers = headers or {
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/112.0.0.0 Safari/537.36",
            "Accept-Language": "en-US,en;q=0.9",
            "Referer": "https://duckduckgo.com/",
        }
        self.timeout = timeout

    def search(self, query: str, max_results: int = 5, debug: bool = False):
        links = []
        # Prefer using the ddgs package when available (more reliable)
        if _DDGS:
            if debug:
                print("[debug] ddgs (DDGS) is available; calling package API")
            try:
                ddgs = _DDGS()
                res = ddgs.text(query, max_results=max_results)
                if debug:
                    try:
                        print(f"[debug] ddgs returned raw results length: {len(res)}")
                    except Exception:
                        print(f"[debug] ddgs returned type: {type(res)}")
                for r in res or []:
                    url = None
                    if isinstance(r, dict):
                        # known keys include 'href', 'link', 'url'
                        url = r.get("href") or r.get("link") or r.get("url") or r.get("domain")
                    else:
                        url = str(r)
                    if url and url.startswith("http") and url not in links:
                        links.append(url)
                    if len(links) >= max_results:
                        break
                if links:
                    if debug:
                        print(f"[debug] duckduckgo_search extracted {len(links)} links")
                    return links[:max_results]
            except Exception as e:
                if debug:
                    print(f"[debug] duckduckgo_search (DDGS) error: {e}")

        url = "https://duckduckgo.com/html/"
        params = {"q": query}
        r = requests.get(url, params=params, headers=self.headers, timeout=self.timeout)
        r.raise_for_status()
        if debug:
            snippet = r.text[:2000].replace('\n', ' ')
            print(f"[debug] response snippet: {snippet}")
        soup = BeautifulSoup(r.text, "html.parser")
        links = []
        raw_hrefs = []
        for a in soup.find_all("a", href=True):
            href = a["href"]
            raw_hrefs.append(href)
            # DuckDuckGo sometimes uses redirect links like /l/?kh=1&uddg=https%3A%2F%2Fexample.com
            if href.startswith("/l/?kh="):
                qs = urlsplit(href).query
                params = parse_qs(qs)
                uddg = params.get("uddg", [None])[0]
                if uddg:
                    real = unquote(uddg)
                    if real.startswith("http") and "duckduckgo.com" not in real and real not in links:
                        links.append(real)
                continue
            if href.startswith("http") and "duckduckgo.com" not in href:
                if href not in links:
                    links.append(href)
            if len(links) >= max_results:
                break
        if debug:
            print("[debug] raw hrefs found:")
            for h in raw_hrefs[:50]:
                print(h)
            print(f"[debug] extracted {len(links)} candidate links")

        # Retry with alternate HTML host if no links found — some DDG instances respond differently
        if not links:
            alt_url = "https://html.duckduckgo.com/html/"
            try:
                r2 = requests.get(alt_url, params=params, headers=self.headers, timeout=self.timeout)
                r2.raise_for_status()
                if debug:
                    print("[debug] retrying with alternate host\n" + r2.text[:2000].replace('\n', ' '))
                soup2 = BeautifulSoup(r2.text, "html.parser")
                for a in soup2.find_all("a", href=True):
                    href = a["href"]
                    if href.startswith("/l/?kh="):
                        qs = urlsplit(href).query
                        params2 = parse_qs(qs)
                        uddg = params2.get("uddg", [None])[0]
                        if uddg:
                            real = unquote(uddg)
                            if real.startswith("http") and "duckduckgo.com" not in real and real not in links:
                                links.append(real)
                        continue
                    if href.startswith("http") and "duckduckgo.com" not in href:
                        if href not in links:
                            links.append(href)
                    if len(links) >= max_results:
                        break
            except Exception:
                if debug:
                    print("[debug] alternate host request failed")
        # If still no links, fall back to Bing search
        if not links:
            try:
                bing_url = "https://www.bing.com/search"
                r3 = requests.get(bing_url, params={"q": query}, headers=self.headers, timeout=self.timeout)
                r3.raise_for_status()
                if debug:
                    print("[debug] Bing response snippet:\n" + r3.text[:1000].replace('\n', ' '))
                soup3 = BeautifulSoup(r3.text, "html.parser")
                if debug:
                    print("[debug] first 40 bing anchors:")
                    for a in soup3.find_all('a', href=True)[:40]:
                        print(a['href'])
                # Prefer structured results, fall back to collecting external hrefs
                found = 0
                for li in soup3.find_all("li", class_="b_algo"):
                    a = li.find("a", href=True)
                    if a:
                        href = a["href"]
                        if href.startswith("http") and href not in links:
                            links.append(href)
                            found += 1
                    if found >= max_results:
                        break
                if not links:
                    # permissive fallback: try to decode Bing redirect wrappers (u= param)
                    from urllib.parse import urlparse, parse_qs
                    import base64

                    for a in soup3.find_all("a", href=True):
                        href = a["href"]
                        # detect bing redirect with 'u' parameter
                        if "u=" in href:
                            qs = parse_qs(urlparse(href).query).get("u")
                            if qs:
                                val = qs[0]
                                if val.startswith("a1"):
                                    val2 = val[2:]
                                else:
                                    val2 = val
                                try:
                                    dec = base64.urlsafe_b64decode(val2 + "==").decode("utf-8", errors="ignore")
                                    if dec.startswith("http") and dec not in links:
                                        links.append(dec)
                                except Exception:
                                    pass
                        elif href.startswith("http") and "bing.com" not in href and href not in links:
                            links.append(href)
                        if len(links) >= max_results:
                            break
            except Exception:
                if debug:
                    print("[debug] Bing fallback failed")
        return links[:max_results]
