# nemOSINT

![nemOSINT logo](docs/logo.svg)

An open-source, agentic OSINT harness for publication research with NVIDIA NIM and DuckDuckGo. Give it a topic. Nemotron picks relevant public catalogs, and the harness builds and runs publisher-filtered queries and saves the evidence.

## Requirements

- Python 3.11 or newer.
- Network access to DuckDuckGo and, for agent-selected catalogs, the [NVIDIA NIM API](https://build.nvidia.com/).
- Playwright Chromium for browser search. The collector can use DuckDuckGo HTML when Chromium is unavailable.

## Quick start

From the repository root, create an environment and install the package.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe -m playwright install chromium
.\.venv\Scripts\nemosint.exe tui
```

On macOS and Linux, the environment executables are in `.venv/bin/`.

Enter a publication topic, select a model, and add your NVIDIA API key to the masked field. Use **Run research** to search. Without a key, the harness selects all three catalogs automatically. The key stays in the running process, and session files contain queries and search results.

To run from the command line:

```powershell
.\.venv\Scripts\nemosint.exe scan "solar energy storage" --prompt-key --reasoning --effort high
```

![Terminal research console with an example topic](docs/console.svg)

## Models and reasoning

| Model ID | Effort when reasoning is enabled |
| --- | --- |
| `nvidia/nemotron-3.5-super-vl-120b-a12b` | Low, high |
| `nvidia/nemotron-3-ultra-550b-a55b` | Medium, high |
| `nvidia/nemotron-3.5-lightning-30b-a3b` | Low, medium, high |
| `nvidia/nemotron-3.5-bolt-e4b` | Model-managed |

![Ultra selected with reasoning enabled and medium effort](docs/model-controls.svg)

## Research workflow

1. Nemotron chooses among GovInfo documents, arXiv papers, and AP News.
2. The planner creates quoted-topic queries with fixed publisher filters using [DuckDuckGo search syntax](https://duckduckgo.com/duckduckgo-help-pages/results/syntax).
3. The collector records URLs and snippets. DuckDuckGo can return related results or block automated requests. Check the event log if a run produces zero hits.
4. Each run writes `report.md`, `session.json`, `events.jsonl`, and `nemosint.log` under `logs/`.

## Development

```sh
python -m pip install -e ".[dev]"
python -m pytest
```

## License

[MIT](LICENSE)

## Project

- [Roadmap](ROADMAP.md)
- [Contributing](CONTRIBUTING.md)
- [Code of conduct](CODE_OF_CONDUCT.md)
- [Security reporting](SECURITY.md)
