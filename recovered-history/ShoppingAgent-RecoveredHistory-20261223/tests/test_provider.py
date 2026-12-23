from unittest.mock import Mock

import pytest
import requests

from src.search import provider


@pytest.fixture(autouse=True)
def public_config(monkeypatch):
    monkeypatch.setattr(provider, "env", lambda name, default=None: default)
    monkeypatch.setattr(provider, "_last_request", {})
    monkeypatch.setattr(provider, "_blocked_until", {})
    monkeypatch.setattr(provider, "_last_error", "")
    monkeypatch.setattr(provider, "_last_provider", "")
    monkeypatch.setattr(provider.time, "sleep", lambda seconds: None)


def response(html="", status=200, data=None):
    value = Mock(status_code=status, text=html, url=provider.DDG_URL)
    value.json.return_value = data
    return value


def test_public_search_decodes_urls_deduplicates_and_honors_limit(monkeypatch):
    html = '''<div class="result"><a class="result__a"
      href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fcustom%3Fa%3D1">Custom insoles</a>
      <a class="result__snippet">Made to measure in Germany</a></div>
      <div class="result"><a class="result__a" href="https://www.example.com/custom?a=1#part">Duplicate</a></div>
      <div class="result"><a class="result__a" href="javascript:alert(1)">Bad link</a></div>
      <div class="result"><a class="result__a" href="https://shop.test/">Next shop</a></div>'''
    get = Mock(return_value=response(html))
    monkeypatch.setattr(requests, "get", get)
    rows = provider.search("custom orthotic insoles Germany", "DE", 1)
    assert rows == [{"title": "Custom insoles", "url": "https://example.com/custom?a=1",
                     "snippet": "Made to measure in Germany", "domain": "example.com", "provider": "duckduckgo"}]
    assert get.call_args.kwargs["params"]["kl"] == "de-de"
    assert get.call_args.kwargs["timeout"] == (5, 15)
    assert provider.provider_status()["last_provider"] == "duckduckgo"


@pytest.mark.parametrize("status,html", [(202, "challenge"), (429, "Too many requests"),
                                        (403, "Forbidden"), (200, '<form id="challenge-form"></form>')])
def test_blocked_search_is_not_empty_success_and_is_not_retried(monkeypatch, status, html):
    get = Mock(return_value=response(html, status))
    monkeypatch.setattr(requests, "get", get)
    with pytest.raises(provider.SearchUnavailable, match="CAPTCHA"):
        provider.search("shoes", "de")
    with pytest.raises(provider.SearchUnavailable, match="временно недоступен"):
        provider.search("shoes", "tr")
    assert get.call_count == 1
    assert not provider.provider_status()["ready"]
    assert provider.provider_status()["last_error"]


def test_zero_matches_distinct_from_unrecognized_html(monkeypatch):
    get = Mock(side_effect=[response('<div class="no-results">No results found</div>'),
                            response('<html>Please enable JavaScript</html>')])
    monkeypatch.setattr(requests, "get", get)
    assert provider.search("unfindableproduct") == []
    with pytest.raises(provider.SearchUnavailable, match="читаемую выдачу"):
        provider.search("shoes")


def test_serper_preferred_when_key_present(monkeypatch):
    monkeypatch.setattr(provider, "env", lambda name, default=None: "test-key" if name == "SERPER_API_KEY" else default)
    serper_search = Mock(return_value=[{"title": "Supplier", "url": "https://supplier.test/", "snippet": "Factory"}])
    monkeypatch.setattr(provider.serper, "search", serper_search)
    rows = provider.search("widgets", "us", 100)
    serper_search.assert_called_once_with("widgets", "us", 20)
    assert rows[0]["provider"] == "serper"
    assert provider.provider_status()["provider"] == "serper"


def test_serper_error_falls_back_and_keeps_actual_source(monkeypatch):
    monkeypatch.setattr(provider, "env", lambda name, default=None: "test-key" if name == "SERPER_API_KEY" else default)
    monkeypatch.setattr(provider.serper, "search", Mock(side_effect=requests.Timeout()))
    monkeypatch.setattr(requests, "get", Mock(return_value=response(
        '<div class="result"><a class="result__a" href="https://shop.test/">Shoes</a></div>')))
    assert provider.search("shoes")[0]["provider"] == "duckduckgo"


def test_explicit_missing_api_key_fails_without_network(monkeypatch):
    monkeypatch.setattr(provider, "env", lambda name, default=None: "serper" if name == "SEARCH_PROVIDER" else default)
    assert not provider.provider_status()["ready"]
    with pytest.raises(provider.SearchUnavailable, match="SERPER_API_KEY"):
        provider.search("shoes")


def test_optional_searxng_needs_explicit_configuration(monkeypatch):
    config = {"SEARXNG_URL": "https://search.example.test"}
    monkeypatch.setattr(provider, "env", lambda name, default=None: config.get(name, default))
    get = Mock(return_value=response(data={"results": [{"title": "Widgets", "url": "https://shop.test", "content": "Factory"}]}))
    monkeypatch.setattr(requests, "get", get)
    assert provider.search("widgets", "us")[0]["provider"] == "searxng"
    assert get.call_args.args[0] == "https://search.example.test/search"
    assert get.call_args.kwargs["params"]["language"] == "en-US"


def test_searxng_upstream_failures_do_not_masquerade_as_no_matches(monkeypatch):
    config = {"SEARCH_PROVIDER": "searxng", "SEARXNG_URL": "https://search.example.test"}
    monkeypatch.setattr(provider, "env", lambda name, default=None: config.get(name, default))
    get = Mock(return_value=response(data={"results": [], "unresponsive_engines": [["google", "blocked"]]}))
    monkeypatch.setattr(requests, "get", get)
    with pytest.raises(provider.SearchUnavailable, match="не ответили"):
        provider.search("widgets")


def test_request_error_does_not_leak_server_or_api_secrets(monkeypatch):
    monkeypatch.setattr(requests, "get", Mock(side_effect=requests.ConnectionError("sensitive diagnostic")))
    with pytest.raises(provider.SearchUnavailable) as error:
        provider.search("shoes")
    assert "sensitive diagnostic" not in str(error.value)


def test_empty_query_is_rejected_before_network():
    with pytest.raises(ValueError, match="Введите"):
        provider.search("  ")
