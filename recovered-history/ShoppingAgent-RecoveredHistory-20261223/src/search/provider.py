"""Search dispatch with an optional public HTML source and honest failure states.

No account, browser cookies, proxy rotation, or challenge solving is used. Public
search is best-effort; a configured search API is the reliable production path.
"""
import threading
import time
from urllib.parse import parse_qs, urldefrag, urlsplit

import requests
from bs4 import BeautifulSoup

from ..config import env
from . import serper


DDG_URL = "https://html.duckduckgo.com/html/"
TIMEOUT = (5, 15)
HEADERS = {"User-Agent": "ShoppingAgent/2.0 (public supplier discovery)"}
LOCALES = {
    "ru": "ru-ru", "de": "de-de", "tr": "tr-tr", "cn": "cn-zh",
    "us": "us-en", "gb": "uk-en", "fr": "fr-fr", "it": "it-it",
    "es": "es-es", "pl": "pl-pl", "in": "in-en", "jp": "jp-jp",
}
LABELS = {"serper": "Serper (Google)", "duckduckgo": "DuckDuckGo — публичный поиск",
          "searxng": "SearXNG — настроенный сервер"}
_lock = threading.Lock()
_last_request = {}
_blocked_until = {}
_last_error = ""
_last_provider = ""


class SearchUnavailable(RuntimeError):
    """No enabled search source returned a valid response (not zero matches)."""


def _selection():
    selected = (env("SEARCH_PROVIDER", "auto") or "auto").strip().lower()
    if selected not in ("auto", "serper", "duckduckgo", "searxng"):
        raise SearchUnavailable("SEARCH_PROVIDER: выберите auto, serper, duckduckgo или searxng.")
    if selected != "auto":
        return [selected]
    chain = []
    if env("SERPER_API_KEY"):
        chain.append("serper")
    if env("SEARXNG_URL"):
        chain.append("searxng")
    return chain + ["duckduckgo"]


def provider_status():
    """Configuration/status only; does not claim network verification or do I/O."""
    try:
        chain = _selection()
        selected = chain[0]
        configured = (selected == "duckduckgo" or
                      bool(env("SERPER_API_KEY" if selected == "serper" else "SEARXNG_URL")))
        note = ("Публичный поиск без ключа. Доступность проверяется при запуске; "
                "поисковик может потребовать CAPTCHA. Для стабильной работы подключите Serper."
                if selected == "duckduckgo" else "Поиск настроен; соединение проверяется при запуске.")
        if not configured:
            note = "Добавьте SERPER_API_KEY." if selected == "serper" else "Добавьте SEARXNG_URL."
        with _lock:
            blocked = _blocked_until.get(selected, 0) > time.monotonic()
            error, last = _last_error, _last_provider
        return {"provider": selected, "label": LABELS[selected],
                "ready": configured and not blocked, "configured": configured,
                "requires_key": selected == "serper", "key_configured": bool(env("SERPER_API_KEY")),
                "mode": "public" if selected == "duckduckgo" else "configured",
                "note": note, "last_error": error, "last_provider": last,
                "fallbacks": chain[1:]}
    except SearchUnavailable as exc:
        return {"provider": "invalid", "label": "Ошибка настройки поиска", "ready": False,
                "configured": False, "requires_key": False, "key_configured": bool(env("SERPER_API_KEY")),
                "mode": "invalid", "note": str(exc), "last_error": str(exc), "last_provider": "",
                "fallbacks": []}


def _public_get(source, url, params):
    # One request per second per source; failed/challenged public endpoints are
    # cooled down instead of retried once for every country in a search job.
    with _lock:
        now = time.monotonic()
        if _blocked_until.get(source, 0) > now:
            raise SearchUnavailable("Источник временно недоступен после ограничения доступа. "
                                    "Повторите позже или подключите Serper.")
        wait = max(0.0, 1.0 - (now - _last_request.get(source, 0)))
        if wait:
            time.sleep(wait)
        _last_request[source] = time.monotonic()
    try:
        response = requests.get(url, params=params, headers=HEADERS, timeout=TIMEOUT)
    except requests.RequestException:
        raise SearchUnavailable("Не удалось подключиться к поисковику. Проверьте интернет и настройки поиска.") from None
    if response.status_code in (202, 401, 403, 429):
        with _lock:
            _blocked_until[source] = time.monotonic() + 300
        raise SearchUnavailable("Поисковик ограничил автоматические запросы или требует CAPTCHA. "
                                "Проверка человеком не обходится; подключите Serper или свой SearXNG.")
    if response.status_code != 200:
        raise SearchUnavailable(f"Поисковик вернул HTTP {response.status_code}. Повторите позже.")
    return response


def _result(title, url, snippet, source):
    if not isinstance(url, str):
        return None
    if url.startswith("//"):
        url = "https:" + url
    if url.startswith("/l/?"):
        url = "https://duckduckgo.com" + url
    try:
        parsed = urlsplit(url)
        if parsed.hostname in ("duckduckgo.com", "www.duckduckgo.com") and parsed.path.startswith("/l/"):
            url = parse_qs(parsed.query).get("uddg", [""])[0]
            parsed = urlsplit(url)
        if (parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password):
            return None
        # Invalid port numbers can be rejected here, instead of failing later in
        # page extraction and discarding the rest of the results.
        parsed.port
    except ValueError:
        return None
    url = urldefrag(url)[0]
    return {"title": str(title or ""), "url": url, "snippet": str(snippet or ""),
            "domain": parsed.netloc.lower(), "provider": source}


