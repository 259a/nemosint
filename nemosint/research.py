"""Select public catalogs and run DuckDuckGo searches."""

from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from .config import NemOSINTConfig
from .ddg_browser import DDGBrowserSearcher
from .logger import SessionLogger
from .models import OSINTSession
from .nemotron import NemotronClient
from .public_search import plan_public_queries


async def research(topic: str, config: NemOSINTConfig) -> OSINTSession:
    topic = topic.strip()
    if not plan_public_queries(topic, "query"):
        raise ValueError("Enter a plain-language publication topic, such as solar energy.")
    now = datetime.now(timezone.utc)
    session_id = f"{now:%Y%m%d-%H%M%S}-{uuid4().hex[:8]}"
    logger = SessionLogger(config.log_root, session_id)
    try:
        skills, used_llm = await NemotronClient(config).choose_public_skills(topic)
        queries = plan_public_queries(topic, "query", skills=skills)
        logger.log_event("query_plan", "Selected catalog searches", {"queries": queries, "skills": skills})
        searcher = DDGBrowserSearcher(config.model_copy(update={"ddg_fetch_pages": False}), logger)
        hits = await searcher.search(queries)
        summary = f"Collected {len(hits)} search hits across {len(queries)} planned queries."
        if not hits:
            summary += " Review events.jsonl for search errors or DuckDuckGo challenges."
        session = OSINTSession(
            session_id=session_id,
            target=topic,
            target_type="query",
            model=config.nemotron_model,
            public_research=True,
            auto_run=True,
            used_llm=used_llm,
            queries=queries,
            ddg_hits=hits,
            summary=summary,
            started_at=now.isoformat(),
            finished_at=datetime.now(timezone.utc).isoformat(),
            log_dir=str(logger.session_dir),
        )
        logger.save_session(session)
        return session
    finally:
        logger.close()
