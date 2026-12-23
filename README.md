# Shopping Agent v2 — recovery

**Актуальный запуск и границы текущей версии: [DEMO.md](DEMO.md).** Дважды нажмите START_DEMO.bat для изолированной учебной панели без ключей. Предыдущая инструкция ниже описывает исходный проект; новое сравнение предложений не требует установки пакетов.

Локальный агент-помощник для поиска публичных предложений товаров и первичной переписки с продавцами.

## Уже реализовано

- до 10+ направлений поиска (`jobs`);
- поиск по нескольким странам через поисковый API;
- извлечение публично указанных Telegram/email/WhatsApp контактов со страниц, где автоматический доступ разрешён;
- Telegram user accounts через официальный Telegram API/Telethon;
- необязательный **постоянный SOCKS5-прокси на конкретный Telegram-аккаунт**;
- Gmail OAuth, без хранения пароля Gmail;
- единая база SQLite;
- очередь первичных сообщений;
- ручное подтверждение сообщений по умолчанию;
- экспериментальный автодиалог Telegram после ответа продавца;
- если продавец прислал адрес USDT-кошелька, агент прекращает переговоры и переводит сделку в `ready_for_review`;
- **никаких автоматических криптоплатежей**.

## Важно

Используй только свои аккаунты и соблюдай правила площадок. Ограничения и прокси в проекте предназначены для стабильного подключения и приватности, а не для обхода антиспам-защит.

## Быстрый старт Windows

1. Распакуй проект.
2. Запусти `START_HERE.bat`.
3. После установки активируй окружение:

```bat
.venv\Scripts\activate
```

4. Запусти мастер:

```bat
python -m src.app setup
```

### Telegram

1. Открой `my.telegram.org`.
2. Войди под своим номером.
3. Создай API application.
4. Получи `api_id` и `api_hash`.
5. Введи их в `python -m src.app setup`.
6. Затем:

```bat
python -m src.app connect-telegram --account tg_main
```

Код входа вводится **только у тебя на компьютере**. Файл сессии хранится в `sessions/`.

### Gmail

Google требует OAuth.

1. Создай Google Cloud project.
2. Включи Gmail API.
3. Создай OAuth Client ID типа **Desktop app**.
4. Скачай JSON и положи в корень проекта как `credentials.json`.
5. Добавь Gmail через `python -m src.app setup`.
6. Запусти:

```bat
python -m src.app connect-gmail --account gmail_main
```

Откроется браузер, где ты сам разрешишь доступ.

## Поиск

Для первого поискового коннектора используется Serper API. Создай `.env` из `.env.example` и добавь:

```env
SERPER_API_KEY=...
```

Если ключ пока не хочешь покупать/создавать, Telegram и Gmail можно настроить без него.

## Первое направление

```bat
python -m src.app add-job ^
  --name "Xiaomi 17 Pro Max" ^
  --query "Xiaomi 17 Pro Max 12/512" ^
  --countries "Россия,Узбекистан,Китай" ^
  --max-price 850 ^
  --currency USD ^
  --payment USDT
```

Проверить:

```bat
python -m src.app jobs
```

Поиск:

```bat
python -m src.app search-offers --id 1
python -m src.app compare-offers --job 1
```

Создать сообщения продавцам, НО не отправлять:

```bat
python -m src.app plan-outreach --job 1
python -m src.app outbox --status pending
```

Подтвердить:

```bat
python -m src.app approve --id 1
python -m src.app send-approved --id 1
```

Слушать Telegram:

```bat
python -m src.app listen-telegram --account tg_main
```

Автоматический ответ отключён в восстановленной версии. Прослушивание только сохраняет входящие:

```bat
python -m src.app listen-telegram --account tg_main
```

На первом тесте лучше запускать **без** `--auto-process`, чтобы сначала посмотреть входящие самому.

## Что ещё не готово

- WhatsApp Cloud API: добавим следующим модулем;
- умный LLM-разбор свободного текста: сейчас используется осторожный rule-based сценарий;
- полноценная веб-панель;
- специализированные коннекторы для маркетплейсов;
- автоматический пересчёт валют и ранжирование предложений;
- расписание 24/7 на VPS.

## Безопасность

Не отправляй никому:
- Telegram login code;
- 2FA-пароль;
- `api_hash`;
- `credentials.json`;
- Gmail OAuth token;
- `.session`;
- seed-фразу или private key криптокошелька.

Адрес кошелька продавца можно хранить как публичный реквизит сделки. Seed/private key твоего кошелька агенту не нужен.
