"""Interactive terminal console for public-source research."""

from textual import on, work
from textual.app import App, ComposeResult
from textual.containers import Horizontal, VerticalScroll
from textual.widgets import Button, Footer, Input, Label, RichLog, Select, Switch

from . import __version__
from .config import MODEL_EFFORTS, NVIDIA_MODELS, load_config
from .research import research


class ResearchApp(App):
    TITLE = "nemOSINT"
    BINDINGS = [("ctrl+q", "quit", "Quit")]
    CSS = """
    Screen { background: #0d131c; color: #e7f0f9; }
    VerticalScroll { padding: 1 3; }
    #brand { color: #80ed99; text-style: bold; }
    #intro, #state { color: #a8bdd1; margin-bottom: 1; }
    Input, Select { margin-bottom: 1; }
    #controls { height: 3; margin-bottom: 1; }
    #controls Label { margin: 1 1 0 0; }
    #effort { width: 18; margin-right: 2; }
    #run { margin-left: 2; background: #22694d; }
    #results { height: 12; border: round #3c586f; padding: 0 1; }
    """

    def compose(self) -> ComposeResult:
        with VerticalScroll():
            yield Label(f"nemOSINT / v{__version__}", id="brand")
            yield Label("Public-source research with NVIDIA NIM and DuckDuckGo", id="intro")
            yield Label("Publication topic")
            yield Input(placeholder="Solar energy storage", id="topic")
            yield Label("NVIDIA NIM model")
            yield Select([(model.split("/", 1)[1], model) for model in NVIDIA_MODELS],
                         value=NVIDIA_MODELS[0], allow_blank=False, id="model")
            yield Label("Runtime API key")
            yield Input(placeholder="Enter NVIDIA API key", password=True, id="key")
            with Horizontal(id="controls"):
                yield Label("Effort")
                yield Select([("Low", "low"), ("High", "high")], value="high", allow_blank=False, id="effort")
                yield Label("Reasoning")
                yield Switch(id="reasoning")
                yield Button("Run research", id="run")
            yield Label("Ready · GovInfo / arXiv / AP News", id="state", markup=False)
            yield RichLog(id="results", wrap=True, markup=False)
        yield Footer()

    @on(Select.Changed, "#model")
    def update_effort(self, event: Select.Changed) -> None:
        levels = MODEL_EFFORTS[event.value]
        effort = self.query_one("#effort", Select)
        effort.set_options([(level.title(), level) for level in levels] or [("Model-managed", "high")])
        effort.value = "high"
        effort.disabled = not levels

    @on(Button.Pressed, "#run")
    def submit(self) -> None:
        button = self.query_one("#run", Button)
        button.disabled = True
        self.query_one("#state", Label).update("Selecting catalogs and searching DuckDuckGo…")
        self.run_research()

    @work
    async def run_research(self) -> None:
        state = self.query_one("#state", Label)
        output = self.query_one("#results", RichLog)
        output.clear()
        try:
            key = self.query_one("#key", Input).value.strip()
            config = load_config(
                nemotron_model=self.query_one("#model", Select).value,
                reasoning_enabled=self.query_one("#reasoning", Switch).value,
                reasoning_effort=self.query_one("#effort", Select).value,
                **({"nemotron_api_key": key} if key else {}),
            )
            result = await research(self.query_one("#topic", Input).value, config)
            state.update(result.summary)
            for query in result.queries:
                output.write(query)
            for hit in result.ddg_hits:
                output.write(f"{hit.title}\n{hit.url}")
            output.write(f"Report: {result.log_dir}/report.md")
        except ValueError as exc:
            state.update(str(exc))
        except Exception as exc:
            state.update(f"Research failed ({type(exc).__name__}).")
        finally:
            self.query_one("#run", Button).disabled = False
