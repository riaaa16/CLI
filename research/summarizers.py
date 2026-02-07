from __future__ import annotations

from abc import ABC, abstractmethod
import os
import requests


class Summarizer(ABC):
    @abstractmethod
    def summarize(self, prompt: str, max_tokens: int) -> str:
        """Return a summary for the prompt."""
        raise NotImplementedError


class OpenAISummarizer(Summarizer):
    def __init__(self, api_key: str, model: str | None = None):
        self.api_key = api_key
        self.model = model or os.getenv("OPENAI_MODEL", "gpt-3.5-turbo")

    def summarize(self, prompt: str, max_tokens: int = 250) -> str:
        # Prefer the modern OpenAI client when available.
        try:
            from openai import OpenAI

            client = OpenAI(api_key=self.api_key)
            messages = [
                {"role": "system", "content": "You are a helpful assistant that summarizes web content."},
                {"role": "user", "content": prompt},
            ]
            resp = client.chat.completions.create(
                model=self.model,
                messages=messages,
                max_tokens=max_tokens,
                temperature=0.2,
            )
            return (resp.choices[0].message.content or "").strip() or str(resp)
        except Exception:
            pass

        # Fallback to legacy openai package interface.
        try:
            import openai
        except Exception:
            return "(openai library missing)"

        if not self.api_key:
            return "(OPENAI_API_KEY not set)"

        openai.api_key = self.api_key
        messages = [
            {"role": "system", "content": "You are a helpful assistant that summarizes web content."},
            {"role": "user", "content": prompt},
        ]

        try:
            resp = openai.ChatCompletion.create(
                model=self.model,
                messages=messages,
                max_tokens=max_tokens,
                temperature=0.2,
            )
            return resp["choices"][0]["message"]["content"].strip()
        except Exception as e:
            return f"(openai error: {e})"


class GeminiSummarizer(Summarizer):
    def __init__(self, api_key: str, model: str | None = None):
        self.api_key = api_key
        # Default to a currently-available model name.
        self.model = model or os.getenv("GEMINI_MODEL") or "gemini-2.5-flash"

    def _redact(self, url: str) -> str:
        if not self.api_key:
            return url
        return url.replace(f"key={self.api_key}", "key=REDACTED")

    def generate_content(self, parts: list[dict], max_tokens: int = 300) -> str:
        """Call Gemini generateContent with arbitrary parts (supports inline_data images)."""
        if not self.api_key:
            return "(GEMINI_API_KEY not set)"

        body = {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {"temperature": 0.2, "maxOutputTokens": max_tokens},
        }

        endpoints = [
            f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent?key={self.api_key}",
            f"https://generativelanguage.googleapis.com/v1/models/{self.model}:generateContent?key={self.api_key}",
        ]

        last_err: str | None = None
        for endpoint in endpoints:
            try:
                r = requests.post(endpoint, json=body, timeout=45)
            except Exception as e:
                last_err = f"request error for {self._redact(endpoint)}: {e}"
                continue

            if r.status_code == 200:
                try:
                    j = r.json()
                except Exception:
                    return r.text or "(empty response)"

                try:
                    candidates = j.get("candidates") or []
                    if candidates:
                        content = candidates[0].get("content") or {}
                        out_parts = content.get("parts") or []
                        texts = [p.get("text", "") for p in out_parts if isinstance(p, dict)]
                        out = "".join(texts).strip()
                        if out:
                            return out
                except Exception:
                    pass
                return str(j)

            try:
                body_text = r.text or ""
            except Exception:
                body_text = "(failed to read response body)"
            last_err = f"HTTP {r.status_code} from {self._redact(endpoint)}: {body_text}"

        return f"(gemini error: {last_err})"

    def summarize(self, prompt: str, max_tokens: int = 300) -> str:
        return self.generate_content(parts=[{"text": prompt}], max_tokens=max_tokens)


def get_summarizer(preferred: str | None = None) -> Summarizer | None:
    """Return an initialized summarizer based on env vars and preference."""
    openai_key = os.getenv("OPENAI_API_KEY")
    gemini_key = os.getenv("GEMINI_API_KEY")

    if preferred == "openai":
        return OpenAISummarizer(openai_key) if openai_key else None
    if preferred == "gemini":
        return GeminiSummarizer(gemini_key) if gemini_key else None

    # Auto-detect
    if openai_key:
        return OpenAISummarizer(openai_key)
    if gemini_key:
        return GeminiSummarizer(gemini_key)
    return None
