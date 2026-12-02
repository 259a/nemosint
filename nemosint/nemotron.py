"""NVIDIA NIM publication catalog selection."""
from contextlib import asynccontextmanager
import inspect
import json
import re
from typing import Any, AsyncIterator
from urllib.parse import urlparse

from openai import APIStatusError, AsyncOpenAI

from .config import BOLT_MODEL, LIGHTNING_MODEL, MODEL_EFFORTS, NemOSINTConfig
from .public_search import PUBLIC_SEARCH_SKILLS

_THINK_RE = re.compile(r"<think>.*?</think>", flags=re.DOTALL | re.IGNORECASE)


def _strip_thinking(text: str) -> str:
    """Remove reasoning tags and outer whitespace."""
    return _THINK_RE.sub("", text or "").strip()


def _extract_message_text(content: Any) -> str:
    """Normalize string or multipart assistant message content into text."""
    if not content:
        return ""
    if isinstance(content, list):
        return "".join(
            part.get("text", "") if isinstance(part, dict) else str(part) for part in content
        )
    return str(content)


def _is_local_url(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return host in {"localhost", "127.0.0.1", "0.0.0.0", "::1"}


class NemotronClient:
    def __init__(self, config: NemOSINTConfig, client: Any = None) -> None:
        self.config = config
        self._injected_client = client
        self.planning_notice: str | None = None

    def _has_usable_endpoint(self) -> bool:
        if self._injected_client is not None:
            return True
        if self.config.nemotron_api_key:
            return True
        if self.config.nemotron_provider == "ollama":
            return True
        return self.config.nemotron_provider == "custom" and _is_local_url(
            self.config.nemotron_base_url
        )

    @asynccontextmanager
    async def _open_client(self, timeout: float | None = None) -> AsyncIterator[Any]:
        if self._injected_client is not None:
            yield self._injected_client
            return

        client = AsyncOpenAI(
            api_key=self.config.nemotron_api_key or "ollama",
            base_url=self.config.nemotron_base_url,
            timeout=timeout if timeout is not None else self.config.request_timeout,
            max_retries=1,
        )
        try:
            yield client
        finally:
            close_fn = getattr(client, "close", None)
            if close_fn is not None:
                res = close_fn()
                if inspect.isawaitable(res):
                    await res

    async def _chat(
        self, system: str, user: str, *, temperature: float = 0.2, max_tokens: int = 1200
    ) -> str:
        # Reasoning Nemotron models often take >15s for entity extraction and brief synthesis.
        llm_timeout = max(self.config.request_timeout, 45.0)
        async with self._open_client(timeout=llm_timeout) as client:
            resp = await client.chat.completions.create(
                model=self.config.nemotron_model,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                temperature=temperature,
                **self._completion_options(max_tokens),
            )
        return _strip_thinking(_extract_message_text(resp.choices[0].message.content))

    def _completion_options(self, answer_tokens: int) -> dict[str, Any]:
        """Reserve space for the answer and use the selected model's reasoning controls."""
        cfg = self.config
        model = cfg.nemotron_model
        options: dict[str, Any] = {"max_tokens": answer_tokens}
        if cfg.nemotron_provider != "nvidia" or model not in MODEL_EFFORTS:
            return options

        effort = cfg.reasoning_effort
        levels = MODEL_EFFORTS[model]
        if levels and effort not in levels:
            effort = levels[0]
        budget = {"low": 512, "medium": 2048, "high": 8192}[effort]
        if cfg.reasoning_enabled:
            options["max_tokens"] += budget if levels else 4096
        if model in (LIGHTNING_MODEL, BOLT_MODEL):
            extra: dict[str, Any] = {"chat_template_kwargs": {"enable_thinking": cfg.reasoning_enabled}}
            if model == LIGHTNING_MODEL and cfg.reasoning_enabled:
                extra["reasoning_budget"] = budget
            options["extra_body"] = extra
        else:
            options["reasoning_effort"] = effort if cfg.reasoning_enabled else "none"
        return options

    async def choose_public_skills(self, topic: str) -> tuple[list[str], bool]:
        """Select public publication catalogs using a fixed vocabulary."""
        self.planning_notice = None
        fallback = list(PUBLIC_SEARCH_SKILLS)
        if not self._has_usable_endpoint():
            return fallback, False
        system = (
            "Select the publication catalogs relevant to the supplied topic. "
            f"Allowed catalog names are {', '.join(PUBLIC_SEARCH_SKILLS)}. "
            'Return only JSON of the form {"skills": ["papers"]}.'
        )
        try:
            reply = await self._chat(system, topic, max_tokens=128)
            payload = json.loads(reply)
            choices = payload["skills"]
            if isinstance(choices, list) and choices and all(
                choice in PUBLIC_SEARCH_SKILLS for choice in choices
            ):
                return list(dict.fromkeys(choices)), True
        except APIStatusError as exc:
            if exc.status_code == 401:
                self.planning_notice = "NVIDIA NIM rejected the API key."
            elif exc.status_code == 403:
                self.planning_notice = "NVIDIA NIM denied access to the selected model (HTTP 403)."
            else:
                self.planning_notice = f"NVIDIA NIM request failed (HTTP {exc.status_code})."
        except (ValueError, KeyError, TypeError):
            pass
        except Exception:
            self.planning_notice = "Could not complete the NVIDIA NIM request."
        if self.planning_notice is None:
            self.planning_notice = "The model returned an invalid catalog plan."
        return fallback, False
