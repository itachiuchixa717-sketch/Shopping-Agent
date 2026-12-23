import asyncio
import json
import threading
import time
import webbrowser
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from dotenv import dotenv_values

from . import db
from .agent import (dry_run_job, plan_outreach, search_job, search_plan, send_approved, discovery_plan,
                    job_countries, country_key, DEFAULT_SOURCES, CATALOGS, apply_filters, choose_channel)
from .search import ebay, group_offers, marketplace
from .search.imports import import_offers
from .templates import first_message, language_for
from .config import BASE_DIR, load_accounts
from .search.provider import provider_status
from .search.settings import save_serper_key, save_searxng_url


ACTIVITY = []
ACTIVITY_LOCK = threading.Lock()
SEARCH_LOCK = threading.Lock()
GROUP_LOCK = threading.Lock()
SEARCH_THREAD = None


def rowdict(row):
    return dict(row)


def remember(event, detail="", ok=True):
    item = {
        "time": time.strftime("%H:%M:%S"),
        "event": event,
        "detail": str(detail or ""),
        "ok": ok,
    }
    with ACTIVITY_LOCK:
        ACTIVITY.insert(0, item)
        del ACTIVITY[80:]
    return item


def state():
    accounts = load_accounts()
    values = dotenv_values(BASE_DIR / ".env")
    jobs = [rowdict(x) for x in db.list_jobs()]
    for job in jobs:
        job['markets'] = [{'name': c, 'code': country_key(c), 'catalog': CATALOGS.get(country_key(c))}
                          for c in job_countries(job)]
        job['links'] = marketplace.links(job['query'], [c['code'] for c in job['markets']])
    leads = [rowdict(x) for x in db.list_leads()]
    leads.sort(key=lambda x: (x.get('fit_score') or 0, x['id']), reverse=True)
    for lead in leads:
        lead['assessment'] = json.loads(lead.get('assessment_json') or '{}')
        lead.pop('assessment_json', None)
        for field in ('wallet_address', 'wallet_network'):
            lead.pop(field, None)
    outbox = [rowdict(x) for x in db.list_outbound()]
    inbound = [rowdict(x) for x in db.list_inbound()[:20]]
    counts = {
        "jobs": len(jobs),
        "leads": len(leads),
        "pending": sum(1 for x in outbox if x["status"] == "pending"),
        "approved": sum(1 for x in outbox if x["status"] == "approved"),
        "sent": sum(1 for x in outbox if x["status"] == "sent"),
        "review": sum(1 for x in leads if x["status"] == "ready_for_review"),
        "suitable": sum(1 for x in leads if x.get('fit_label') in ('strong', 'possible')),
    }
    telegram = []
    for item in accounts.get("telegram", []):
        proxy = item.get("proxy") or {}
        request = item.get("proxy_request") or {}
        allocation = item.get("proxy_allocation") or {}
        telegram.append({
            "key": item.get("key"),
            "enabled": item.get("enabled", True),
            "connected": bool(item.get("connected")),
            "proxy": bool(proxy),
            "country_request": request.get("country"),
            "allocation_state": allocation.get("state"),
        })
    with ACTIVITY_LOCK:
        activity = list(ACTIVITY)
    return {
        "env": {
            "serper_key": bool(values.get("SERPER_API_KEY")),
            "ebay": ebay.configured(),
            "nineproxy_local_api": bool(values.get("NINEPROXY_LOCAL_API_URL")),
            "nineproxy_public_key": bool(values.get("NINEPROXY_API_KEY")),
        },
        "accounts": {
            "telegram": telegram,
            "gmail": [
                {"key": x.get("key"), "enabled": x.get("enabled", True), "token": bool(x.get("token_path"))}
                for x in accounts.get("gmail", [])
            ],
        },
        "counts": counts,
        "search_provider": provider_status(),
        "search_runs": [{k: v for k, v in run.items() if k != 'detail_json'} for run in db.list_search_runs(50)],
        "jobs": jobs,
        "leads": leads,
        "outbox": list(reversed(outbox)),
        "inbound": inbound,
        "activity": activity,
    }


