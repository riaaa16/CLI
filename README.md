# IS322 Research CLI

Simple CLI to perform quick web research: searches DuckDuckGo, fetches pages, and summarizes using OpenAI or Gemini.

Usage

1. Put your keys in `.env` at the project root:

```
OPENAI_API_KEY=sk-...
GEMINI_API_KEY=...
```

2. Install dependencies:

```bash
python -m pip install -r requirements.txt
```

3. Run a research query:

Recommended (use the virtual environment):

```bash
# create and activate virtualenv (only once)
python -m venv venv
source venv/bin/activate

# install requirements into the venv
pip install -r requirements.txt

# run the original CLI (auto-selects OPENAI or GEMINI if set)
python cli.py research "climate change impacts" --results 5 --summary-length short

# or use the new robust CLI with local summarizer fallback
python research_cli.py "climate change impacts" --results 5 --summary-length short

# helpful debug/testing flags
# show debug logs while running
python research_cli.py "climate change impacts" --results 5 --summary-length short --debug

# run without calling model APIs (local summarizer only)
python research_cli.py "climate change impacts" --results 5 --summary-length short --no-model
```

The tool will auto-select `OPENAI_API_KEY` if present, otherwise `GEMINI_API_KEY`.

Commands
--------

Here are the primary commands and flags you can use:

- Activate your virtual environment (example):

	```bash
	source venv/bin/activate
	```

- Install dependencies:

	```bash
	pip install -r requirements.txt
	```

- Run the main CLI (auto-selects provider from `.env`):

	```bash
	python cli.py research "<query>" --results 5 --summary-length short --debug --out-dir briefs
	```

- Run the robust research CLI (has local summarizer fallback):

	```bash
	python research_cli.py "<query>" --results 5 --summary-length short --debug
	```

- Run without calling model APIs (local summarizer only):

	```bash
	python research_cli.py "<query>" --results 5 --summary-length short --no-model
	```

Notes

- This is a minimal research helper — results depend on web access and the provider APIs.
- DuckDuckGo scraping is used for searches (no API key required). If you need a different search provider, replace `search_duckduckgo`.
- A separate `research_cli.py` exists with more robust fallbacks and a `--no-model` option.
- If you want to use OpenAI model summaries, ensure `OPENAI_API_KEY` is set in `.env`. Note: older code uses the legacy OpenAI library calls; you may need to pin `openai==0.28` or update `research/summarizers.py` to the new OpenAI 1.0+ interface.
