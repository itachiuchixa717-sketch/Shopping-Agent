import json

import pytest

from src import agent, db
from src.search.imports import import_offers


HEADER = 'Товар;Продавец;Страна;Ссылка;Цена;Email;Telegram\n'
BALL = 'Мяч футбольный №5;Sport;Казахстан;https://sport.example/ball;30 USD;sales@sport.example;@sport_sales\n'


def test_preview_only_then_save_without_queueing():
    job = db.add_job('Мячи', 'футбольные мячи', 'KZ', 30, auto_outreach=True)
    sample = '\ufeff' + HEADER + BALL
    preview = import_offers(job, sample)
    assert preview == dict(added=0, matched=1, skipped=0, issues=[], examples=['Sport'])
    assert not db.list_leads() and not db.list_outbound()
    assert import_offers(job, sample, 'Прайс', preview=False) == {**preview, 'added': 1}
    lead, = db.list_leads()
    assert lead['search_provider'] == 'Прайс'
    assert lead['country'] == 'Kazakhstan' and lead['seller_name'] == 'Sport'
    assert lead['price_text'] == '30 USD' and lead['email'] == 'sales@sport.example'
    assert lead['telegram_username'] == 'sport_sales' and lead['fit_label'] == 'possible'
    assessment = json.loads(lead['assessment_json'])
    assert assessment['country_status'] == 'declared' and assessment['budget_status'] == 'within'
    assert not db.list_outbound()
    assert agent.plan_outreach(job) == 1
    assert db.list_outbound()[0]['status'] == 'pending'


def test_countries_budget_product_and_bad_shape():
    job = db.add_job('Мячи', 'Футбольный мяч', 'Германия, Kazakhstan', 30, exclude_countries='de')
    sample = HEADER + BALL + BALL.replace('Казахстан', 'Germany') + BALL.replace('Казахстан', 'Китай')
    sample += BALL.replace('30 USD', '31 USD') + BALL.replace('Мяч футбольный №5', 'Насос для футбольных мячей')
    sample += 'товар;мало полей\n'
    report = import_offers(job, sample, preview=False)
    assert (report['matched'], report['added'], report['skipped']) == (1, 1, 5)
    for reason in ('исключена', 'вне выбранного', 'выше бюджета', 'не соответствует', 'число полей'):
        assert any(reason in issue for issue in report['issues'])


def test_deduplicate_across_runs_and_preserve_existing_lead():
    job = db.add_job('Мячи', 'Футбольный мяч')
    sample = HEADER + BALL + BALL.replace('Sport', 'Other').replace('/ball', '/ball/?utm_source=csv')
    sample += BALL.replace('Казахстан', 'kz').replace('ball;', 'ball-alt;')
    report = import_offers(job, sample, preview=False)
    assert (report['added'], report['skipped']) == (1, 2)
    changed = import_offers(job, sample.replace('30 USD', '35 USD'), preview=False)
    assert changed['added'] == changed['matched'] == 0 and changed['skipped'] == 3
    assert db.list_leads()[0]['price_text'] == '30 USD'
    another_job = db.add_job('Другие мячи', 'Футбольный мяч')
    assert import_offers(another_job, sample, preview=False)['added'] == 1


def test_contact_only_rows_and_english_headers():
    job = db.add_job('Канцтовары', 'ручки', max_price=5)
    sample = ('title,seller_name,country,price_text,currency,email,telegram_username,whatsapp\n'
              'Ballpoint pens,"Sales, A",Deutschland,"2,50",EUR,sales@example.org,https://t.me/pen_sales,+49123456789\n'
              'Ручка шариковая,Бета,Россия,1,USD,shop@example.ru,,\n'
              'Дверные ручки,Фурнитура,RU,2,USD,shop@example.ru,,\n')
    report = import_offers(job, sample, preview=False)
    assert report['examples'] == ['Sales, A', 'Бета'] and report['skipped'] == 1
    assert import_offers(job, sample, 'Новое имя файла')['matched'] == 0
    lead = next(row for row in db.list_leads() if row['country'] == 'Germany')
    assert lead['url'].startswith('csv:') and 'sales' not in lead['url']
    assert lead['telegram_username'] == 'pen_sales' and lead['whatsapp'] == '+49123456789'
    assert json.loads(lead['assessment_json'])['budget_status'] == 'currency_mismatch'


@pytest.mark.parametrize('bad_cell, replacement', [
    ('@sport_sales', 'https://t.me/sport_sales/42'),
    ('@sport_sales', '@sport_bot'),
    ('@sport_sales', '@share'),
    ('sales@sport.example', 'no-reply@sport.example'),
    ('sales@sport.example', 'help@avito.ru'),
    ('sales@sport.example', '"buyer@example.org\nBcc: other@example.org"'),
    ('https://sport.example/ball', 'https://user:secret@example.com'),
    ('https://sport.example/ball', 'https://sport.example/?token=supersecret'),
    ('https://sport.example/ball', 'http://127.0.0.1/'),
    ('https://sport.example/ball', 'javascript:alert(1)'),
    ('Sport', '<script>alert(1)</script>'),
])
def test_bad_row_cannot_leak_into_issues(bad_cell, replacement):
    job = db.add_job('Мячи', 'Футбольный мяч')
    report = import_offers(job, HEADER + BALL.replace(bad_cell, replacement), preview=False)
    assert report['skipped'] == 1 and not db.list_leads()
    assert replacement not in str(report['issues']) and 'secret' not in str(report['issues'])


def test_custom_orthopedic_goods_and_no_implicit_contact_extraction():
    job = db.add_job('Обувь', 'Ортопедическая обувь и стельки на заказ')
    sample = ('Товар\tПродавец\tСтрана\tСсылка\tОписание\n'
              'Ортопедические стельки\tСалон\tRU\thttps://example.org/a\tНа заказ @someone\n'
              'Ортопедические стельки\tСклад\tRU\thttps://example.org/b\tГотовые\n'
              'Подушки\tДом\tRU\thttps://example.org/c\tОртопедическая обувь на заказ\n')
    assert import_offers(job, sample, preview=False)['added'] == 1
    assert not db.list_leads()[0]['telegram_username']


def test_model_requires_matching_digits_and_skips_accessories():
    job = db.add_job('Телефон', 'Xiaomi 17 Pro Max 512 GB', 'CN')
    sample = ('Товар\tПродавец\tСтрана\tEmail\tЦена\n'
              'Xiaomi 17 Pro Max 256 GB\tAlpha\tCN\tsales@alpha.example\t500 USD\n'
              'Чехол Xiaomi 17 Pro Max 512 GB\tBeta\tCN\tsales@beta.example\t20 USD\n'
              'Xiaomi 17 Pro Max 512 GB\tGamma\tКитай\tsales@gamma.example\t')
    report = import_offers(job, sample)
    assert report['examples'] == ['Gamma'] and report['skipped'] == 2


@pytest.mark.parametrize('sample', ['', 'Товар,Страна\nмяч,KZ', HEADER + BALL + '"unterminated',
                                    HEADER.replace('Цена', 'email') + BALL])
def test_malformed_file_never_partially_saved(sample):
    job = db.add_job('Мячи', 'Футбольный мяч')
    with pytest.raises(ValueError):
        import_offers(job, sample, preview=False)
    assert not db.list_leads()
