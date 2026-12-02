import pytest

from nemosint.public_search import plan_public_queries


def test_catalog_plan_is_stable_and_bounded():
    expected = [
        '"solar energy" site:govinfo.gov filetype:pdf',
        '"solar energy" site:arxiv.org',
        '"solar energy" site:apnews.com',
    ]
    assert plan_public_queries(" solar  energy ", "query", 999) == expected
    assert plan_public_queries("solar energy", "query", 1) == expected[:1]
    assert plan_public_queries("solar energy", "query", 0) == []
    assert plan_public_queries("solar energy", "query", skills=["news", "fake", "news", "papers"]) == expected[1:]
    assert plan_public_queries("solar energy", "query", skills=[]) == []


@pytest.mark.parametrize(("target", "kind"), [
    ("somebody", "person"), ("someone", "username"), ("user@example.com", "email"),
    ("example.org", "query"), ("site:example.org", "query"), ('a" !g', "org"),
    ("x：site", "query"), ("!news", "query"), ("api-keys", "query"),
    ("private key", "org"), ("admin.example.org", "domain"), ("open ports", "query"),
    ("troop locations", "query"), ("X" * 161, "org"),
])
def test_ineligible_subject_produces_no_search(target, kind):
    assert plan_public_queries(target, kind) == []


def test_domain_remains_a_literal_and_publisher_scope_is_fixed():
    assert plan_public_queries("example.org", "domain", skills=["papers"]) == [
        '"example.org" site:arxiv.org'
    ]
