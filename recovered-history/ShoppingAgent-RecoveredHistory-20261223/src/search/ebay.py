"""Optional eBay Browse API search using the user's production application."""
from datetime import datetime, timezone
import hashlib
import re
import threading
import time
from urllib.parse import urlsplit

import requests

from ..config import env
from .provider import SearchUnavailable


_TOKEN_URL = "https://api.ebay.com/identity/v1/oauth2/token"
_BROWSE_URL = "https://api.ebay.com/buy/browse/v1/item_summary/search"
_MARKETS = {"de": "EBAY_DE", "us": "EBAY_US"}
_LOCK = threading.Lock()
_cached = None


def _credentials():
    return tuple((env(key) or "").strip() for key in ("EBAY_CLIENT_ID", "EBAY_CLIENT_SECRET"))


def configured():
    """Presence only. Production access is verified when a search is performed."""
    return all(_credentials())


def _request(method, endpoint, **options):
    try:
        response = method(endpoint, allow_redirects=False, timeout=(5, 15), **options)
        if response.status_code in (401, 403):
            raise SearchUnavailable("Проверьте ключи приложения и доступ к eBay Browse API в рабочей среде.")
        if response.status_code == 429:
            raise SearchUnavailable("Исчерпан лимит запросов eBay. Повторите позже.")
        if response.status_code != 200:
            raise SearchUnavailable(f"eBay не выполнил запрос (HTTP {response.status_code}).")
        payload = response.json()
    except (requests.RequestException, ValueError, UnicodeError):
        raise SearchUnavailable("Не удалось получить ответ от eBay.") from None
    if not isinstance(payload, dict) or payload.get("errors") or payload.get("error"):
        raise SearchUnavailable("eBay вернул ошибку или неожиданный ответ.")
    return payload


def _access_token():
    global _cached
    credentials = _credentials()
    if not all(credentials):
        raise SearchUnavailable("Подключите приложение eBay в настройках поиска.")
    fingerprint = hashlib.sha256("\0".join(credentials).encode()).digest()
    with _LOCK:
        now = time.monotonic()
        if _cached and _cached[0] == fingerprint and _cached[1] > now:
            return _cached[2]
        data = _request(requests.post, _TOKEN_URL, auth=credentials,
                        data={"grant_type": "client_credentials", "scope": "https://api.ebay.com/oauth/api_scope"})
        token, lifetime = data.get("access_token"), data.get("expires_in")
        if not isinstance(token, str) or not re.fullmatch(r"[!-~]+", token):
            raise SearchUnavailable("eBay не выдал токен приложения.")
        if isinstance(lifetime, int) and lifetime > 60:
            _cached = fingerprint, now + lifetime - 60, token
        return token


def _listing(item, product):
    link = item.get("itemWebUrl")
    title = item.get("title")
    seller = item.get("seller")
    name = seller.get("username") if isinstance(seller, dict) else None
    if not all(isinstance(t, str) and t.strip() for t in (link, title, name)):
        return None
    try:
        url = urlsplit(link)
    except ValueError:
        return None
    if (url.scheme != "https" or url.netloc.lower() not in ("www.ebay.de", "ebay.de", "www.ebay.com", "ebay.com")
            or not url.path.startswith("/itm/")):
        return None
    price = item.get("price")
    price_text = ""
    if isinstance(price, dict):
        value, currency = str(price.get("value", "")), str(price.get("currency", ""))
        if re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", value) and re.fullmatch("[A-Z]{3}", currency):
            price_text = f"{value} {currency}"
    location = item.get("itemLocation")
    country = location.get("country") if isinstance(location, dict) else None
    if not isinstance(country, str) or not re.fullmatch("[A-Z]{2}", country):
        country = None
    summary = f"Продавец eBay — {name}. {title}"
    if price_text:
        summary += f" · {price_text}"
    if country:
        summary += f" · Местонахождение товара — {country}"
    result = {
        "title": title, "url": link, "domain": url.hostname, "snippet": summary,
        "provider": "ebay", "seller_name": name.strip(), "price_text": price_text,
        "product_query": product,
    }
    terms = set(re.findall(r"\w+", product.casefold()))
    matched = bool(terms.intersection(re.findall(r"\w+", title.casefold())))
    assessment = {
        "email": None, "whatsapp": None, "telegram_username": None,
        "source_kind": "marketplaces", "search_query": product, "seller_type": "marketplace",
        "country": None, "country_status": "unverified", "country_evidence": "", "item_country": country,
        "page_status": "api", "checked_at": datetime.now(timezone.utc).isoformat(),
        "fit_label": "possible" if matched else "unlikely", "fit_score": 55 if matched else 25,
        "fit_reasons": ["В названии объявления eBay есть слова из запроса."] if matched else [],
        "warnings": ["Страна продавца не подтверждена. Проверьте предложение и условия на странице eBay."],
        "evidence": [{"text": summary, "url": link}],
    }
    return result, assessment


def search_ebay(product, country_code, num=5):
    """Search one localized marketplace. An item's location is not a seller address."""
    market = _MARKETS.get((country_code or "").strip().lower())
    if market is None:
        return []
    product = " ".join((product or "").split())
    if not product or len(product) > 100:
        raise SearchUnavailable("Для eBay укажите название товара длиной до 100 символов.")
    limit = min(10, max(1, int(num)))
    payload = _request(requests.get, _BROWSE_URL,
                       headers={"Authorization": "Bearer " + _access_token(), "X-EBAY-C-MARKETPLACE-ID": market},
                       params={"q": product, "limit": limit * 2})
    items = payload.get("itemSummaries")
    if items is None and payload.get("total") == 0:
        return []
    if not isinstance(items, list) or not items and payload.get("total"):
        raise SearchUnavailable("eBay не вернул ожидаемый список товаров.")
    offers = {}
    for item in items:
        pair = _listing(item, product) if isinstance(item, dict) else None
        if pair:
            key = pair[0]["seller_name"].casefold()
            if key not in offers or offers[key][1]["fit_score"] < pair[1]["fit_score"]:
                offers[key] = pair
    if items and not offers:
        raise SearchUnavailable("Не удалось определить продавцов или ссылки в выдаче eBay.")
    return sorted(offers.values(), key=lambda p: p[1]["fit_score"], reverse=True)[:limit]
