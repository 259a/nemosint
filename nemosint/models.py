"""Shared Pydantic v2 schemas for nemOSINT."""

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field

TargetType = Literal["person", "username", "domain", "email", "org", "query"]


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


class SearchHit(BaseModel):
    """Single web search result with optional fetched excerpt."""

    query: str
    title: str
    url: str
    snippet: str
    source: str = "duckduckgo"
    page_excerpt: str = ""
    timestamp: str = Field(default_factory=utc_now_iso)


class SiteCheckResult(BaseModel):
    """Outcome of checking a target across an OSINT source."""

    site: str
    category: str
    url: str
    status: Literal["found", "not_found", "blocked", "error"]
    http_status: int | None = None
    details: str = ""
    timestamp: str = Field(default_factory=utc_now_iso)


class ExtractedEntity(BaseModel):
    """Structured intelligence entity extracted from collected evidence."""

    entity_type: str
    value: str
    confidence: float = 0.7
    source_url: str = ""
    context: str = ""


class ToolCallRecord(BaseModel):
    """Single autonomous or fallback OSINT arsenal tool execution record."""

    step: int
    tool_name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    status: Literal["ok", "blocked", "unavailable", "error"] = "ok"
    summary: str = ""
    data: dict[str, Any] = Field(default_factory=dict)
    duration_ms: float = 0.0
    timestamp: str = Field(default_factory=utc_now_iso)


class OSINTSession(BaseModel):
    """Complete OSINT investigation run record."""

    session_id: str
    target: str
    target_type: TargetType
    model: str
    queries: list[str] = Field(default_factory=list)
    ddg_hits: list[SearchHit] = Field(default_factory=list)
    site_results: list[SiteCheckResult] = Field(default_factory=list)
    arsenal_runs: list[ToolCallRecord] = Field(default_factory=list)
    auto_run: bool = False
    public_research: bool = False
    entities: list[ExtractedEntity] = Field(default_factory=list)
    summary: str = ""
    used_llm: bool = False
    started_at: str = Field(default_factory=utc_now_iso)
    finished_at: str = ""
    log_dir: str = ""
