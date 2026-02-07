#!/usr/bin/env python3
import os
import time
import re
import click
from dotenv import load_dotenv

from research.fetch import PageFetcher
from research.summarizers import get_summarizer

load_dotenv()


def tokens_for_length(label: str) -> int:
    return {"short": 120, "medium": 300, "long": 600}.get(label, 300)


def local_summarize(text: str, max_tokens: int = 250) -> str:
    # Very small heuristic summarizer when no model is available
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return "(no text)"
    # Take first N chars as context
    snippet = text[: max_tokens * 4]
    # Split into sentences and pick up to 3 for bullets
    sents = re.split(r'(?<=[.!?])\s+', snippet)
    bullets = sents[:3]
    bullets = [b.strip() for b in bullets if b.strip()]
    take = bullets[-1] if bullets else snippet[:120]
    out = "\n".join([f"- {b}" for b in bullets]) + "\n\nTakeaway: " + take
    return out


@click.command()
@click.argument("query", nargs=-1, required=True)
@click.option("--results", "num_results", default=5, help="How many search results to fetch")
@click.option(
    "--summary-length", "slen", type=click.Choice(["short", "medium", "long"]), default="medium"
)
@click.option("--debug", "debug", is_flag=True, default=False, help="Enable debug output")
@click.option("--no-model", "no_model", is_flag=True, default=False, help="Skip model APIs and use local summarizer")
def research(query, num_results, slen, debug, no_model):
    """Lightweight research CLI using DDGS (duckduckgo_search) and fallback to Bing."""
    q = " ".join(query)
    click.echo(f"Searching for: {q}")

    # try to import DDGS from the maintained package
    try:
        from ddgs import DDGS
    except Exception:
        DDGS = None

    links = []
    if DDGS:
        try:
            if debug:
                click.echo("[debug] using ddgs.DDGS.text backend")
            ddgs = DDGS()
            res = ddgs.text(q, max_results=num_results)
            if debug:
                click.echo(f"[debug] DDGS returned: {len(res) if res else 0}")
            for r in res or []:
                if isinstance(r, dict):
                    url = r.get("href") or r.get("link") or r.get("url") or r.get("domain")
                else:
                    url = str(r)
                if url and url.startswith("http") and url not in links:
                    links.append(url)
                if len(links) >= num_results:
                    break
        except Exception as e:
            if debug:
                click.echo(f"[debug] DDGS error: {e}")

    # fallback to Bing HTML search if no links
    if not links:
        try:
            import requests
            from bs4 import BeautifulSoup
            from urllib.parse import urlparse, parse_qs
            import base64

            def _decode_bing(href: str) -> str | None:
                # try to decode bing redirect wrappers containing a 'u' param
                try:
                    if 'u=' in href:
                        qs = parse_qs(urlparse(href).query).get('u')
                        if qs:
                            val = qs[0]
                            if val.startswith('a1'):
                                val2 = val[2:]
                            else:
                                val2 = val
                            dec = base64.urlsafe_b64decode(val2 + '==').decode('utf-8', errors='ignore')
                            if dec.startswith('http'):
                                return dec
                except Exception:
                    return None
                return None

            if debug:
                click.echo("[debug] falling back to Bing HTML parsing")
            r = requests.get("https://www.bing.com/search", params={"q": q}, timeout=15)
            r.raise_for_status()
            soup = BeautifulSoup(r.text, "html.parser")
            # try structured b_algo items
            for li in soup.find_all("li", class_="b_algo"):
                a = li.find("a", href=True)
                if a:
                    href = a["href"]
                    dec = _decode_bing(href)
                    candidate = dec or href
                    if candidate.startswith("http") and candidate not in links:
                        links.append(candidate)
                if len(links) >= num_results:
                    break
            # permissive decode of redirect wrappers
            if not links:
                for a in soup.find_all("a", href=True):
                    href = a["href"]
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
                    if len(links) >= num_results:
                        break
        except Exception as e:
            if debug:
                click.echo(f"[debug] Bing fallback error: {e}")

    if not links:
        click.echo("No results found.")
        return

    click.echo(f"Found {len(links)} links; fetching contents...")
    fetcher = PageFetcher()
    pages = []
    for i, url in enumerate(links, start=1):
        click.echo(f"[{i}/{len(links)}] {url}")
        txt = fetcher.fetch(url, debug=debug)
        pages.append((url, txt))
        time.sleep(0.2)

    summarizer = None if no_model else get_summarizer(preferred=None)
    if debug:
        click.echo(f"[debug] using summarizer: {'local' if summarizer is None else type(summarizer).__name__}")
    tokens = tokens_for_length(slen)

    click.echo("\n--- Per-page summaries ---")
    for url, text in pages:
        if not text:
            click.echo(f"\nURL: {url}\n(failed to fetch)\n")
            continue
        if summarizer:
            prompt = (
                "Summarize the following web page concisely. Include 3 key bullets and a one-sentence takeaway.\n\n"
                f"Content:\n{text}"
            )
            s = summarizer.summarize(prompt, max_tokens=tokens)
        else:
            s = local_summarize(text, max_tokens=tokens)
        click.echo(f"\nURL: {url}\n{s}\n")

    combined = "\n\n".join([f"URL: {u}\n{text}" for u, text in pages if text])
    click.echo("\n--- Overall synthesis ---")
    if summarizer and combined:
        overall_prompt = (
            "You are an expert researcher. Based on the following collected web pages, write a short synthesis (3-5 bullets) "
            "and recommended next steps for research.\n\n" + combined
        )
        synth = summarizer.summarize(overall_prompt, max_tokens=600)
    else:
        synth = local_summarize(combined, max_tokens=600)
    click.echo(synth)


if __name__ == "__main__":
    research()