def create_job(payload):
    query = payload.get('query', '').strip()
    if not query or len(query) > 250:
        raise ValueError('Укажите товар длиной до 250 символов.')
    filters = {k: payload.get(k, '').strip() for k in ('countries', 'exclude_countries', 'origin_country')}
    if not job_countries(filters):
        raise ValueError('Все выбранные страны исключены. Измените фильтры.')
    max_price = payload.get("max_price")
    max_price = float(max_price) if str(max_price or "").strip() else None
    job_id = db.add_job(
        payload.get("name", "").strip() or query,
        query,
        payload.get("countries", "").strip(),
        max_price,
        payload.get("currency", "USD").strip() or "USD",
        payload.get("condition", "new").strip() or "new",
        payload.get("payment", "USDT").strip() or "USDT",
        False,
        payload.get("origin_country", "Russia").strip() or "Russia",
        payload.get("exclude_countries", "").strip() or None,
    )
    remember("Добавлено направление", query)
    return {"job_id": job_id}


def positive_int(payload, name, default=None):
    value = payload.get(name, default)
    if value is None or value == "":
        return default
    value = int(value)
    if value < 1:
        raise ValueError(f"{name} must be positive")
    return value


def start_discovery(job_id, per_country=5, sources=None):
    global SEARCH_THREAD
    sources = DEFAULT_SOURCES if sources is None else sources
    plan = discovery_plan(job_id, sources, per_country=per_country)
    if not 1 <= per_country <= 10:
        raise ValueError('От 1 до 10 результатов на запрос.')
    with SEARCH_LOCK:
        if SEARCH_THREAD is not None and SEARCH_THREAD.is_alive():
            raise ValueError('Поиск уже выполняется. Ход работы показан над результатами.')
        run_id = db.start_search_run(job_id, {'current': 'Подготовка поиска', 'queries_total': len(plan),
                                            'queries_done': 0, 'checked': 0, 'added': 0, 'errors': []})
        def worker():
            try:
                added = search_job(job_id, per_country, sources, run_id)
                run = next(r for r in db.list_search_runs() if r['id'] == run_id)
                remember(run['detail']['current'], f'Новых объявлений — {added}', ok=run['status'] == 'completed')
            except Exception:
                # Details are recorded by search_job; do not dump request objects/keys.
                run = next(r for r in db.list_search_runs() if r['id'] == run_id)
                if run['status'] == 'running':
                    run['detail'].update(current='Поиск прерван', errors=['Не удалось запустить поиск.'])
                    db.update_search_run(run_id, run['detail'], 'failed')
                remember(run['detail']['current'], 'Подробности в отчёте по направлению.', ok=False)
        SEARCH_THREAD = threading.Thread(target=worker, daemon=True, name=f'discovery-{run_id}')
        SEARCH_THREAD.start()
    remember('Поиск запущен', f"Запросов — {len(plan)}")
    return {'run_id': run_id, 'started': True}


