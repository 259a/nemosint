"""Structured session logging and Markdown report rendering for nemOSINT."""

from __future__ import annotations

import json
import logging
from collections import Counter
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .models import OSINTSession


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _md_cell(value: Any, max_len: int = 160) -> str:
    """Normalize text for safe single-line Markdown table cells."""
    text = " ".join(str(value or "").split())
    text = text.replace("|", "\\|")
    if len(text) > max_len:
        text = text[: max_len - 3].rstrip() + "..."
    return text or "-"


def _data_highlights(data: dict[str, Any], max_items: int = 4) -> str:
    """Format compact key=value highlights from tool output data."""
    if not data:
        return "-"
    parts: list[str] = []
    for key, val in data.items():
        if val is None or val == "" or val == [] or val == {}:
            continue
        if isinstance(val, list):
            preview = ", ".join(str(x) for x in val[:2])
            extra = f", +{len(val) - 2}" if len(val) > 2 else ""
            parts.append(f"{key}=[{preview}{extra}]")
        elif isinstance(val, dict):
            sub = ", ".join(f"{k}:{v}" for k, v in list(val.items())[:2])
            parts.append(f"{key}={{{sub}}}")
        else:
            parts.append(f"{key}={val}")
        if len(parts) >= max_items:
            break
    return _md_cell("; ".join(parts), 180)


def render_markdown_report(session: OSINTSession) -> str:
    """Render a concise Markdown intelligence report from an OSINTSession."""
    lines: list[str] = [
        f"# nemOSINT Report: {session.target}",
        "",
        "## Session Overview",
        "",
        f"- **Session ID:** `{session.session_id}`",
        f"- **Target:** `{session.target}` (`{session.target_type}`)",
        f"- **Model:** `{session.model}` (LLM used: `{session.used_llm}`)",
        f"- **Auto-Run Mode:** `{session.auto_run}`",
        *(["- **Search mode:** DuckDuckGo public research"] if session.public_research else []),
        f"- **Started:** {session.started_at}",
        f"- **Finished:** {session.finished_at or '-'}",
        f"- **Log Directory:** `{session.log_dir or '-'}`",
        "",
        f"## Planned Queries ({len(session.queries)})",
        "",
    ]

    if session.queries:
        lines.extend(f"- `{q}`" for q in session.queries)
    else:
        lines.append("_No queries recorded._")

    if session.arsenal_runs:
        lines.extend([
            "",
            f"## Arsenal Tool Executions ({len(session.arsenal_runs)})",
            "",
            "| Step | Tool | Status | Duration | Summary | Key Data |",
            "| --- | --- | --- | --- | --- | --- |",
        ])
        for run in session.arsenal_runs:
            dur = f"{run.duration_ms:.0f} ms" if run.duration_ms else "-"
            lines.append(
                f"| {run.step} | `{_md_cell(run.tool_name, 40)}` | `{run.status}` "
                f"| {dur} | {_md_cell(run.summary, 140)} | {_data_highlights(run.data)} |"
            )

    lines.extend(["", f"## DuckDuckGo Search Hits ({len(session.ddg_hits)})", ""])
    if session.ddg_hits:
        for idx, hit in enumerate(session.ddg_hits, start=1):
            lines.append(f"### {idx}. [{_md_cell(hit.title, 120)}]({hit.url})")
            lines.append(f"- **Query:** `{hit.query}` | **Source:** `{hit.source}`")
            if hit.snippet:
                lines.append(f"- **Snippet:** {' '.join(hit.snippet.split())}")
            if hit.page_excerpt:
                excerpt = " ".join(hit.page_excerpt.split())
                lines.append(f"- **Excerpt:** {excerpt[:350]}{'...' if len(excerpt) > 350 else ''}")
            lines.append("")
    else:
        lines.append("_No DuckDuckGo hits recorded._")

    counts = Counter(r.status for r in session.site_results)
    lines.extend(["", f"## Multi-Site Reconnaissance ({len(session.site_results)})", ""])
    if session.site_results:
        summary_parts = [f"`{k}`: {counts.get(k, 0)}" for k in ("found", "not_found", "blocked", "error")]
        lines.append("Status summary: " + " | ".join(summary_parts))
        lines.extend([
            "",
            "| Site | Category | Status | HTTP | URL | Details |",
            "| --- | --- | --- | --- | --- | --- |",
        ])
        for res in session.site_results:
            http_val = str(res.http_status) if res.http_status is not None else "-"
            lines.append(
                f"| {_md_cell(res.site, 40)} | {_md_cell(res.category, 24)} "
                f"| `{res.status}` | {http_val} | {res.url} | {_md_cell(res.details, 100)} |"
            )
    else:
        lines.append("_No site checks recorded._")

    lines.extend(["", f"## Extracted Entities ({len(session.entities)})", ""])
    if session.entities:
        lines.extend([
            "| Type | Value | Confidence | Source URL | Context |",
            "| --- | --- | --- | --- | --- |",
        ])
        for ent in session.entities:
            lines.append(
                f"| {_md_cell(ent.entity_type, 32)} | {_md_cell(ent.value, 80)} "
                f"| {ent.confidence:.2f} | {ent.source_url or '-'} | {_md_cell(ent.context, 100)} |"
            )
    else:
        lines.append("_No entities extracted._")

    lines.extend(["", "## Nemotron Analysis", ""])
    lines.append(session.summary.strip() if session.summary and session.summary.strip() else "_No analysis generated._")
    lines.append("")
    return "\n".join(lines)


