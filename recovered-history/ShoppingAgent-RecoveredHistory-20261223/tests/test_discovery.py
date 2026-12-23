import json
import threading
from unittest.mock import Mock

import pytest
import requests

from src import agent, config, dashboard, db
from src.search import queries, qualify, settings
from src.search.provider import SearchUnavailable


@pytest.fixture
def translated(monkeypatch):
    queries.translate_product.cache_clear()
    monkeypatch.setattr(queries, 'translate_product', lambda text, *a: (text, 'original'))


def test_complete_discovery_ranks_real_html_without_messages(monkeypatch, translated):
    job = db.add_job('Pumps', 'industrial pumps', 'Germany')
    rows = [
        {'title': 'Industrial pumps manufacturer', 'url': 'https://factory.test/products', 'domain': 'factory.test'},
        {'title': 'How to select industrial pumps', 'url': 'https://magazine.test/blog/pumps', 'domain': 'magazine.test'},
        {'title': 'Industrial pumps', 'url': 'https://retailer.test/pumps', 'domain': 'retailer.test'},
    ]
    monkeypatch.setattr(agent, 'search', Mock(return_value=rows + [rows[0]]))
    def pages(url):
        content = ('We manufacture industrial pumps. Our factory accepts orders.'
                   '<address>Address: 1 Main Street, Germany</address><a href="mailto:sales@factory.test">Sales</a>')
        if 'magazine' in url:
            content = '<h1>How to select industrial pumps</h1><p>Technical guide for buyers.</p>'
        elif 'retailer' in url:
            content = '<h1>Our shop: industrial pumps</h1><p>Buy now. Our products.</p>'
        return [{'url': url, 'html': content}], 'readable', None
    monkeypatch.setattr(qualify, 'fetch_pages', pages)
    assert agent.search_job(job, sources=['web', 'telegram']) == 3
    state = dashboard.state()
    factory = next(l for l in state['leads'] if l['source_domain'] == 'factory.test')
    article = next(l for l in state['leads'] if l['source_domain'] == 'magazine.test')
    retailer = next(l for l in state['leads'] if l['source_domain'] == 'retailer.test')
    assert factory['fit_label'] == 'strong' and factory['country'] == 'Germany'
    assert factory['assessment']['country_evidence']
    assert article['fit_label'] == 'unlikely'
    assert retailer['country'] is None and retailer['query_country'] == 'Germany'
    assert db.list_outbound() == [] and db.list_inbound() == []
    run = db.list_search_runs()[0]
    assert run['status'] == 'completed' and run['detail']['checked'] == 3
    assert agent.search_job(job, sources=['web']) == 0
    assert len(db.list_leads(job_id=job)) == 3


def test_actual_excluded_country_is_filtered_and_not_queued(monkeypatch, translated):
    job = db.add_job('Pumps', 'industrial pumps', 'Germany,China', exclude_countries='China')
    search = Mock(return_value=[{'title': 'Pump supplier', 'url': 'https://factory.test/', 'domain': 'factory.test'}])
    monkeypatch.setattr(agent, 'search', search)
    monkeypatch.setattr(qualify, 'fetch_pages', lambda url: ([{'url': url, 'html':
        'We manufacture industrial pumps. <address>Address: Shanghai, China</address>'
        '<a href="https://t.me/factoryseller">Seller</a>'}], 'readable', None))
    agent.search_job(job)
    lead = db.list_leads()[0]
    assert search.call_count == 1 and search.call_args.args[1] == 'de'
    assert lead['country'] == 'China' and lead['fit_label'] == 'unlikely'
    assert json.loads(lead['assessment_json'])['country_filtered']
    assert agent.plan_outreach(job) == 0 and db.list_outbound() == []


def test_search_provider_failure_persists_failure_not_zero_success(monkeypatch, translated):
    job = db.add_job('Pumps', 'industrial pumps', 'Germany,Turkey')
    search = Mock(side_effect=SearchUnavailable('Требуется ключ поиска'))
    monkeypatch.setattr(agent, 'search', search)
    with pytest.raises(SearchUnavailable):
        agent.search_job(job, sources=['web', 'telegram'])
    run = db.list_search_runs()[0]
    assert run['status'] == 'failed' and run['detail']['errors'] == ['Требуется ключ поиска']
    assert search.call_count == 1
    assert db.list_leads() == [] and db.list_outbound() == []