def run_action(action, payload):
    job_id = positive_int(payload, "job_id") if "job_id" in payload else None
    if action == "create-job":
        return create_job(payload)
    if action in ('import-offers', 'market-links', 'bookmark', 'group-search', 'draft', 'queue-draft'):
        job = dict(db.get_job(job_id) or {})
        if not job:
            raise ValueError('Направление не найдено.')
        codes = [country_key(c) for c in job_countries(job)]
    if action == 'import-offers':
        report = import_offers(job_id, payload.get('csv_text'), payload.get('source_name'),
                               preview=payload.get('preview') is not False)
        if report['added']:
            remember('Импорт завершён', f"Добавлено объявлений — {report['added']}")
        return report
    if action == 'market-links':
        return marketplace.links(job['query'], codes, translate=True)
    if action == 'bookmark':
        return marketplace.bookmark(job, codes, payload)
    if action in ('group-list', 'group-search'):
        account = payload.get('account')
        with GROUP_LOCK:
            if action == 'group-list':
                return asyncio.run(group_offers.list_groups(account))
            pairs = asyncio.run(group_offers.find_group_offers(
                account, payload.get('group_id'), job, positive_int(payload, 'per_country', 5)))
        added = 0
        for result, assessment in pairs:
            apply_filters(job, result, assessment)
            _, new = db.save_candidate(job_id, result, None, assessment)
            added += int(new)
        remember('Поиск в Telegram', f'Объявлений — {len(pairs)}, новых — {added}')
        return {'checked': len(pairs), 'added': added}
    if action in ('draft', 'queue-draft'):
        lead = dict(db.get_lead(positive_int(payload, 'lead_id')) or {})
        if not lead or lead['job_id'] != job_id or lead['fit_label'] == 'unlikely':
            raise ValueError('Выберите подходящее предложение.')
        lang = payload.get('language') or language_for(job, {'country': lead['country'] or lead['query_country']})
        if lang not in ('de', 'en', 'ru', 'tr', 'zh'):
            raise ValueError('Неизвестный язык.')
        channel, key = None, None
        if lead['status'] == 'new' and lead['seller_type'] not in ('channel', 'marketplace', 'non_seller'):
            channel, key = choose_channel(lead)
        if action == 'draft':
            return dict(body=first_message(job, lead, lang), language=lang, channel=channel)
        body = str(payload.get('body') or '').strip()
        if not channel or not 1 <= len(body) <= 3000:
            raise ValueError('Проверьте текст, доступность контакта и подключение аккаунта.')
        mid = db.queue_outbound(lead['id'], channel, key, body, approved=False)
        db.set_lead_stage(lead['id'], 'asked_availability', status='contact_planned')
        return {'message_id': mid}
    if action in ('approve-message', 'send-message'):
        mid = positive_int(payload, 'message_id')
        if not mid:
            raise ValueError('Выберите конкретное сообщение.')
        if action == 'approve-message':
            return {'approved': db.approve_outbound(mid=mid)}
        return {'attempted': asyncio.run(send_approved(limit=1, message_id=mid))}
    if action == 'save-search-key':
        result = save_serper_key(payload.get('key'))
        remember('Поиск настроен', 'Ключ сохранён локально; проверка соединения произойдёт при поиске.')
        return result
    if action == 'save-searxng-url':
        result = save_searxng_url(payload.get('url'))
        remember('Поиск настроен', 'Адрес SearXNG сохранён локально; проверка соединения произойдёт при поиске.')
        return result
    if action == 'discovery-plan':
        return {'search_plan': discovery_plan(job_id, payload.get('sources'),
                                              per_country=positive_int(payload, 'per_country', 5))}
    if action == "dry-run":
        rows = dry_run_job(job_id, positive_int(payload, "per_country", 8), positive_int(payload, "limit", 5))
        remember("dry run", f"job #{job_id}: {len(rows)} preview(s)")
        return {"previews": rows}
    if action == "search-plan":
        rows = search_plan(job_id)
        remember("search plan", f"job #{job_id}: {len(rows)} query/queries")
        return {"search_plan": rows}
    if action == "search-job":
        return start_discovery(job_id, positive_int(payload, 'per_country', 5), payload.get('sources'))
    if action == "plan-outreach":
        queued = plan_outreach(job_id, False)
        remember('Подготовка сообщений', f'Создано черновиков: {queued}. ' + ('Проверьте кандидатов и подключённые аккаунты.' if not queued else 'Ожидают одобрения.'))
        return {"queued": queued}
    if action == "approve-all":
        count = db.approve_outbound(all_pending=True)
        remember('Одобрение сообщений', f'Одобрено: {count}')
        return {"approved": count}
    if action == "send-one":
        attempted = asyncio.run(send_approved(limit=1))
        remember("send approved", f"{attempted} attempt(s)")
        return {"attempted": attempted}
    raise ValueError("Unknown action")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        return

    def send_json(self, payload, status=200):
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/" or self.path.startswith("/?"):
            data = Path(__file__).with_name('dashboard.html').read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if self.path == "/api/state":
            self.send_json({"ok": True, "state": state()})
            return
        self.send_json({"ok": False, "error": "Not found"}, 404)

    def do_POST(self):
        if self.path != "/api/action":
            self.send_json({"ok": False, "error": "Not found"}, 404)
            return
        try:
            origin = self.headers.get('Origin')
            if origin and origin not in (f'http://127.0.0.1:{self.server.server_port}', f'http://localhost:{self.server.server_port}'):
                raise ValueError('Запрос разрешён только из локальной панели.')
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 6500000:
                raise ValueError('Некорректный размер запроса.')
            payload = json.loads(self.rfile.read(length) or b"{}")
            action = payload.pop("action")
            result = run_action(action, payload)
            self.send_json({"ok": True, "result": result})
        except Exception as exc:
            reason = str(exc) if isinstance(exc, ValueError) else 'Не удалось выполнить действие. Проверьте параметры.'
            remember("Ошибка", reason, ok=False)
            self.send_json({"ok": False, "error": reason}, 400)


def run(host="127.0.0.1", port=8765, open_browser=True):
    if host not in ("127.0.0.1", "localhost"):
        raise ValueError("Dashboard only binds to 127.0.0.1/localhost")
    db.init_db()
    db.interrupt_search_runs()
    server = ThreadingHTTPServer((host, port), Handler)
    url = f"http://{host}:{server.server_port}/"
    remember("dashboard started", url)
    print("Dashboard:", url)
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nDashboard stopped")
    finally:
        server.server_close()
