"""Runtime configuration and provider presets for nemOSINT."""

import os
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator

# Verified OpenAI-compatible provider defaults (NVIDIA NIM, Ollama, OpenRouter).
PROVIDER_DEFAULTS: dict[str, dict[str, str]] = {
    "nvidia": {
        "base_url": "https://integrate.api.nvidia.com/v1",
        "model": "nvidia/nemotron-3.5-super-vl-120b-a12b",
    },
    "ollama": {
        "base_url": "http://localhost:11434/v1",
        "model": "nemotron-3-nano",
    },
    "openrouter": {
        "base_url": "https://openrouter.ai/api/v1",
        "model": "nvidia/nemotron-3-nano-30b-a3b",
    },
    "custom": {
        "base_url": "https://integrate.api.nvidia.com/v1",
        "model": "nvidia/nemotron-3.5-super-vl-120b-a12b",
    },
}

DEFAULT_NVIDIA_BASE_URL = PROVIDER_DEFAULTS["nvidia"]["base_url"]
DEFAULT_NVIDIA_MODEL = PROVIDER_DEFAULTS["nvidia"]["model"]
ULTRA_MODEL = "nvidia/nemotron-3-ultra-550b-a55b"
LIGHTNING_MODEL = "nvidia/nemotron-3.5-lightning-30b-a3b"
BOLT_MODEL = "nvidia/nemotron-3.5-bolt-e4b"
REASONING_EFFORTS = ("low", "medium", "high")
MODEL_EFFORTS = {
    DEFAULT_NVIDIA_MODEL: ("low", "high"),
    ULTRA_MODEL: ("medium", "high"),
    LIGHTNING_MODEL: REASONING_EFFORTS,
    BOLT_MODEL: (),
}
NVIDIA_MODELS = tuple(MODEL_EFFORTS)


def _load_dotenv(dotenv_path: Path | None = None) -> None:
    """Populate unset os.environ keys from a local .env file."""
    path = dotenv_path or (Path.cwd() / ".env")
    if not path.is_file():
        return
    for raw_line in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key not in {"NEMOTRON_PROVIDER", "NEMOTRON_BASE_URL", "NEMOTRON_MODEL", "NEMOSINT_LOG_ROOT"}:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].strip()
        # Preserve existing shell env vars over .env.
        os.environ.setdefault(key, value)


class NemOSINTConfig(BaseModel):
    """Configuration for Nemotron client, collectors, and session logging."""

    nemotron_provider: str = "nvidia"
    nemotron_api_key: str = Field(default="", repr=False, exclude=True)
    nemotron_base_url: str = DEFAULT_NVIDIA_BASE_URL
    nemotron_model: str = DEFAULT_NVIDIA_MODEL
    reasoning_enabled: bool = False
    reasoning_effort: Literal["low", "medium", "high"] = "high"
    public_research: bool = False
    auto_run: bool = True
    max_agent_steps: int = 6
    tool_timeout: float = 20.0
    headless: bool = True
    ddg_max_results: int = 10
    ddg_fetch_pages: bool = True
    allow_http_fallback: bool = True
    request_timeout: float = 15.0
    site_concurrency: int = 8
    log_root: Path = Path("logs")

    @field_validator("nemotron_provider")
    @classmethod
    def _validate_provider(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in PROVIDER_DEFAULTS:
            allowed = ", ".join(sorted(PROVIDER_DEFAULTS))
            raise ValueError(f"Unsupported provider '{value}'; expected one of: {allowed}")
        return normalized


def _resolve_api_key(provider: str, base_url: str) -> str:
    """Use provider credentials only for that provider's configured HTTPS origin."""
    env_order = ["NEMOTRON_API_KEY"]
    provider_keys = {"nvidia": "NVIDIA_API_KEY", "openrouter": "OPENROUTER_API_KEY"}
    if provider in provider_keys:
        origin = urlsplit(base_url)
        expected = urlsplit(PROVIDER_DEFAULTS[provider]["base_url"])
        if origin.scheme == expected.scheme and origin.netloc.lower() == expected.netloc:
            env_order.insert(0, provider_keys[provider])

    for name in env_order:
        val = os.getenv(name, "").strip()
        if val:
            return val
    return ""


def load_config(**overrides: Any) -> NemOSINTConfig:
    """Load config from .env and environment variables with explicit overrides winning."""
    _load_dotenv()
    clean = {k: v for k, v in overrides.items() if v is not None}

    raw_provider = str(clean.get("nemotron_provider") or os.getenv("NEMOTRON_PROVIDER") or "nvidia")
    provider = raw_provider.strip().lower()
    defaults = PROVIDER_DEFAULTS.get(provider, PROVIDER_DEFAULTS["custom"])

    base_url = (
        clean.get("nemotron_base_url")
        or os.getenv("NEMOTRON_BASE_URL", "").strip()
        or defaults["base_url"]
    )
    model = (
        clean.get("nemotron_model")
        or os.getenv("NEMOTRON_MODEL", "").strip()
        or defaults["model"]
    )
    api_key = clean.get("nemotron_api_key")
    if api_key is None:
        api_key = _resolve_api_key(provider, base_url)

    payload: dict[str, Any] = {
        **clean,
        "nemotron_provider": provider,
        "nemotron_api_key": api_key,
        "nemotron_base_url": base_url,
        "nemotron_model": model,
    }
    if "log_root" not in payload and os.getenv("NEMOSINT_LOG_ROOT"):
        payload["log_root"] = Path(os.environ["NEMOSINT_LOG_ROOT"])

    return NemOSINTConfig(**payload)
