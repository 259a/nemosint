import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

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
