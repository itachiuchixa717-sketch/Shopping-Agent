"""Conservative comparison of a quoted unit price with a same-currency cap."""
import re
from decimal import Decimal

_CODES = {'us$': 'USD', '€': 'EUR', '₽': 'RUB', 'руб': 'RUB', 'руб.': 'RUB',
          '₸': 'KZT', 'тг': 'KZT', 'тг.': 'KZT', 'сум': 'UZS', "so'm": 'UZS', '元': 'CNY', '₺': 'TRY'}
_CURRENCY = r"(?:US\$|USD|EUR|RUB|KZT|UZS|CNY|TRY|AED|€|₽|₸|₺|元|сум|so'm|руб\.?|тг\.?)"
_AMOUNT = r'(?:[0-9]{1,3}(?: [0-9]{3})+|[0-9]+)(?:[.,][0-9]{1,2})?'
_QUOTE = re.compile(
    rf'(?P<pre>{_CURRENCY})?\s*(?P<low>{_AMOUNT})'
    rf'(?:\s*[-–—~]\s*(?P<mid>{_CURRENCY})?\s*(?P<high>{_AMOUNT}))?'
    rf'\s*(?P<post>{_CURRENCY})?(?:\s*/\s*(?:шт\.?|pcs?|piece|ед\.?|пара|pair|dona))?', re.I)


def quote(value):
    text = ' '.join((value or '').split()).split('·')[0].strip()
    text = re.sub(r'^(цена|narx)\s+', '', text, flags=re.I)
    match = _QUOTE.fullmatch(text)
    if not match:
        return None
    codes = {_CODES.get(c.casefold(), c.upper()) for c in match.group('pre', 'mid', 'post') if c}
    if len(codes) != 1:
        return None
    low, high = (Decimal(v.replace(' ', '').replace(',', '.')) if v else None
                 for v in match.group('low', 'high'))
    if low <= 0 or (high is not None and high < low):
        return None
    return codes.pop(), low, high or low


def apply_budget(job, result, assessment):
    job = dict(job)
    if not job.get('max_price'):
        return
    price = quote(result.get('price_text'))
    limit = Decimal(str(job['max_price']))
    currency = (job.get('currency') or '').strip().upper()
    warnings = assessment.setdefault('warnings', [])
    if not price or price[0] != currency:
        status = 'unknown' if not price else 'currency_mismatch'
        warnings.append('Цена не распознана, проверьте бюджет вручную.' if not price else
                        'Валюта предложения отличается от валюты бюджета. Пересчёт не выполнялся.')
    elif price[1] > limit:
        status = 'over'
        assessment['fit_label'] = 'unlikely'
        assessment['fit_score'] = min(25, assessment.get('fit_score', 0))
        warnings.append('Даже минимальная цена превышает бюджет за единицу.')
    elif price[2] > limit:
        status = 'range'
        warnings.append('Только часть диапазона цен укладывается в бюджет. Уточните размер партии.')
    else:
        status = 'within'
        assessment.setdefault('fit_reasons', []).append('Указанная цена за единицу в пределах бюджета без доставки.')
    assessment['budget_status'] = status
