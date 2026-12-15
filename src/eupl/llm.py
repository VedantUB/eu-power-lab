"""The single entry point for every LLM call in the project.

One wrapper keeps three things the same for every caller: answers are cached on disk (a rerun
never pays twice and results are reproducible), failures are retried with backoff, and each
call is logged with its prompt version and token counts. Prompt and answer text are never
logged: some source texts name people.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from dataclasses import dataclass

log = logging.getLogger("eupl.llm")


class Declined(RuntimeError):
    """The provider refused the request; retrying the same request will not help."""


@dataclass(frozen=True)
class Answer:
    """One model answer with its token counts; ``cached`` is True if read from disk."""

    text: str
    input_tokens: int
    output_tokens: int
    cached: bool


class LLM:
    """Provider switch + disk cache + retries.

    Parameters
    ----------
    cfg : Config
        Project config; uses the ``llm`` block and ``paths.llm_cache``.
    """

    def __init__(self, cfg):
        self.c = cfg["llm"]
        self.cache = cfg.path("llm_cache")
        self.cache.mkdir(parents=True, exist_ok=True)
        self._client = None  # created on first live call, so cached runs need no key

    @property
    def model(self) -> str:
        """Model of the active provider (each provider names its models differently)."""
        return self.c["model"] if self.c["provider"] == "gemini" else self.c["anthropic_model"]

    def _key(self, prompt: str, system: str | None) -> str:
        """Cache key: everything that can change the answer (provider, model, settings, text)."""
        blob = json.dumps([self.c["provider"], self.model, self.c["temperature"],
                           system, prompt])  # fmt: skip
        return hashlib.sha256(blob.encode()).hexdigest()[:24]

    def _call_gemini(self, prompt: str, system: str | None) -> Answer:
        from google import genai  # imported here: tests and cached runs need no SDK call
        from google.genai import types

        if self._client is None:
            # The key comes from .env via load_config; it is never logged or printed.
            self._client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
        r = self._client.models.generate_content(
            model=self.model,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=system,
                temperature=self.c["temperature"],
                # No tools are passed, so automatic function calling has nothing to do.
                automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            ),
        )
        u = r.usage_metadata
        return Answer(r.text or "", u.prompt_token_count or 0, u.candidates_token_count or 0,
                      False)  # fmt: skip

    def _call_anthropic(self, prompt: str, system: str | None) -> Answer:
        import anthropic  # imported here for the same reason as the Gemini SDK

        if self._client is None:
            # Credentials resolve from the environment (ANTHROPIC_API_KEY or an `ant auth
            # login` profile). max_retries=0: our own loop below retries, so the SDK must not
            # retry as well (that would multiply the waits).
            self._client = anthropic.Anthropic(max_retries=0)
        r = self._client.beta.messages.create(
            model=self.model,
            max_tokens=16000,  # room for thinking plus one JSON answer, so it is never cut off
            system=system or anthropic.omit,
            messages=[{"role": "user", "content": prompt}],
            # Opus 5.5 rejects temperature and always thinks; low effort keeps a simple
            # extraction cheap and fast. The answers are cached, so reruns stay identical.
            output_config={"effort": self.c.get("anthropic_effort", "low")},
            # If a safety classifier declines, the API reruns the request on a fallback model
            # inside the same call instead of returning nothing.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        if r.stop_reason == "refusal":
            raise Declined("request declined by the provider")  # not transient: no retry
        text = "".join(b.text for b in r.content if b.type == "text")
        return Answer(text, r.usage.input_tokens, r.usage.output_tokens, False)

    def complete(self, prompt: str, prompt_version: str, system: str | None = None) -> Answer:
        """Return the model's answer to ``prompt``, from the cache when possible.

        Parameters
        ----------
        prompt : str
            The user message.
        prompt_version : str
            Name of the prompt template (e.g. ``translate_v1``); logged, and part of the
            cached record, so results can be traced to the prompt that produced them.
        system : str, optional
            System instruction.
        """
        key = self._key(prompt, system)
        path = self.cache / f"{key}.json"
        if path.exists():
            d = json.loads(path.read_text(encoding="utf-8"))
            log.info("%s cache hit %s", prompt_version, key)
            return Answer(d["text"], d["input_tokens"], d["output_tokens"], True)
        call = {"gemini": self._call_gemini, "anthropic": self._call_anthropic}.get(
            self.c["provider"])  # fmt: skip
        if call is None:
            raise ValueError(f"unknown llm provider {self.c['provider']!r}")
        for attempt in range(self.c["max_retries"] + 1):
            try:
                ans = call(prompt, system)
                break
            except Declined:
                raise
            except Exception as e:
                # Retry only what can pass by itself: rate limits (429), server errors (5xx)
                # and network errors (no code). Other 4xx (bad model, bad key) fail at once.
                # Gemini errors carry .code, Anthropic errors .status_code.
                code = getattr(e, "code", None) or getattr(e, "status_code", None)
                transient = code is None or code == 429 or (isinstance(code, int) and code >= 500)
                if not transient or attempt == self.c["max_retries"]:
                    raise
                wait = self.c["backoff_seconds"] * 2**attempt
                # Only the error type is logged: messages can echo the request text.
                log.warning("%s attempt %d failed (%s); retry in %d s",
                            prompt_version, attempt + 1, type(e).__name__, wait)  # fmt: skip
                time.sleep(wait)
        path.write_text(json.dumps({"prompt_version": prompt_version, "model": self.model,
                                    "text": ans.text, "input_tokens": ans.input_tokens,
                                    "output_tokens": ans.output_tokens},
                                   ensure_ascii=False), encoding="utf-8")  # fmt: skip
        log.info("%s %s: %d in / %d out tokens", prompt_version, self.model,
                 ans.input_tokens, ans.output_tokens)  # fmt: skip
        return ans