def test_partial_search_retains_found_candidates(monkeypatch, translated):
    job = db.add_job('Pumps', 'industrial pumps', 'Germany,Turkey')
    monkeypatch.setattr(agent, 'search', Mock(side_effect=[
        [{'title': 'Industrial pumps', 'url': 'https://factory.test/', 'domain': 'factory.test'}],
        SearchUnavailable('Источник недоступен')]))
    monkeypatch.setattr(qualify, 'fetch_pages', lambda url: ([{'url': url, 'html':
        '<h1>We manufacture industrial pumps</h1>'}], 'readable', None))
    with pytest.raises(SearchUnavailable):
        agent.search_job(job)
    assert len(db.list_leads()) == 1
    assert db.list_search_runs()[0]['status'] == 'partial'


def test_background_search_returns_promptly_and_prevents_double_launch(monkeypatch):
    job = db.add_job('Pumps', 'pumps', 'Germany')
    waiting, release = threading.Event(), threading.Event()
    def worker(*args):
        waiting.set()
        release.wait(timeout=5)
        return 0
    monkeypatch.setattr(dashboard, 'SEARCH_THREAD', None)
    monkeypatch.setattr(dashboard, 'search_job', worker)
    try:
        result = dashboard.start_discovery(job)
        assert result['started'] and waiting.wait(timeout=1)
        assert dashboard.state()['search_runs'][0]['status'] == 'running'
        with pytest.raises(ValueError, match='уже выполняется'):
            dashboard.start_discovery(job)
    finally:
        release.set()
        if dashboard.SEARCH_THREAD:
            dashboard.SEARCH_THREAD.join(timeout=2)


def test_generic_queries_cover_selected_sources_without_network():
    rows = queries.build_queries({'query': 'Промышленные насосы'}, 'Germany', 'de', 'de')
    assert {r['source'] for r in rows} == {'web', 'telegram', 'marketplaces'}
    assert all('Промышленные насосы' in r['query'] for r in rows)
    assert 'site:t.me' in rows[1]['query']
    assert 'site:kleinanzeigen.de' in rows[2]['query']
    assert all(r['translation_status'] == 'pending' for r in rows)
    with pytest.raises(ValueError):
        queries.build_queries({'query': 'site:example.com'}, 'Germany', 'de', 'de')


def test_translation_cache_and_fallback_are_explicit(monkeypatch):
    queries.translate_product.cache_clear()
    response = Mock()
    response.json.return_value = {'responseStatus': 200, 'responseData': {'translatedText': 'Industrial pumps'}}
    get = Mock(return_value=response)
    monkeypatch.setattr(requests, 'get', get)
    try:
        for _ in range(2):
            rows = queries.build_queries({'query': 'Промышленные насосы'}, 'USA', 'us', 'en', ['web'], translate=True)
            assert rows[0]['product_query'] == 'Industrial pumps'
            assert rows[0]['translation_status'] == 'machine_translation'
        assert get.call_count == 1
        get.side_effect = requests.Timeout()
        value, status = queries.translate_product('Другой товар', 'ru', 'en')
        assert value == 'Другой товар' and status == 'unavailable'
    finally:
        queries.translate_product.cache_clear()


def test_key_is_local_preserves_other_settings_and_not_returned(monkeypatch):
    path = config.BASE_DIR / '.env'
    path.write_text('OTHER=keep\nSERPER_API_KEY=old\n', encoding='utf-8')
    monkeypatch.delenv('SERPER_API_KEY', raising=False)
    monkeypatch.delenv('SEARCH_PROVIDER', raising=False)
    key = 'synthetic-test-key-12345678'
    result = settings.save_serper_key(key)
    assert result['saved'] and key not in json.dumps(result)
    assert 'OTHER=keep' in path.read_text() and 'SERPER_API_KEY=' + key in path.read_text()
    assert key not in json.dumps(dashboard.state())
    before = path.read_text()
    with pytest.raises(ValueError):
        settings.save_serper_key('bad\nINJECTED=secret')
    assert path.read_text() == before
