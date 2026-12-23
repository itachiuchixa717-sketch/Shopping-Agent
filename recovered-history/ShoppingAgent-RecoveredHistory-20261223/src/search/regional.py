"""Public, Russian-language classifieds on the regional Flagma sites."""
import re
from urllib.parse import quote_plus, urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import requests
from bs4 import BeautifulSoup

from .provider import HEADERS, SearchUnavailable

REGIONS = {'kz': 'Flagma.kz', 'uz': 'Flagma.uz'}
STOP = {'купить', 'куплю', 'производитель', 'поставщик', 'оптом', 'заказ', 'цена',
        'на', 'от', 'для', 'или', 'по', 'со', 'из', 'под', 'за', 'без', 'продажа'}


def _words(text):
    terms = set()
    for token in re.findall(r'[^\W_]+', text.casefold().replace('ё', 'е')):
        if token in STOP or len(token) < 2:
            continue
        if re.fullmatch('[а-я]{4,}', token):
            token = re.sub(r'(ый|ой|ая|ые|ие|ий|ое|ых|ого|ую|ами|ов|а|и|я|ь|у|е|ы)$', '', token)
        terms.add(token)
    return terms


def _matches(terms, title):
    # Match the ad itself, not unrelated products in the surrounding page.
    words = _words(title)
    if not terms:
        return False
    hits = len(terms & words)
    return hits >= min(2, len(terms)) and hits * 3 >= 2 * len(terms)


def _get(url):
    try:
        return requests.get(url, headers=HEADERS, timeout=(4, 10), allow_redirects=False)
    except requests.RequestException:
        raise SearchUnavailable('Нет ответа от регионального каталога Flagma.') from None


def _text(root, selector):
    element = root.select_one(selector)
    return ' '.join(element.stripped_strings) if element else ''


def search_regional(product, country_code, num=5):
    provider = REGIONS.get(country_code)
    if not provider:
        raise SearchUnavailable('Для этой страны каталог Flagma не подключён.')
    product = ' '.join(product.split())
    if not product or len(product) > 250 or not _words(product):
        raise SearchUnavailable('Для Flagma укажите короткое название товара.')
    origin = 'https://' + provider.lower()
    catalog_url = origin + '/products/q=' + quote_plus(product.lower()) + '/'
    robots = _get(origin + '/robots.txt')
    if robots.status_code != 404:
        policy = RobotFileParser()
        policy.parse(robots.text.splitlines())
        if (robots.status_code != 200 or '<html' in robots.text.lower()
                or not policy.can_fetch(HEADERS['User-Agent'], catalog_url)):
            raise SearchUnavailable(f'{provider} не разрешает чтение каталога или не отдал правила доступа.')
    response = _get(catalog_url)
    if response.status_code not in (200, 404):
        raise SearchUnavailable(f'{provider} не отдал каталог (HTTP {response.status_code}).')
    soup = BeautifulSoup(response.content, 'html.parser')
    listings = soup.select('#message-list .page-list-item .header a[href]')
    if not listings:
        if re.search(r'\b0\s+(?:объявлени|e[’ʻʼ\']lon)|нет объявлений', soup.get_text(' ', strip=True), re.I):
            return []
        raise SearchUnavailable(f'{provider} не вернул читаемый список объявлений.')
    terms, seen, out = _words(product), set(), []
    for link in listings:
        item = link.find_parent(class_='page-list-item')
        title = link.get_text(' ', strip=True)
        seller = _text(item, '.company-name-logo')
        if not seller or seller.casefold() in seen or not _matches(terms, title):
            continue
        url = urljoin(origin, link['href'])
        parsed = urlsplit(url)
        if parsed.scheme != 'https' or parsed.netloc != provider.lower() or not re.search(r'-o\d+\.html$', parsed.path):
            continue
        seen.add(seller.casefold())
        price = _text(item, '.price')
        snippet = ' '.join((price + ' ' + _text(item, '.text')).split())[:600]
        out.append({'title': title, 'url': url, 'domain': parsed.netloc, 'snippet': snippet,
                    'provider': provider, 'product_query': product, 'seller_name': seller,
                    'price_text': price, 'catalog_url': catalog_url})
        if len(out) >= max(1, int(num)):
            break
    return out
