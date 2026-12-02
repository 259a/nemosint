"""Select public catalogs and run DuckDuckGo searches."""

from datetime import datetime, timezone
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
    search_stages: set[str] = set()
    logger = SessionLogger(config.log_root, session_id, on_event=lambda event: search_stages.add(event["stage"]))
    try:
        nemotron = NemotronClient(config)
        skills, used_llm = await nemotron.choose_public_skills(topic)
        notices: list[str] = []
        if nemotron.planning_notice:
            notice = f"{nemotron.planning_notice} Used the default catalogs."
            notices.append(notice)
            logger.log_event("nim_fallback", notice)
        queries = plan_public_queries(topic, "query", skills=skills)
        logger.log_event("query_plan", "Selected catalog searches", {"queries": queries, "skills": skills})
        searcher = DDGBrowserSearcher(config.model_copy(update={"ddg_fetch_pages": False}), logger)
        hits = await searcher.search(queries)
        summary = f"Collected {len(hits)} search hits across {len(queries)} planned queries."
        if "ddg_browser_unavailable" in search_stages:
            if "ddg_fallback" in search_stages:
                notices.append("Chromium could not start. Used the DuckDuckGo HTML fallback.")
            else:
                notices.append("Chromium could not start. Run python -m playwright install chromium.")
        if "blocked" in search_stages:
            notices.append("DuckDuckGo blocked the search. Collection stopped.")
        elif "ddg_error" in search_stages:
            notices.append("DuckDuckGo search could not complete. See events.jsonl for details.")
        elif not hits:
            notices.append("DuckDuckGo returned no results for the selected catalogs.")
        summary = " ".join([summary, *notices])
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
