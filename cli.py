import os
import time
import re
import base64
import click
from dotenv import load_dotenv

from research.search import DuckDuckGoSearcher
from research.fetch import PageFetcher
from research.summarizers import get_summarizer

load_dotenv()


def tokens_for_length(label: str) -> int:
    return {"short": 120, "medium": 300, "long": 600}.get(label, 300)


def _sanitize_filename(s: str) -> str:
    s = s.lower()
    s = re.sub(r"[^a-z0-9]+", "-", s)
    s = s.strip("-")
    return s[:120]


def _ensure_outdir(path: str):
    os.makedirs(path, exist_ok=True)


def _extract_takeaways(summary: str):
    """Return (bullets list, takeaway string) extracted from a freeform summary."""
    if not summary:
        return [], ""
    # extract bullet lines that start with -, •, or *
    bullets = re.findall(r'^[\-\u2022\*]\s*(.+)$', summary, flags=re.M)
    if not bullets:
        # try numbered bullets like '1.' or '1)'
        bullets = re.findall(r'^[0-9]+[\.)]\s*(.+)$', summary, flags=re.M)
    # find a line starting with 'Takeaway:' (case-insensitive)
    takeaway = ""
    m = re.search(r'(?mi)^takeaway:?[ \-–—]?\s*(.+)$', summary)
    if m:
        takeaway = m.group(1).strip()
    else:
        # try common labels
        m2 = re.search(r'(?mi)^(?:conclusion|recommendation|summary|key takeaways)[:\-]?\s*(.+)$', summary)
        if m2:
            takeaway = m2.group(1).strip()
    if not takeaway:
        # fallback: use last sentence (or first if that's short)
        s = summary.strip()
        if s:
            sentences = re.split(r'(?<=[.!?])\s+', s)
            if len(sentences) == 1:
                takeaway = sentences[0].strip()
            else:
                takeaway = sentences[-1].strip()
    return bullets, takeaway


@click.group()
def cli():
    """Simple research CLI."""
    pass


