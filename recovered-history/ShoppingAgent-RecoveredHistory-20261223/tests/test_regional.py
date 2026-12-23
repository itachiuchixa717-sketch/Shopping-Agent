from unittest.mock import Mock

import pytest

from src.search import regional
from src.search.provider import SearchUnavailable


def _response(body, status=200):
    return Mock(content=body.encode(), text=body, status_code=status)


def _ad(title, seller, link):
    return f'''<div class="page-list-item">
      <div class="header"><a href="{link}"><h2>{title}</h2></a></div>
      <div class="company-name-logo"><span>{seller}</span></div>
      <div class="price">Цена 950 тг.</div><div class="text">Оптовая продажа</div></div>'''


def _setup(monkeypatch, body, status=200):
    get = Mock(side_effect=[_response('User-agent: *\nAllow: /'), _response(body, status)])
    monkeypatch.setattr(regional.requests, 'get', get)
    return get


def test_region_returns_only_relevant_distinct_sellers_in_requested_catalog(monkeypatch):
    body = '<div id="message-list">' + ''.join([
        _ad('Строительство футбольных полей', 'Fields', '/field-o1.html'),
        _ad('Футбольные мячи', 'Foo', 'https://other.invalid/sport-o2.html'),
        _ad('Футбольный мяч для турниров', 'Sport', '/sport-o3.html'),
        _ad('Мячи футбольные', 'Sport', '/sport-o4.html'),
        _ad('Мячи пластиковые', 'Plastic', '/plastic-o5.html'),
        _ad('Мячи футбольные', 'Ball', '/sport-o6.html'),
    ]) + '</div>'
    get = _setup(monkeypatch, body)
    rows = regional.search_regional('футбольные мячи', 'uz')
    assert [r['seller_name'] for r in rows] == ['Sport', 'Ball']
    assert rows[0]['url'] == 'https://flagma.uz/sport-o3.html'
    assert rows[0]['catalog_url'] == get.call_args.args[0]
    assert rows[0]['snippet'] == 'Цена 950 тг. Оптовая продажа'
    assert all('country' not in r and 'seller_address' not in r for r in rows)


def test_region_no_results_distinguished_from_challenge(monkeypatch):
    _setup(monkeypatch, '<h1>Найдено 0 объявлений</h1>', 404)
    assert regional.search_regional('надувные лодки', 'kz') == []
    _setup(monkeypatch, '<h1>Проверка посетителя</h1>')
    with pytest.raises(SearchUnavailable):
        regional.search_regional('надувные лодки', 'kz')


def test_region_respects_robots(monkeypatch):
    get = Mock(return_value=_response('User-agent: *\nDisallow: /products/'))
    monkeypatch.setattr(regional.requests, 'get', get)
    with pytest.raises(SearchUnavailable):
        regional.search_regional('надувные лодки', 'kz')
    assert get.call_count == 1


def test_region_insoles_match_without_advertising_or_mattresses(monkeypatch):
    body = '<div id="message-list">' + ''.join([
        _ad('Реклама обуви на заказ', 'Ads', '/ads-o1.html'),
        _ad('Ортопедические матрасы', 'Sleep', '/sleep-o2.html'),
        _ad('Ортопедические стельки', 'Shoes', '/shoe-o3.html')
    ]) + '</div>'
    _setup(monkeypatch, body)
    rows = regional.search_regional('Ортопедическая обувь и стельки на заказ', 'kz')
    assert [r['seller_name'] for r in rows] == ['Shoes']