class SessionLogger:
    """Manages per-session structured JSONL events, stdlib log file, session JSON, and report."""

    def __init__(
        self,
        log_root: Path,
        session_id: str,
        on_event: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self.log_root = Path(log_root)
        self.session_id = session_id
        self.on_event = on_event
        self.session_dir = self.log_root / session_id
        self.session_dir.mkdir(parents=True, exist_ok=True)

        self.events_path = self.session_dir / "events.jsonl"
        self.session_path = self.session_dir / "session.json"
        self.report_path = self.session_dir / "report.md"
        self.log_path = self.session_dir / "nemosint.log"

        if not self.events_path.exists():
            self.events_path.write_text("", encoding="utf-8")

        # Isolated per-instance logger avoids cross-session handler leakage.
        self._logger = logging.getLogger(f"nemosint.session.{session_id}.{id(self)}")
        self._logger.setLevel(logging.INFO)
        self._logger.propagate = False
        self._handler: logging.FileHandler | None = None
        self._ensure_handler()

    def _ensure_handler(self) -> None:
        if self._handler is None:
            handler = logging.FileHandler(self.log_path, encoding="utf-8")
            handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
            self._logger.addHandler(handler)
            self._handler = handler

    def log_event(self, stage: str, message: str, data: dict[str, Any] | None = None) -> None:
        """Append a structured JSON line to events.jsonl and write to nemosint.log."""
        self._ensure_handler()
        payload = data or {}
        record = {
            "timestamp": _utc_now_iso(),
            "session_id": self.session_id,
            "stage": stage,
            "message": message,
            "data": payload,
        }
        with self.events_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")

        stage_lower = stage.lower()
        level = logging.INFO
        if "error" in stage_lower:
            level = logging.ERROR
        elif "blocked" in stage_lower or "fallback" in stage_lower:
            level = logging.WARNING

        suffix = f" | {json.dumps(payload, ensure_ascii=False, default=str)}" if payload else ""
        self._logger.log(level, "[%s] %s%s", stage, message, suffix)

        if self.on_event is not None:
            try:
                self.on_event(dict(record))
            except Exception:
                # Never let a failing UI callback break session logging.
                pass

    def save_session(self, session: OSINTSession) -> Path:
        """Persist session.json and report.md in the session directory."""
        target_session = session
        if not session.log_dir:
            try:
                session.log_dir = str(self.session_dir)
            except Exception:
                target_session = session.model_copy(update={"log_dir": str(self.session_dir)})

        self.session_path.write_text(target_session.model_dump_json(indent=2), encoding="utf-8")
        self.report_path.write_text(render_markdown_report(target_session), encoding="utf-8")
        self.log_event(
            "session",
            "Saved session artifacts",
            {"session_json": str(self.session_path), "report_md": str(self.report_path)},
        )
        self.close()
        return self.session_dir

    def close(self) -> None:
        """Flush and close the underlying log file handler."""
        if self._handler is not None:
            if self._handler in self._logger.handlers:
                self._logger.removeHandler(self._handler)
            self._handler.close()
            self._handler = None

    def __enter__(self) -> SessionLogger:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