@cli.command()
@click.argument("query", nargs=-1, required=True)
@click.option(
    "--provider",
    type=click.Choice(["openai", "gemini"]),
    default=None,
    help="Model provider to use (auto-detected by env)",
)
@click.option("--results", "num_results", default=5, help="How many search results to fetch")
@click.option(
    "--summary-length", "slen", type=click.Choice(["short", "medium", "long"]), default="medium"
)
@click.option("--debug", "debug", is_flag=True, default=False, help="Enable debug output")
@click.option("--out-dir", "out_dir", default="briefs", help="Directory to save research briefs")
def research(query, provider, num_results, slen, debug, out_dir):
    """Conduct web research for QUERY and summarize results.

    Example: python cli.py research "climate change effects"
    """
    q = " ".join(query)
    click.echo(f"Searching DuckDuckGo for: {q}")

    _ensure_outdir(out_dir)

    searcher = DuckDuckGoSearcher()
    fetcher = PageFetcher()

    links = []
    # Try using duckduckgo_search DDGS.text first (more reliable), then fall back
    try:
        from ddgs import DDGS
        if debug:
            click.echo("[debug] trying ddgs.DDGS.text for search")
        ddgs = DDGS()
        res = ddgs.text(q, max_results=num_results)
        for r in res or []:
            url = None
            if isinstance(r, dict):
                url = r.get("href") or r.get("link") or r.get("url") or r.get("domain")
            else:
                url = str(r)
            if url and url.startswith("http") and url not in links:
                links.append(url)
            if len(links) >= num_results:
                break
        if debug:
            click.echo(f"[debug] ddgs returned {len(links)} links")
    except Exception:
        links = []

    if not links:
        links = searcher.search(q, max_results=num_results, debug=debug)
    if not links:
        click.echo("No results found.")
        return

    click.echo(f"Found {len(links)} links; fetching contents...")
    pages = []
    pages_assets = {}
    for i, url in enumerate(links, start=1):
        click.echo(f"[{i}/{len(links)}] {url}")
        txt = fetcher.fetch(url, debug=debug)
        pages.append((url, txt))
        # fetch assets for this page into per-run assets dir
        # assets stored under out_dir/assets/<base_name>/
        # base_name isn't defined yet; create temporary assets folder per-run timestamp later
        pages_assets[url] = []
        time.sleep(0.3)

    summarizer = get_summarizer(preferred=provider)
    if debug:
        click.echo(f"Using summarizer: {type(summarizer).__name__ if summarizer else None}")
        click.echo(f"OPENAI_API_KEY set: {bool(os.getenv('OPENAI_API_KEY'))}, GEMINI_API_KEY set: {bool(os.getenv('GEMINI_API_KEY'))}")
    if summarizer is None:
        click.echo("No provider API key found. Set OPENAI_API_KEY or GEMINI_API_KEY in .env")
        return

    tokens = tokens_for_length(slen)

    per_page_texts = []
    for url, text in pages:
        if not text:
            if debug:
                click.echo(f"[warning] failed to fetch {url}")
            per_page_texts.append((url, ""))
            continue
        prompt = (
            "Summarize the following web page concisely. Include 3 key bullets and a one-sentence takeaway.\n\n"
            f"Content:\n{text}"
        )
        s = summarizer.summarize(prompt, max_tokens=tokens)
        if debug:
            click.echo(f"[debug] summarized {url}")
        per_page_texts.append((url, s))

    # Download assets for each page into a run-scoped assets folder
    timestamp = time.strftime("%Y%m%d-%H%M%S")
    base_name = f"{timestamp}-{_sanitize_filename(q)}"
    assets_dir = os.path.join(out_dir, "assets", base_name)
    all_assets = []
    for url, _ in pages:
        try:
            a = fetcher.fetch_assets(url, assets_dir, debug=debug)
            pages_assets[url] = a
            all_assets.extend(a)
        except Exception as e:
            if debug:
                click.echo(f"[debug] fetch_assets error for {url}: {e}")

    # Save per-page briefs (no overall synthesis)
    per_page_file = os.path.join(out_dir, base_name + "-per-page.txt")
    try:
        with open(per_page_file, "w", encoding="utf-8") as f:
            for url, summary in per_page_texts:
                f.write(f"URL: {url}\n")
                bullets, takeaway = _extract_takeaways(summary)
                f.write("Key takeaways:\n")
                if bullets:
                    for b in bullets:
                        f.write(f"- {b}\n")
                elif takeaway:
                    f.write(f"- {takeaway}\n")
                else:
                    f.write("- (no takeaways extracted)\n")
                f.write("\nOriginal summary:\n")
                f.write(summary + "\n\n")
        click.echo(f"Saved brief: {per_page_file}")
    except Exception as e:
        click.echo(f"Failed to save briefs: {e}")

    # Send assets + page summaries to Gemini for review (if available)
    gemini_key = os.getenv("GEMINI_API_KEY")
    if gemini_key:
        gemini = get_summarizer(preferred="gemini")
        if gemini:
            reviews_dir = os.path.join(out_dir, "reviews")
            os.makedirs(reviews_dir, exist_ok=True)

            # Build multimodal parts: one big text prompt + a few inline images.
            review_prompt_lines = [
                "You are an expert reviewer. Review the following pages and associated downloaded assets.",
                "For each page, provide: (1) a short assessment of credibility, (2) whether assets appear authentic/relevant, and (3) any concerns.",
                "If any images are attached below, explicitly reference them in your feedback.",
                "\nPages, summaries, and asset inventory:\n",
            ]

            image_assets = []
            for url, summary in per_page_texts:
                review_prompt_lines.append(f"URL: {url}\nSummary:\n{summary}\n")
                assets = pages_assets.get(url, [])
                if assets:
                    review_prompt_lines.append("Assets:\n")
                    for a in assets:
                        review_prompt_lines.append(f"- {a.get('type')}: {a.get('url')} -> local: {a.get('file')}\n")
                        mime = (a.get("mime") or "").split(";")[0].strip().lower()
                        if mime.startswith("image/"):
                            image_assets.append(a)
                else:
                    review_prompt_lines.append("Assets: none\n")
                review_prompt_lines.append("\n---\n")

            review_prompt = "\n".join(review_prompt_lines)
            parts = [{"text": review_prompt}]

            # Attach a small number of images to keep payload reasonable.
            max_inline_images = 3
            max_inline_bytes = 1_500_000
            attached = 0
            for a in image_assets:
                if attached >= max_inline_images:
                    break
                local_path = a.get("file")
                if not local_path or not os.path.exists(local_path):
                    continue
                try:
                    size = os.path.getsize(local_path)
                except Exception:
                    size = 0
                if size <= 0 or size > max_inline_bytes:
                    continue

                mime = (a.get("mime") or "").split(";")[0].strip().lower() or "image/jpeg"
                # Skip SVGs (often unsupported as inline image data)
                if mime == "image/svg+xml":
                    continue

                try:
                    with open(local_path, "rb") as imgf:
                        data_b64 = base64.b64encode(imgf.read()).decode("ascii")
                except Exception:
                    continue

                parts.append({"text": f"Attached image from {a.get('url')} (local: {local_path})"})
                parts.append({"inlineData": {"mimeType": mime, "data": data_b64}})
                attached += 1

            # Additionally, do explicit per-image review calls so the final review
            # can reference concrete observations from the attached assets.
            image_reviews = []
            if hasattr(gemini, "generate_content"):
                reviewed = 0
                for a in image_assets:
                    if reviewed >= max_inline_images:
                        break
                    local_path = a.get("file")
                    if not local_path or not os.path.exists(local_path):
                        continue
                    try:
                        size = os.path.getsize(local_path)
                    except Exception:
                        size = 0
                    if size <= 0 or size > max_inline_bytes:
                        continue
                    mime = (a.get("mime") or "").split(";")[0].strip().lower() or "image/jpeg"
                    if mime == "image/svg+xml":
                        continue
                    try:
                        with open(local_path, "rb") as imgf:
                            data_b64 = base64.b64encode(imgf.read()).decode("ascii")
                    except Exception:
                        continue

                    img_parts = [
                        {
                            "text": (
                                "You are reviewing a downloaded web image asset.\n"
                                "- Describe what the image contains.\n"
                                "- Assess authenticity (signs of editing, stock imagery, UI screenshots, watermarks).\n"
                                "- Assess relevance to the page/topic.\n"
                                "Return 4-6 concise bullets.\n\n"
                                f"Source URL: {a.get('url')}\nLocal file: {local_path}"
                            )
                        },
                        {"inlineData": {"mimeType": mime, "data": data_b64}},
                    ]
                    try:
                        img_review = gemini.generate_content(parts=img_parts, max_tokens=700)
                        image_reviews.append(
                            {
                                "url": a.get("url"),
                                "file": local_path,
                                "mime": mime,
                                "review": img_review,
                            }
                        )
                        reviewed += 1
                    except Exception:
                        continue
            try:
                if hasattr(gemini, "generate_content"):
                    # If we managed to get per-image observations, inject them into the main prompt.
                    if image_reviews:
                        extra_lines = ["\n\nImage-by-image observations (from Gemini vision):\n"]
                        for ir in image_reviews:
                            extra_lines.append(
                                f"Image: {ir.get('url')} (local: {ir.get('file')}, {ir.get('mime')})\n{ir.get('review')}\n"
                            )
                        parts[0]["text"] = parts[0]["text"] + "\n" + "\n".join(extra_lines)

                    review = gemini.generate_content(parts=parts, max_tokens=1800)
                else:
                    review = gemini.summarize(review_prompt, max_tokens=1200)
                review_file = os.path.join(reviews_dir, base_name + "-gemini-review.txt")
                with open(review_file, "w", encoding="utf-8") as rf:
                    if image_reviews:
                        rf.write("Image-by-image observations (from Gemini vision):\n\n")
                        for ir in image_reviews:
                            rf.write(f"Image: {ir.get('url')}\nLocal: {ir.get('file')}\nMIME: {ir.get('mime')}\n")
                            rf.write(ir.get("review") or "")
                            rf.write("\n\n---\n\n")
                        rf.write("\nFinal combined review:\n\n")
                    rf.write(review)
                click.echo(f"Saved Gemini review: {review_file}")
            except Exception as e:
                click.echo(f"Gemini review failed: {e}")
        else:
            if debug:
                click.echo("[debug] GEMINI_API_KEY set but gemini summarizer not available")
    else:
        if debug:
            click.echo("[debug] GEMINI_API_KEY not set; skipping gemini review")


if __name__ == "__main__":
    cli()
