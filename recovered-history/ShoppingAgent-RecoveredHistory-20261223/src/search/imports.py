"""Import user-supplied offers. Never fetch linked pages or extract contacts from prose."""
import csv
import hashlib
import io
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .. import db
from . import qualify
from .pricing import apply_budget
from .queries import product_term


_COLUMNS = {
    'title': ('товар', 'название товара', 'название', 'product', 'product_name'),
    'seller_name': ('продавец', 'поставщик', 'компания', 'seller', 'supplier', 'company'),
    'country': ('страна', 'страна продавца'),
    'url': ('ссылка', 'сайт', 'link', 'website'),
    'price_text': ('цена', 'price'),
    'currency': ('валюта',),
    'email': ('почта', 'электронная почта', 'e-mail'),
    'telegram_username': ('телеграм', 'telegram', 'tg'),
    'whatsapp': ('ватсап', 'wa'),
    'snippet': ('описание', 'description'),
}
_HEADERS = {name: key for key, aliases in _COLUMNS.items() for name in (key, *aliases)}
_COUNTRIES = {alias: name for name, aliases in qualify.COUNTRIES.items() for alias in aliases}
_DOMAIN = re.compile(r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+(?:[a-z]{2,63}|xn--[a-z0-9-]+)')
_ACCESSORY = re.compile(
    r'\b(?:чехл\w*|чехол|футляр\w*|стержн\w*|запчаст\w*|аксессуар\w*|ремонт|'
    r'cases?|refills?|accessories|spare parts|repair)\b', re.I)


def _read_csv(text):
    if not isinstance(text, str) or not text.lstrip('\ufeff').strip():
        raise ValueError('Выберите непустой CSV-файл в кодировке UTF-8.')
    # A trailing tab may be the last empty column of the final offer.
    text = text.lstrip('\ufeff').strip('\r\n ')
    if len(text) > 2_000_000 or '\x00' in text or '\ufffd' in text:
        raise ValueError('Проверьте размер и кодировку CSV. Нужен UTF-8, до 2 млн символов.')
    first = text.splitlines()[0]
    delimiter = max((';', ',', '\t'), key=first.count)
    reader = csv.reader(io.StringIO(text, newline=''), delimiter=delimiter, strict=True)
    try:
        keys = [_HEADERS.get(key.strip().casefold()) for key in next(reader)]
        known = [key for key in keys if key]
        if len(known) != len(set(known)):
            raise ValueError('В CSV повторяются названия столбцов.')
        if not {'title', 'seller_name', 'country'} <= set(keys) or not set(keys).intersection(
                ('url', 'email', 'telegram_username', 'whatsapp')):
            raise ValueError('Нужны столбцы Товар, Продавец, Страна и хотя бы один из Ссылка, Email, Telegram, WhatsApp.')
        for values in reader:
            if not any(value.strip() for value in values):
                continue
            row = {key: value.strip() for key, value in zip(keys, values) if key}
            yield reader.line_num, row if len(values) == len(keys) else None
    except csv.Error:
        raise ValueError(f'Некорректный CSV около строки {reader.line_num}. Проверьте разделители и кавычки.') from None


def _country(value):
    name = ' '.join((value or '').split())
    return _COUNTRIES.get(name.casefold(), name)


def _countries(text):
    return {_country(c).casefold() for c in re.split(r'[,;\n]', text or '') if c.strip()}


def _matches(query, title, description):
    if qualify.ARTICLE_RE.search(title) or qualify.VACANCY_RE.search(title):
        return False
    if _ACCESSORY.search(title) and not _ACCESSORY.search(query):
        return False
    query = product_term(query, 'ru') or query
    if qualify.CUSTOM_RE.search(query) and not (
            qualify.CUSTOM_RE.search(title + ' ' + description)
            or qualify.PERSONAL_RE.search(title + ' ' + description)):
        return False
    # Keep model and size numbers, including single digits ignored by _terms.
    if not set(re.findall(r'\d+', query)) <= set(re.findall(r'\d+', title)):
        return False
    orthopedic = qualify.ORTHO_RE.search(query) and (
        qualify.SHOE_RE.search(query) or qualify.INSOLE_RE.search(query))
    if orthopedic or qualify.BALL_RE.search(query):
        return qualify._matches_product([query], title, title, orthopedic)
    # Only the built-in dictionary is used. translate_product may call the network.
    words = qualify._terms(title)
    phrases = [query] + [product_term(query, lang) for lang in ('en', 'de', 'tr', 'zh')]
    return any(terms and terms <= words for terms in (qualify._terms(q) for q in phrases if q))


def _link(value):
    try:
        parts = urlsplit(value)
        domain = (parts.hostname or '').encode('idna').decode('ascii')
        params = parse_qsl(parts.query, keep_blank_values=True, max_num_fields=50)
        if (parts.scheme not in ('http', 'https') or parts.username is not None
                or parts.port not in (None, 80, 443) or not _DOMAIN.fullmatch(domain)
                or domain.endswith(('.local', '.localhost', '.internal', '.lan'))
                or re.search(r'[\s\\<>"]', value) or len(value) > 2048
                or any(re.search('token|secret|auth|password|session|signature|api.?key', k, re.I) for k, _ in params)):
            raise ValueError
    except ValueError:
        raise ValueError('нужна HTTP/HTTPS-ссылка без данных авторизации') from None
    params = [(k, v) for k, v in params if not k.lower().startswith(('utm_', 'gclid', 'fbclid'))]
    return urlunsplit((parts.scheme, parts.netloc.lower(), parts.path, urlencode(params), '')), domain


def _contacts(row):
    email = row.get('email', '').lower()
    if email:
        local, _, domain = email.partition('@')
        if (not re.fullmatch(r'[a-z0-9][a-z0-9._+-]{0,63}', local) or '..' in local or local.endswith('.')
                or not _DOMAIN.fullmatch(domain) or re.match(r'(?:do[._-]?)?no[._-]?reply|mailer-daemon', local)
                or any(domain == d or domain.endswith('.' + d) for d in qualify.MARKET_DOMAINS)):
            raise ValueError('проверьте Email продавца')
    telegram = row.get('telegram_username', '').lower()
    if telegram:
        telegram = re.sub(r'^(?:@|(?:https?://)?(?:t\.me|telegram\.me)/)', '', telegram)
        if (not re.fullmatch(r'[a-z][a-z0-9_]{3,30}[a-z0-9]', telegram)
                or telegram.endswith('bot') or telegram in {'share', 'proxy', 'socks', 'joinchat', 'addstickers', 'telegram'}):
            raise ValueError('нужен Telegram продавца без ссылок на публикации, приглашения или ботов')
    whatsapp = re.sub(r'[ ()-]', '', row.get('whatsapp', ''))
    if whatsapp and not re.fullmatch(r'\+?[1-9][0-9]{6,14}', whatsapp):
        raise ValueError('проверьте номер WhatsApp с кодом страны')
    return dict(email=email or None, telegram_username=telegram or None, whatsapp=whatsapp or None)


def _identity(seller, country, title):
    return '\n'.join(' '.join((s or '').casefold().split()) for s in (seller, country, title))


def _url_key(url):
    if not url or url.startswith('csv:'):
        return url
    try:
        url, _ = _link(url)
    except ValueError:
        return url
    return re.sub(r'^https?://(?:www\.)?', '', url).rstrip('/')


def _candidate(job, row, source, allowed, excluded):
    if not row:
        raise ValueError('число полей не совпадает с заголовком')
    title, seller, country = row['title'], row['seller_name'], _country(row['country'])
    if not title or not seller or not country:
        raise ValueError('не заполнены товар, продавец или страна')
    if (len(title) > 500 or len(seller) > 150 or len(country) > 80
            or re.search(r'[\x00-\x1f<>]', title + seller + country) or seller.startswith(('=', '+', '-', '@'))
            or not re.fullmatch(r"[^\W\d_]+(?:[ .’'-]+[^\W\d_]+)*", country)):
        raise ValueError('проверьте названия товара, продавца и страны')
    if country.casefold() in excluded:
        raise ValueError('страна исключена')
    if allowed and country.casefold() not in allowed:
        raise ValueError('страна вне выбранного списка')
    description = row.get('snippet', '')[:2000]
    if not _matches(job['query'], title, description):
        raise ValueError('название товара не соответствует направлению')
    contacts = _contacts(row)
    identity = _identity(seller, country, title)
    if row.get('url'):
        url, domain = _link(row['url'])
    elif any(contacts.values()):
        url, domain = 'csv:' + hashlib.sha256(identity.encode()).hexdigest(), ''
    else:
        raise ValueError('нет ссылки или контакта продавца')
    price = row.get('price_text', '')
    if price and row.get('currency') and row['currency'].casefold() not in price.casefold():
        price += ' ' + row['currency']
    result = dict(title=title, seller_name=seller, domain=domain, url=url, provider=source,
                  snippet=description, price_text=price)
    assessment = dict(**contacts, country=country, country_status='declared', source_kind='import',
                      page_status='imported', seller_type='supplier', fit_label='possible', fit_score=55,
                      search_query=job['query'], checked_at=db.now(),
                      fit_reasons=['Товар указан в загруженном каталоге.'],
                      warnings=['Страна и контакты взяты из файла и требуют проверки.'],
                      evidence=[dict(url=url, text=title)] if domain else [])
    apply_budget(job, result, assessment)
    if assessment.get('budget_status') == 'over':
        raise ValueError('цена выше бюджета')
    return identity, result, assessment


def import_offers(job_id, csv_text, source_name='Мой каталог', preview=True):
    """Validate the entire file before writing. Only explicit preview=False adds new leads."""
    job = db.get_job(job_id)
    if not job:
        raise ValueError('Направление не найдено.')
    job = dict(job)
    if not isinstance(source_name, str) or re.search(r'[<>\x00-\x1f]', source_name):
        raise ValueError('Укажите обычное текстовое название каталога.')
    source = ' '.join((source_name or '').split())[:100] or 'Мой каталог'
    allowed, excluded = _countries(job['countries']), _countries(job['exclude_countries'])
    existing = db.list_leads(job_id=job_id)
    urls = {_url_key(lead['url']) for lead in existing}
    offers = {_identity(lead['seller_name'], _country(lead['country']), lead['title']) for lead in existing}
    report = dict(added=0, matched=0, skipped=0, issues=[], examples=[])
    candidates = []
    for line, row in _read_csv(csv_text):
        try:
            identity, result, assessment = _candidate(job, row, source, allowed, excluded)
            key = _url_key(result['url'])
            if identity in offers or key in urls:
                raise ValueError('повтор предложения')
        except ValueError as exc:
            report['skipped'] += 1
            if len(report['issues']) < 10:
                report['issues'].append(f'Строка {line} — {exc}.')
            continue
        offers.add(identity)
        urls.add(key)
        candidates.append((result, assessment))
    report['matched'] = len(candidates)
    report['examples'] = [r['seller_name'] for r, _ in candidates[:5]]
    if preview is False:
        for result, assessment in candidates:
            _, added = db.save_candidate(job_id, result, assessment['country'], assessment)
            report['added'] += int(added)
    return report
