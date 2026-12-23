"""English public product listings on Made-in-China. No search service key required."""
import re
from itertools import zip_longest
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

from .provider import SearchUnavailable
from .queries import source_language, translate_product
from .extract import robots_allowed, HEADERS


BASE = "https://www.made-in-china.com/products-search/hot-china-products/"
# Keep frequent category terms unambiguous (machine translation sometimes
# turns football equipment into football matches). No vendor URLs are stored.
GLOSSARY = {
    "ручки": "ballpoint pen", "ручка": "ballpoint pen",
    "шариковые ручки": "ballpoint pen", "шариковая ручка": "ballpoint pen",
    "гелевые ручки": "gel pen", "гелевая ручка": "gel pen",
    "дверные ручки": "door handle", "дверная ручка": "door handle",
    "ручки для дверей": "door handle", "ручка для двери": "door handle",
    "футбольные мячи": "soccer ball",
    "футбольный мяч": "soccer ball",
    "ортопедическая обувь и стельки на заказ": "custom orthopedic shoes and insoles",
}


def _phrase(product):
    text = " ".join(str(product or "").split())
    if not text:
        raise ValueError("Введите товар для поиска в каталоге.")
    if text.casefold() in GLOSSARY:
        return GLOSSARY[text.casefold()]
    value, status = translate_product(text, source_language(text), "en")
    if status == "unavailable":
        raise SearchUnavailable("Для каталога Made-in-China нужен перевод товара на английский. Укажите его по-английски.")
    return value


def _words(text):
    return {word.removesuffix('s') if len(word) > 3 else word
            for word in re.findall('[a-z0-9]+', text.casefold()) if word not in {'the', 'for', 'and', 'of'}}


def _matches(requested, title_words):
    if requested == {"soccer", "ball"}:
        return requested.issubset(title_words) and not title_words & {
            "toy", "table", "foosball", "keychain", "bag", "holder"
        }
    if requested == {"door", "handle"}:
        return requested.issubset(title_words)
    if requested in ({"ballpoint", "pen"}, {"gel", "pen"}):
        return requested.issubset(title_words) and not title_words & {
            "tattoo", "holder", "machine", "refill", "printer"
        }
    if "spare" in title_words and "part" in title_words and not requested & {"spare", "part"}:
        return False
    return bool((requested & title_words) - {"custom"})


def _parse(body, phrase, limit):
    soup = BeautifulSoup(body, "html.parser")
    cards = soup.select(".products-item .detail")
    if not cards:
        if re.search(r"\b(?:no (?:products|results) found|did not match any products)\b",
                     soup.get_text(" ", strip=True)[:3500], re.I):
            return []
        raise SearchUnavailable("Made-in-China не вернул читаемые карточки товаров.")
    rows = []
    for card in cards:
        product = card.select_one('.product-name a[href*="/product/"]')
        company = card.select_one(".company-name a[href], a.compnay-name[href]")
        if not product or not company:
            continue
        url = urljoin(BASE, product["href"])
        seller = company.get_text(" ", strip=True)
        title = product.get_text(" ", strip=True)
        try:
            parsed = urlsplit(url)
            host = parsed.hostname or ""
            if (parsed.scheme != "https" or not re.fullmatch(r"[a-z0-9-]+\.en\.made-in-china\.com", host)
                    or parsed.netloc.lower() != host or not parsed.path.startswith("/product/")
                    or urlsplit(urljoin(BASE, company["href"])).hostname != host):
                continue
        except ValueError:
            continue
        if not seller or not title:
            continue
        snippet = card.get_text(" ", strip=True).replace(seller + " " + seller, seller)
        location = card.select_one('.company-address-info')
        price = card.select_one('.price-new')
        minimum = card.select_one('.moq-new')
        terms = " · ".join(el.get_text(" ", strip=True) for el in (price, minimum) if el)
        rows.append({"title": title, "seller_name": seller, "url": url, "domain": host,
                     "seller_address": location.get_text(" ", strip=True) if location else "",
                     "price_text": terms if price else "",
                     "snippet": snippet[:650], "provider": "made-in-china", "product_query": phrase})
    if not rows:
        raise SearchUnavailable("Не удалось определить продавцов в карточках Made-in-China.")
    requested = _words(phrase)
    unique = {}
    # Prefer the listing with the closest title before choosing one per seller.
    # A company can appear first with a sponsored product from another category.
    rows.sort(key=lambda r: len(requested & _words(r["title"])), reverse=True)
    for row in rows:
        title_words = _words(row["title"])
        if _matches(requested, title_words):
            unique.setdefault(row["domain"], row)
    return list(unique.values())[:limit]


def _category(phrase, limit):
    slug = "_".join(re.findall(r"[a-zA-Z0-9]+", phrase.title()))
    if not slug or len(slug) > 160:
        raise SearchUnavailable("Для каталога Made-in-China укажите короткое название товара по-английски.")
    url = BASE + slug + ".html"
    if not robots_allowed(url):
        raise SearchUnavailable("Made-in-China закрыл доступ к каталогу или не удалось прочитать robots.txt.")
    try:
        response = requests.get(url, headers=HEADERS, timeout=(5, 15), allow_redirects=False)
    except requests.RequestException:
        raise SearchUnavailable("Не удалось загрузить каталог Made-in-China.") from None
    if response.status_code != 200 or "text/html" not in response.headers.get("content-type", "").lower():
        raise SearchUnavailable(f"Каталог Made-in-China недоступен (HTTP {response.status_code}).")
    return [dict(row, catalog_url=url) for row in _parse(response.content, phrase, limit)]


def catalog_terms(product, num=5, *, translate=True):
    """Actual catalog phrases. For offline preview, leave unknown translations pending."""
    text = " ".join(str(product or "").split())
    if not translate and source_language(text) != "en" and text.casefold() not in GLOSSARY:
        return []
    phrase = _phrase(text)
    if phrase.casefold() == "custom orthopedic shoes and insoles" and int(num) > 1:
        return ["custom orthopedic shoes", "custom orthotic insoles"]
    return [phrase]


def search_catalog(product, country_code, num=5):
    """Return one offer per supplier, exclusively when China is a selected market."""
    if (country_code or "").strip().casefold() not in ("cn", "china", "китай"):
        return []
    limit = min(10, max(1, int(num)))
    terms = catalog_terms(product, limit)
    if len(terms) == 1:
        return _category(terms[0], limit)
    categories = [_category(term, limit) for term in terms]
    combined = {}
    for pair in zip_longest(*categories):
        for row in pair:
            if row:
                combined.setdefault(row["domain"], row)
    return list(combined.values())[:limit]
