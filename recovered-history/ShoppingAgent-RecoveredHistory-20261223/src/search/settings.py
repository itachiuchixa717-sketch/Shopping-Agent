"""Write search provider settings locally without returning secrets to the browser or log."""
import os
import re
import tempfile
import threading
from pathlib import Path
from urllib.parse import urlsplit
from .. import config

LOCK = threading.Lock()


def _save_values(values):
    with LOCK:
        path = config.BASE_DIR / '.env'
        content = path.read_text(encoding='utf-8') if path.exists() else ''
        for name, value in values.items():
            pattern = re.compile(r'^\s*(?:export\s+)?' + name + r'\s*=.*$', re.M)
            line = f'{name}={value}'
            content = pattern.sub(lambda _: line, content) if pattern.search(content) else content.rstrip() + '\n' + line + '\n'
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent,
                                             prefix='.search-settings-', suffix='.tmp', delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(content)
            os.replace(temporary, path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)


def save_serper_key(key):
    key = str(key or '').strip()
    if not re.fullmatch(r'[A-Za-z0-9_.-]{16,256}', key):
        raise ValueError('Введите ключ Serper целиком, без пробелов и переносов строк.')
    _save_values({'SERPER_API_KEY': key, 'SEARCH_PROVIDER': 'serper'})
    os.environ['SERPER_API_KEY'] = key
    os.environ['SEARCH_PROVIDER'] = 'serper'
    return {'saved': True, 'message': 'Ключ сохранён локально. Нажмите «Найти продавцов» для проверки поиска.'}


def save_searxng_url(url):
    url = str(url or '').strip().rstrip('/')
    try:
        parsed = urlsplit(url)
        host = parsed.hostname
        parsed.port
        local_http = parsed.scheme == 'http' and host in ('localhost', '127.0.0.1', '::1')
        valid_scheme = parsed.scheme == 'https' or local_http
    except ValueError:
        valid_scheme = False
        parsed = None
    if (not url or '\n' in url or '\r' in url or not valid_scheme or not parsed or
            not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment):
        raise ValueError('Введите базовый HTTPS-адрес SearXNG без логина, пароля и параметров. Для HTTP используйте только локальный сервер.')
    _save_values({'SEARXNG_URL': url, 'SEARCH_PROVIDER': 'searxng'})
    os.environ['SEARXNG_URL'] = url
    os.environ['SEARCH_PROVIDER'] = 'searxng'
    return {'saved': True, 'message': 'Адрес SearXNG сохранён локально. Нажмите «Найти продавцов» для проверки поиска.'}
