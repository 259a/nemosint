"""Command line and interactive entry points."""

import asyncio

import typer

from .config import MODEL_EFFORTS, NVIDIA_MODELS, load_config
from .research import research

app = typer.Typer(no_args_is_help=True, help="Public-source research with NVIDIA NIM and DuckDuckGo.")


@app.command()
def scan(
    topic: str,
    model: str = typer.Option(NVIDIA_MODELS[0], help="NVIDIA NIM model ID."),
    reasoning: bool = typer.Option(False, "--reasoning/--no-reasoning"),
    effort: str = typer.Option("high", help="Model-specific reasoning effort."),
    prompt_key: bool = typer.Option(False, "--prompt-key", help="Ask for the runtime API key securely."),
) -> None:
    """Research a publication topic and save a report."""
    if model not in NVIDIA_MODELS:
        raise typer.BadParameter("Choose one of " + ", ".join(NVIDIA_MODELS), param_hint="--model")
    if reasoning and MODEL_EFFORTS[model] and effort not in MODEL_EFFORTS[model]:
        raise typer.BadParameter("Choose " + " or ".join(MODEL_EFFORTS[model]), param_hint="--effort")
    if effort not in {"low", "medium", "high"}:
        raise typer.BadParameter("Choose low, medium, or high.", param_hint="--effort")
    options = {}
    if prompt_key:
        options["nemotron_api_key"] = typer.prompt(
            "NVIDIA API key", hide_input=True, default="", show_default=False
        ).strip()
    config = load_config(nemotron_model=model, reasoning_enabled=reasoning, reasoning_effort=effort, **options)
    try:
        session = asyncio.run(research(topic, config))
    except ValueError as exc:
        raise typer.BadParameter(str(exc), param_hint="topic") from exc
    typer.echo(session.summary)
    typer.echo(f"Report: {session.log_dir}/report.md")


@app.command()
def tui() -> None:
    """Open the interactive research console."""
    from .tui import ResearchApp

    ResearchApp().run()


if __name__ == "__main__":
    app()
