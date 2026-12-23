from unittest.mock import Mock

import pytest

from src.search import catalog
from src.search.provider import SearchUnavailable


def card(name, host):
    domain = f"https://{host}.en.made-in-china.com"
    return f"""<div class="products-item"><div class="detail">
    <a href="{domain}/product/XX/badge.html">Badge</a>
    <h2 class="product-name"><a href="{domain}/product/XX/offer.html">{name}</a></h2>
    <div class="price-new">US$ 1.80 - 1.90</div>
    <div class="moq-new">500 Pieces (MOQ)</div>
    <div class="company-name"><a href="{domain}">Seller {host}</a></div>
    <li class="company-address-info">Zhejiang, China</li>
    </div></div>"""


def response(body):
    return Mock(status_code=200, headers={"content-type":"text/html"}, content=body.encode())


def test_catalog_preserves_offer_not_badge_and_deduplicates_sellers(monkeypatch):
    body = (card("Soccer gloves", "first") + card("Soccer ball", "first")
            + card("Other", "irrelevant") + card("Table soccer ball toy", "toy")
            + card("More soccer balls", "second"))
    get = Mock(return_value=response(body))
    monkeypatch.setattr(catalog, "robots_allowed", lambda url: True)
    monkeypatch.setattr(catalog.requests, "get", get)
    rows = catalog.search_catalog("футбольные мячи", "cn")
    assert len(rows) == 2 and rows[0]["seller_name"] == "Seller first"
    assert rows[0]["url"].endswith("offer.html")
    assert rows[0]["title"] == "Soccer ball"
    assert rows[0]["catalog_url"].endswith("/Soccer_Ball.html")
    assert rows[0]["seller_address"] == "Zhejiang, China"
    assert rows[0]["price_text"] == "US$ 1.80 - 1.90 · 500 Pieces (MOQ)"


def test_arbitrary_category_and_wrong_country(monkeypatch):
    assert catalog.search_catalog("Pumps", "de") == []
    get = Mock(return_value=response(card("Industrial pump spare parts", "parts") + card("Pump 1", "factory")))
    monkeypatch.setattr(catalog, "robots_allowed", lambda url: True)
    monkeypatch.setattr(catalog.requests, "get", get)
    rows = catalog.search_catalog("industrial pumps", "cn")
    assert rows[0]["catalog_url"].endswith("/Industrial_Pumps.html")
    assert [r["seller_name"] for r in rows] == ["Seller factory"]


@pytest.mark.parametrize("query, expected", [
    ("ручки", "ballpoint pen"),
    ("Шариковые ручки", "ballpoint pen"),
    ("гелевые ручки", "gel pen"),
    ("дверные ручки", "door handle"),
])
def test_ambiguous_handles_and_pens(monkeypatch, query, expected):
    body = (card("Gel pen holder", "accessories") + card("Ballpoint pen refill", "refill")
            + card("Gel pens", "gel") + card("Metal ballpoint pen", "pens")
            + card("Brass door handles", "doors") + card("Drawer handle", "drawer"))
    monkeypatch.setattr(catalog, "robots_allowed", lambda url: True)
    monkeypatch.setattr(catalog.requests, "get", Mock(return_value=response(body)))
    rows = catalog.search_catalog(query, "cn")
    assert len(rows) == 1
    assert expected in rows[0]["title"].lower()
    assert catalog.catalog_terms(query, translate=False) == [rows[0]["product_query"]] == [expected]


def test_offline_preview_skips_unknown_translation():
    assert catalog.catalog_terms("Насосы промышленного назначения", translate=False) == []
    assert catalog.catalog_terms("industrial pumps", translate=False) == ["industrial pumps"]


def test_two_categories_one_seller_per_domain(monkeypatch):
    get = Mock(side_effect=[
        response(card("Shoes", "first") + card("Shoes", "second")),
        response(card("Insoles", "third") + card("Insoles", "first")),
    ])
    monkeypatch.setattr(catalog, "robots_allowed", lambda url: True)
    monkeypatch.setattr(catalog.requests, "get", get)
    rows = catalog.search_catalog("Ортопедическая обувь и стельки на заказ", "cn")
    assert [r["seller_name"] for r in rows] == ["Seller first", "Seller third", "Seller second"]


def test_blocked_catalog_or_unexpected_html_is_not_empty_success(monkeypatch):
    get = Mock(return_value=response("<h1>Access denied</h1>"))
    monkeypatch.setattr(catalog.requests, "get", get)
    monkeypatch.setattr(catalog, "robots_allowed", lambda url: False)
    with pytest.raises(SearchUnavailable):
        catalog.search_catalog("industrial pumps", "cn")
    get.assert_not_called()
    monkeypatch.setattr(catalog, "robots_allowed", lambda url: True)
    with pytest.raises(SearchUnavailable):
        catalog.search_catalog("industrial pumps", "cn")
