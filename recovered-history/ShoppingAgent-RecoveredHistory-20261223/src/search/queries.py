"""Build public web, Telegram and marketplace queries for arbitrary products."""
import html
import re
from functools import lru_cache

import requests

SOURCES = ('web', 'telegram', 'marketplaces')
MARKETS = {
    'ru': ['avito.ru', 'ozon.ru'], 'kz': ['olx.kz', 'kaspi.kz'],
    'uz': ['olx.uz', 'uzum.uz'], 'de': ['kleinanzeigen.de'],
    'tr': ['sahibinden.com', 'trendyol.com'], 'cn': ['alibaba.com', 'made-in-china.com'],
    'us': ['ebay.com', 'amazon.com'], 'ae': ['dubizzle.com', 'amazon.ae'],
}
SUPPLIERS = {'ru': 'производитель поставщик', 'en': 'manufacturer supplier',
             'de': 'Hersteller Lieferant', 'tr': 'üretici tedarikçi', 'zh': '制造商 供应商'}


PRODUCT_TERMS = {
    'футбольные мячи': ('soccer balls', 'Fußbälle', 'futbol topları', '足球'),
    'футбольный мяч': ('soccer ball', 'Fußball', 'futbol topu', '足球'),
    'ортопедическая обувь и стельки на заказ': (
        'custom orthopedic shoes and insoles', 'orthopädische Schuhe und Einlagen nach Maß',
        'kişiye özel ortopedik ayakkabı ve tabanlık', '定制矫形鞋和矫形鞋垫'),
    'шариковые ручки': ('ballpoint pens', 'Kugelschreiber', 'tükenmez kalemler', '圆珠笔'),
    'гелевые ручки': ('gel pens', 'Gelschreiber', 'jel kalemler', '中性笔'),
    'дверные ручки': ('door handles', 'Türgriffe', 'kapı kolları', '门把手'),
}


def product_term(text, target):
    key = ' '.join(text.casefold().split())
    if key == 'ручки':
        key = 'шариковые ручки'
    if target == 'ru' and key in PRODUCT_TERMS:
        return key
    langs = ('en', 'de', 'tr', 'zh')
    if target in langs and key in PRODUCT_TERMS:
        return PRODUCT_TERMS[key][langs.index(target)]


def source_language(text):
    if re.search('[а-яёА-ЯЁ]', text):
        return 'ru'
    if re.search('[\u4e00-\u9fff]', text):
        return 'zh'
    # Input language is a preference, not inferred from the selected country.
    return 'en'


@lru_cache(maxsize=128)
def translate_product(text, source, target):
    term = product_term(text, target)
    if term:
        return term, 'dictionary' if term != text else 'original'
    if source == target:
        return text, 'original'
    if len(text.encode('utf-8')) > 500:
        return text, 'unavailable'
    try:
        response = requests.get('https://api.mymemory.translated.net/get',
                                params={'q': text, 'langpair': f'{source}|{target}'}, timeout=(3, 6))
        response.raise_for_status()
        data = response.json()
        value = html.unescape(data.get('responseData', {}).get('translatedText', '')).strip()
        if int(data.get('responseStatus', 0)) == 200 and value and len(value) <= 1200:
            return value, 'machine_translation'
    except (requests.RequestException, ValueError, TypeError, AttributeError):
        pass
    return text, 'unavailable'


def build_queries(job, country, country_code, language, sources=None, translate=False):
    sources = list(SOURCES if sources is None else sources)
    if not sources or any(s not in SOURCES for s in sources):
        raise ValueError('Выберите сайты, Telegram или площадки объявлений.')
    product = str(job.get('query') or '').strip()
    if not product:
        raise ValueError('Введите направление или товар.')
    origin = job.get('query_language') or source_language(product)
    # A preview never makes network requests. Actual runs record translated queries.
    known = product_term(product, language)
    phrase, translation = (translate_product(product, origin, language) if translate
                           else (known, 'dictionary') if known
                           else (product, 'original' if origin == language else 'pending'))
    # Treat the direction as words, not as injected search operators.
    phrase = re.sub(r'\b(?:site|inurl|intitle|filetype):\S+', '', phrase, flags=re.I).replace('"', ' ').strip()
    if not phrase:
        raise ValueError('Введите название товара или направления, а не только поисковый оператор.')
    rows = []
    for source in dict.fromkeys(sources):
        suffix = SUPPLIERS.get(language, SUPPLIERS['en']) if source == 'web' else ''
        restriction = ''
        if source == 'telegram':
            restriction = 'site:t.me'
        elif source == 'marketplaces':
            domains = MARKETS.get(country_code, ['alibaba.com', 'ebay.com'])
            restriction = ('(' + ' OR '.join('site:' + d for d in domains) + ')'
                           if len(domains) > 1 else 'site:' + domains[0])
        rows.append({'country': country, 'country_code': country_code, 'language': language,
                     'source': source, 'product_query': phrase, 'translation_status': translation,
                     'query': ' '.join(x for x in (phrase, country, suffix, restriction) if x)})
    return rows
