"""Build DuckDuckGo searches of public publication catalogs."""

from collections.abc import Iterable
import re
import unicodedata


# https://duckduckgo.com/duckduckgo-help-pages/results/syntax
# Search the publisher's catalog rather than generating operators from a target.
_SOURCE_FILTERS = {
    "documents": "site:govinfo.gov filetype:pdf",
    "papers": "site:arxiv.org",
    "news": "site:apnews.com",
}
PUBLIC_SEARCH_SKILLS = tuple(_SOURCE_FILTERS)
_TOPIC = re.compile(r"[^\W_]+(?:[ '-][^\W_]+)*")
_DOMAIN = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", re.I)
_SENSITIVE = re.compile(
    r"\b(?:passwords?|passphrases?|credentials?|secrets?|tokens?|dumps?|leaks?|leaked|"
    r"exposed|exploits?|vulnerabilit(?:y|ies)|reconnaissance|endpoints?|subdomains?|"
    r"backups?|logins?|admin|doxx?ing|military|troops?|weapons?|missiles?|"
    r"(?:api|private|access|signing|encryption) keys?|home addresses?|phone numbers?|"
    r"index of|attack surface|open ports?|floor plans?|security cameras?)\b",
    re.I,
)


def plan_public_queries(
    target: str,
    target_type: str,
    limit: int = 3,
    skills: Iterable[str] | None = None,
) -> list[str]:
    """Render one literal-topic query per requested catalog, in catalog order."""
    if target_type not in {"query", "org", "domain"} or limit <= 0:
        return []
    topic = " ".join(unicodedata.normalize("NFKC", target).split())
    if not topic or len(topic) > 160:
        return []
    grammar = _DOMAIN if target_type == "domain" else _TOPIC
    if not grammar.fullmatch(topic) or _SENSITIVE.search(re.sub(r"[-.']", " ", topic)):
        return []
    selected = PUBLIC_SEARCH_SKILLS if skills is None else set(skills)
    return [
        f'"{topic}" {filters}'
        for skill, filters in _SOURCE_FILTERS.items()
        if skill in selected
    ][:limit]
