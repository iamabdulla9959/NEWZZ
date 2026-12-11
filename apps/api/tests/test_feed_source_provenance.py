from __future__ import annotations

from types import SimpleNamespace

from app.routers.feed import _classify_card_source, _verification_metadata
from app.routers.admin import _card_has_publishable_evidence


def _source(name: str, url: str, source_id: str):
    return SimpleNamespace(name=name, url=url, source_id=source_id, trust_tier='1')


def test_google_news_redirect_is_unresolved_provenance():
    src = _classify_card_source(_source('The Hindu', 'https://news.google.com/rss/articles/abc', 'a'))
    assert src.url_type == 'aggregator'
    assert src.provenance_status == 'unresolved'


def test_same_publisher_feeds_do_not_count_as_corroboration():
    metadata = _verification_metadata([
        _source('The Hindu National', 'https://thehindu.com/news/1', 'a'),
        _source('The Hindu Tamil Nadu', 'https://thehindu.com/news/2', 'b'),
    ])
    assert metadata['independent_source_count'] == 1
    assert metadata['eligible'] is False


def test_independent_direct_publishers_are_eligible():
    metadata = _verification_metadata([
        _source('The Hindu', 'https://thehindu.com/news/1', 'a'),
        _source('Reuters', 'https://reuters.com/world/1', 'b'),
    ])
    assert metadata['independent_source_count'] == 2
    assert metadata['eligible'] is True


def test_admin_cannot_publish_single_aggregator_source():
    card = SimpleNamespace(
        verification_type='cross_verified', category='national',
        sources=[_source('The Hindu', 'https://news.google.com/rss/articles/abc', 'a')],
    )
    assert _card_has_publishable_evidence(card) is False