def _duckduckgo(query, country_code, num):
    params = {"q": query}
    locale = LOCALES.get((country_code or "").lower())
    if locale:
        params["kl"] = locale
    response = _public_get("duckduckgo", DDG_URL, params)
    soup = BeautifulSoup(response.text, "html.parser")
    if (soup.select_one("#challenge-form, .anomaly-modal, #anomaly-modal") or
            "anomaly.js" in response.text or "showcaptcha" in str(response.url)):
        with _lock:
            _blocked_until["duckduckgo"] = time.monotonic() + 300
        raise SearchUnavailable("DuckDuckGo требует CAPTCHA. Подключите Serper или свой SearXNG.")
    out = []
    for node in soup.select(".result"):
        anchor = node.select_one("a.result__a")
        if not anchor:
            continue
        snippet = node.select_one(".result__snippet")
        result = _result(anchor.get_text(" ", strip=True), anchor.get("href"),
                         snippet.get_text(" ", strip=True) if snippet else "", "duckduckgo")
        if result:
            out.append(result)
    if not out and not soup.select_one(".no-results, .result--no-result"):
        raise SearchUnavailable("DuckDuckGo не вернул читаемую выдачу. Подключите Serper или повторите позже.")
    return out


def _searxng(query, country_code, num):
    base = (env("SEARXNG_URL") or "").strip().rstrip("/")
    if not base:
        raise SearchUnavailable("Добавьте адрес вашего сервера в SEARXNG_URL.")
    try:
        parsed = urlsplit(base)
        valid = (parsed.hostname and not parsed.username and not parsed.password and not parsed.query
                 and not parsed.fragment and (parsed.scheme == "https" or
                 parsed.scheme == "http" and parsed.hostname in ("localhost", "127.0.0.1", "::1")))
        parsed.port
    except ValueError:
        valid = False
    if not valid:
        raise SearchUnavailable("SEARXNG_URL должен быть HTTPS-адресом сервера без пароля и параметров "
                                "или HTTP-адресом локального сервера.")
    url = base if parsed.path.endswith("/search") else base + "/search"
    params = {"q": query, "format": "json"}
    locale = LOCALES.get((country_code or "").lower())
    if locale:
        language, region = locale.split("-", 1)
        # DuckDuckGo uses region-language, while SearXNG uses language-region.
        params["language"] = {'gb': 'en-GB', 'jp': 'ja-JP'}.get((country_code or '').lower(), f"{region}-{language.upper()}")
    response = _public_get("searxng", url, params)
    try:
        data = response.json()
    except ValueError:
        raise SearchUnavailable("SearXNG не вернул JSON. Разрешите формат json в настройках своего сервера.") from None
    if not isinstance(data, dict) or not isinstance(data.get("results"), list):
        raise SearchUnavailable("SearXNG вернул некорректный ответ; проверьте сервер.")
    if not data["results"] and data.get("unresponsive_engines"):
        raise SearchUnavailable("Поисковые источники SearXNG не ответили; повторите позже.")
    return [result for item in data["results"] if isinstance(item, dict)
            if (result := _result(item.get("title"), item.get("url"), item.get("content"), "searxng"))]


def search(query, country_code=None, num=10):
    """Find public pages; return [] only for a valid zero-result response."""
    global _last_error, _last_provider
    query = str(query or "").strip()
    if not query:
        raise ValueError("Введите товар или направление для поиска.")
    limit = min(max(int(num), 1), 20)
    errors = []
    for source in _selection():
        try:
            if source == "serper":
                if not env("SERPER_API_KEY"):
                    raise SearchUnavailable("Добавьте SERPER_API_KEY в настройках поиска.")
                rows = serper.search(query, country_code, limit)
            else:
                rows = (_searxng if source == "searxng" else _duckduckgo)(query, country_code, limit)
            out, seen = [], set()
            for item in rows:
                result = _result(item.get("title"), item.get("url"), item.get("snippet"), source)
                if result is None:
                    continue
                parsed = urlsplit(result["url"])
                unique = (parsed.netloc.lower().removeprefix("www."), parsed.path.rstrip("/"), parsed.query)
                if unique not in seen:
                    out.append(result)
                    seen.add(unique)
                if len(out) == limit:
                    break
            with _lock:
                _last_error, _last_provider = "", source
            return out
        except requests.HTTPError as exc:
            code = getattr(exc.response, "status_code", None)
            reason = ("Проверьте ключ и баланс Serper." if source == "serper" else "Проверьте настройки источника.")
            errors.append(f"{LABELS[source]}: HTTP {code or 'ошибка'}. {reason}")
        except requests.RequestException:
            errors.append(f"{LABELS[source]}: не удалось подключиться; проверьте интернет.")
        except (SearchUnavailable, ValueError) as exc:
            errors.append(f"{LABELS[source]}: {exc}")
    message = "Поиск не выполнен. " + " ".join(errors)
    with _lock:
        _last_error = message
    raise SearchUnavailable(message)
