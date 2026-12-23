from unittest.mock import Mock

import pytest
import requests

from src.search import ebay
from src.search.provider import SearchUnavailable


def response(data, status=200):
    result = Mock(status_code=status)
    result.json.return_value = data
    return result


@pytest.fixture
def api(monkeypatch):
    settings = {"EBAY_CLIENT_ID": "test-client", "EBAY_CLIENT_SECRET": "fake-secret"}
    post = Mock(return_value=response({"access_token": "temporary-fake-token", "expires_in": 7200}))
    get = Mock(return_value=response({"total": 0}))
    monkeypatch.setattr(ebay, "env", settings.get)
    monkeypatch.setattr(ebay, "_cached", None)
    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(requests, "get", get)
    return settings, post, get


def test_missing_credentials_and_other_countries_do_not_call_ebay(api):
    settings, post, get = api
    assert ebay.configured()
    assert not ebay.search_ebay("Ball", "cn")
    del settings["EBAY_CLIENT_SECRET"]
    assert not ebay.configured()
    with pytest.raises(SearchUnavailable):
        ebay.search_ebay("Ball", "de")
    post.assert_not_called()
    get.assert_not_called()


def test_two_markets_share_only_valid_application_tokens(api):
    settings, post, get = api
    assert ebay.search_ebay("Fußball", "DE") == []
    assert ebay.search_ebay("soccer ball", "us") == []
    assert post.call_count == 1
    assert post.call_args.kwargs["data"]["grant_type"] == "client_credentials"
    assert not post.call_args.kwargs["allow_redirects"]
    assert not get.call_args.kwargs["allow_redirects"]
    assert [call.kwargs["headers"]["X-EBAY-C-MARKETPLACE-ID"] for call in get.call_args_list] == ["EBAY_DE", "EBAY_US"]
    assert [call.kwargs["params"]["q"] for call in get.call_args_list] == ["Fußball", "soccer ball"]
    settings["EBAY_CLIENT_SECRET"] = "another-fake-secret"
    ebay.search_ebay("soccer ball", "us")
    assert post.call_count == 2


def test_listing_deduplication_does_not_confuse_item_country_with_seller(api):
    _, _, get = api
    item = {
        "title": "Kugelschreiber 5 Stück", "seller": {"username": "shop-name"},
        "price": {"currency": "EUR", "value": "5.99"},
        "itemWebUrl": "https://www.ebay.de/itm/123456", "itemLocation": {"country": "CN"},
    }
    get.return_value = response({"itemSummaries": [
        dict(item, title="Unrelated", itemWebUrl="https://www.ebay.de/itm/123"),
        item, dict(item, seller={"username":"other"}, itemWebUrl="https://www.ebay.de.example.org/itm/12345")
    ]})
    rows = ebay.search_ebay("Kugelschreiber", "de")
    assert len(rows) == 1
    result, assessment = rows[0]
    assert result["seller_name"] == "shop-name" and result["price_text"] == "5.99 EUR"
    assert assessment["country"] is None and assessment["item_country"] == "CN"
    assert not any(assessment[key] for key in ["telegram_username", "email", "whatsapp"])
    assert assessment["fit_label"] == "possible" and result["url"] == item["itemWebUrl"]


@pytest.mark.parametrize("stage", ["token", "search", "timeout", "malformed", "bad_item"])
def test_errors_never_expose_keys_or_report_fake_zero_matches(api, stage):
    _, post, get = api
    if stage == "token":
        post.return_value = response({"error": "fake-secret"}, 401)
    elif stage == "search":
        get.return_value = response({"errors": ["temporary-fake-token"]}, 403)
    elif stage == "timeout":
        get.side_effect = requests.Timeout("temporary-fake-token")
    elif stage == "malformed":
        get.return_value = response({"total": 3})
    else:
        get.return_value = response({"itemSummaries": [{"title": "Ball", "itemWebUrl": "javascript:alert()"}]})
    with pytest.raises(SearchUnavailable) as failure:
        ebay.search_ebay("soccer ball", "us")
    assert "fake-secret" not in str(failure.value)
    assert "temporary-fake-token" not in str(failure.value)
