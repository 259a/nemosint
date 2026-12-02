import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from nemosint.cli import app
from nemosint.config import NemOSINTConfig
from nemosint.research import research


def test_research_selects_and_saves_searches(tmp_path, monkeypatch):
    async def choose(self, topic):
        return ["papers"], True

    async def search(self, queries):
        assert self.config.ddg_fetch_pages is False
        assert queries == ['"solar energy" site:arxiv.org']
        return []

    monkeypatch.setattr("nemosint.research.NemotronClient.choose_public_skills", choose)
    monkeypatch.setattr("nemosint.research.DDGBrowserSearcher.search", search)
    config = NemOSINTConfig(log_root=tmp_path, nemotron_api_key="test-only")
    session = asyncio.run(research("solar energy", config))
    folder = Path(session.log_dir)
    assert json.loads((folder / "session.json").read_text(encoding="utf-8"))["used_llm"]
    assert "site:arxiv.org" in (folder / "report.md").read_text(encoding="utf-8")
    assert all("test-only" not in path.read_text(encoding="utf-8") for path in folder.iterdir())


def test_cli_masks_key(monkeypatch):
    async def fake_research(topic, config):
        assert topic == "solar energy"
        assert config.nemotron_api_key == "sample-runtime-key"
        return SimpleNamespace(summary="Done.", log_dir="logs/example")

    monkeypatch.setattr("nemosint.cli.research", fake_research)
    result = CliRunner().invoke(app, ["scan", "solar energy", "--prompt-key"], input="sample-runtime-key\n")
    assert result.exit_code == 0
    assert "sample-runtime-key" not in result.output

@pytest.mark.parametrize(("status", "fallback", "expected", "unexpected"), [
    (200, True, "DuckDuckGo returned no results", "DuckDuckGo blocked"),
    (403, True, "DuckDuckGo blocked", "DuckDuckGo returned no results"),
    (503, True, "DuckDuckGo search could not complete", "DuckDuckGo blocked"),
    (None, False, "python -m playwright install chromium", "DuckDuckGo returned no results"),
])
def test_search_status_and_browser_fallback(
    tmp_path, monkeypatch, status, fallback, expected, unexpected
):
    import httpx
    from nemosint import ddg_browser

    monkeypatch.setattr(ddg_browser, "async_playwright", None)
    real_client = httpx.AsyncClient

    def client(**kwargs):
        def respond(request):
            assert status is not None
            return httpx.Response(status, text="<html></html>")

        return real_client(transport=httpx.MockTransport(respond), **kwargs)

    monkeypatch.setattr(ddg_browser.httpx, "AsyncClient", client)
    config = NemOSINTConfig(log_root=tmp_path, allow_http_fallback=fallback)
    session = asyncio.run(research("solar energy", config))
    assert expected in session.summary
    assert unexpected not in session.summary
    if fallback:
        assert "Used the DuckDuckGo HTML fallback" in session.summary


def test_provider_rejection_is_reported_without_credentials(tmp_path, monkeypatch):
    import httpx
    from openai import AuthenticationError
    from nemosint.nemotron import NemotronClient

    monkeypatch.setenv("NEMOSINT_LOG_ROOT", str(tmp_path))
    key = "example-runtime-secret"

    async def rejected(*args, **kwargs):
        request = httpx.Request("POST", "https://integrate.api.nvidia.com/v1/chat/completions")
        response = httpx.Response(401, request=request)
        raise AuthenticationError(f"Rejected: {key}", response=response, body=None)

    async def empty_search(self, queries):
        assert len(queries) == 3
        return []

    monkeypatch.setattr(NemotronClient, "_chat", rejected)
    monkeypatch.setattr("nemosint.research.DDGBrowserSearcher.search", empty_search)
    result = CliRunner().invoke(app, ["scan", "solar energy", "--prompt-key"], input=key + "\n")
    assert result.exit_code == 0
    assert "NVIDIA NIM rejected the API key" in result.output
    assert "Used the default catalogs" in result.output
    assert key not in result.output
    artifacts = list(tmp_path.glob("*/*"))
    assert len(artifacts) == 4
    assert all(key not in path.read_text(encoding="utf-8") for path in artifacts)
