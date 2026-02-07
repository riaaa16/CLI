from bs4 import BeautifulSoup
import requests
import re
import os
from urllib.parse import urljoin, urlparse, unquote


class PageFetcher:
    """Fetch a page and extract readable text."""

    def __init__(self, headers=None, timeout: int = 15, max_chars: int = 10000):
        self.headers = headers or {
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/112.0.0.0 Safari/537.36",
            "Accept-Language": "en-US,en;q=0.9",
            "Referer": "https://www.google.com/",
        }
        self.timeout = timeout
        self.max_chars = max_chars

    def fetch(self, url: str, debug: bool = False) -> str:
        try:
            r = requests.get(url, headers=self.headers, timeout=self.timeout)
            r.raise_for_status()
        except Exception as e:
            if debug:
                print(f"[debug] fetch error for {url}: {e}")
            return ""
        soup = BeautifulSoup(r.text, "html.parser")
        for s in soup(["script", "style", "noscript"]):
            s.extract()
        text = soup.get_text(separator=" ")
        text = re.sub(r"\s+", " ", text).strip()
        if debug:
            print(f"[debug] fetched {len(text)} chars from {url} (truncated to {self.max_chars})")
        return text[: self.max_chars]

    def fetch_assets(self, url: str, out_dir: str, max_assets: int = 20, debug: bool = False):
        """Download images and video sources from the page and return list of assets.

        Returns list of dicts: {'type': 'image'|'video', 'url': original_url, 'file': local_path, 'mime': mime_type}
        """
        assets = []
        try:
            r = requests.get(url, headers=self.headers, timeout=self.timeout)
            r.raise_for_status()
        except Exception as e:
            if debug:
                print(f"[debug] asset fetch page error for {url}: {e}")
            return assets
        soup = BeautifulSoup(r.text, "html.parser")
        candidates = []
        # images
        for img in soup.find_all("img"):
            src = img.get("src") or img.get("data-src") or img.get("data-lazy-src")
            if src:
                candidates.append(("image", src))
        # videos and sources
        for vid in soup.find_all(["video", "source"]):
            src = vid.get("src") or vid.get("data-src")
            if src:
                candidates.append(("video", src))

        if not candidates:
            return assets

        os.makedirs(out_dir, exist_ok=True)
        seen = set()
        count = 0
        for typ, src in candidates:
            if count >= max_assets:
                break
            full = src
            if not full.startswith("http"):
                full = urljoin(url, src)
            # normalize
            if full in seen:
                continue
            seen.add(full)
            # derive filename
            path = urlparse(full).path
            name = os.path.basename(unquote(path)) or f"asset-{count}"
            # ensure extension
            if "." not in name:
                if typ == "image":
                    name += ".jpg"
                else:
                    name += ".mp4"
            local = os.path.join(out_dir, f"{count:03d}-{name}")
            try:
                resp = requests.get(full, headers=self.headers, timeout=self.timeout, stream=True)
                resp.raise_for_status()
                with open(local, "wb") as fh:
                    for chunk in resp.iter_content(chunk_size=8192):
                        if not chunk:
                            continue
                        fh.write(chunk)
                mime = (resp.headers.get("content-type") or "").split(";")[0].strip().lower()
                assets.append({"type": typ, "url": full, "file": local, "mime": mime})
                count += 1
                if debug:
                    print(f"[debug] downloaded asset {full} -> {local}")
            except Exception as e:
                if debug:
                    print(f"[debug] failed to download asset {full}: {e}")
                continue
        return assets
