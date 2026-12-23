"""Local-only review dashboard, independent of messaging services."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from html import escape
from urllib.parse import parse_qs, urlsplit
import json
import secrets
from . import db, offers
from .config import env

LABELS={"within_budget":"В рамках бюджета (известные расходы)","comparable":"Сравнимо",
"over_budget":"Выше бюджета","shipping_unknown":"Доставка не указана","other_currency":"Другая валюта",
"unverified_snippet":"Цена из поискового описания, не проверена","price_unknown":"Цена неизвестна","rejected":"Отклонено"}
REVIEW={"pending":"На проверке","shortlisted":"В список","rejected":"Отклонено"}
SOURCES={"manual":"Введено вручную","serper_snippet":"Поисковая выдача, не проверено","demo":"Учебные данные","apple_books":"Apple Books (цифровая книга)"}
def h(x): return escape(str(x if x is not None else "—"),quote=True)
def input_(name, label, value="", required=False, kind="text"):
    return f'<label>{h(label)}<input name="{h(name)}" value="{h(value)}" type="{kind}" {"required" if required else ""}></label>'
def table(rows, job_id, token):
    out=[]
    for x in rows:
        details=f'<small>{h(SOURCES[x["source"]])} · {h(x["observed_at"][:19].replace("T"," ")+" UTC" if x["source"]=="apple_books" else x["observed_at"][:10])} · {h(x["country"])}<br>{h(x["condition_text"])} {h(x["notes"])}</small>'
        form=f'<form method="post"><input type="hidden" name="token" value="{h(token)}"><input type="hidden" name="action" value="review"><input type="hidden" name="job" value="{job_id}"><input type="hidden" name="offer" value="{x["id"]}"><select name="status">'+"".join(f'<option value="{k}" {"selected" if x["review_status"]==k else ""}>{v}</option>' for k,v in REVIEW.items())+'</select><button>Сохранить</button></form>'
        out.append(f'<tr><td><a href="{h(x["url"])}" target="_blank" rel="noopener noreferrer">{h(x["title"])}</a><br>{details}</td><td>{h(x["price"])} {h(x["currency"])}</td><td>{h(x["shipping"])}</td><td>{h(x["total"])}</td><td>{h(LABELS[x["comparison"]])}</td><td>{form}</td></tr>')
    return '<table><thead><tr><th>Товар / источник</th><th>Цена</th><th>Доставка</th><th>Известный итог</th><th>Сравнение</th><th>Решение</th></tr></thead><tbody>'+''.join(out)+'</tbody></table>' if out else '<p>Нет предложений. Добавьте ссылку и цену вручную либо используйте настроенный поиск.</p>'
def render(token, selected=None, message=""):
    if env("SHOPPING_AGENT_SUPPLIER_DEMO"):
        from .supplier_dashboard import render as supplier_render
        return supplier_render(token,selected,message)
    jobs=db.list_jobs()
    job=db.get_job(selected) if selected else (jobs[0] if jobs else None)
    tab="".join(f'<a href="/?job={x["id"]}">{h(x["name"])} ({h(x["currency"])})</a>' for x in jobs)
    base=f'<input type="hidden" name="token" value="{h(token)}">'
    if env("SHOPPING_AGENT_BOOKS_DEMO"):
        return render_books(token,job,message)
    banner='<h2 style="color:#9e3f00">Учебный режим — все данные вымышлены, внешние запросы отключены</h2>' if env('SHOPPING_AGENT_DEMO') else ''
    contents=f'<h1>Shopping Agent — обзор предложений</h1>{banner}<p>Локальный прототип. Без автоматической оплаты или отправки сообщений. Цены не гарантируют наличие, доставку или таможенные расходы.</p><p class="msg">{h(message)}</p><nav>{tab}</nav><section><h2>Новое направление</h2><form method="post">{base}<input type="hidden" name="action" value="job">{input_("name","Название",required=True)} {input_("query","Товар / точная комплектация",required=True)} {input_("countries","Страны через запятую")}{input_("max_price","Бюджет",required=True)}{input_("currency","Валюта ISO","USD",True)}<button>Создать</button></form></section>'
    if job:
        jid=job["id"]
        b=base+f'<input type="hidden" name="job" value="{jid}">'
        contents+=f'<section><h2>{h(job["name"])} · бюджет {h(job["max_price"])} {h(job["currency"])}</h2><p>{h(job["query"])} · {h(job["countries"])}</p>'
        contents+=f'<form method="post">{b}<input type="hidden" name="action" value="offer">{input_("title","Название предложения",required=True)}{input_("url","Ссылка на товар",required=True)}{input_("price","Цена")}{input_("currency","Валюта ISO",job["currency"])}{input_("shipping","Стоимость доставки (0, если бесплатная)")}{input_("country","Страна")}{input_("condition_text","Состояние / комплектация")}{input_("notes","Примечание")}<button>Добавить/обновить</button></form>'
        if env("SHOPPING_AGENT_DEMO"):
            contents+=f'<form method="post">{b}<input type="hidden" name="action" value="demo-search"><button>Учебный поиск предложений</button></form><p>Учебный каталог содержит один тип товара: монитор 27 дюймов. Для других товаров результаты не подделываются.</p>'
        elif env("SERPER_API_KEY"):
            contents+=f'<form method="post">{b}<input type="hidden" name="action" value="search"><button>Поиск через Serper (расходует квоту)</button></form>'
        else:
            contents+='<p>Внешний поиск не настроен или отключён в учебном режиме. Ручной обзор работает без внешних ключей.</p>'
        contents+=table(offers.list_offers(jid),jid,token)+'</section>'
    return page(contents)

def page(contents):
    return """<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Shopping Agent</title><style>
body{font:15px system-ui;background:#f2f5fa;color:#17233c;max-width:1260px;margin:auto;padding:28px}
section{background:white;border:1px solid #d5deeb;border-radius:12px;padding:20px;margin-top:16px}
h1,h2{margin-top:0}form{display:flex;flex-wrap:wrap;gap:12px;align-items:end;margin:12px 0}
input,select,button{padding:10px;border:1px solid #c8d1df;border-radius:6px;font:inherit}
button{color:white;background:#2355a0;border:0;cursor:pointer}label{display:flex;flex-direction:column;gap:5px}
table{width:100%;border-collapse:collapse;overflow:auto}td,th{padding:12px;text-align:left;border-bottom:1px solid #ddd;vertical-align:top}
a{color:#2355a0;overflow-wrap:anywhere}nav a{margin-right:16px}.msg{color:#234a78}small{color:#666}</style></head><body>"""+contents+"</body></html>"
def render_books(token,job,message):
    from .books_demo import TRACK_ID, DEFAULT_STOREFRONTS
    b=f'<input type="hidden" name="token" value="{h(token)}">'
    contents='<h1>Shopping Agent — живые цены цифровых книг</h1>'
    contents+='<h2 style="color:#23613c">Онлайн-демо: отдельная база, официальный публичный Apple Search API</h2>'
    contents+='<p>Только одна электронная книга, разные витрины. Это реальные наблюдения цены, не вымышленные предложения. Нет регистрации, ключей, покупки или писем продавцам. Запрос отправляется только по кнопке. Наличие и возможность покупки из вашей страны не подтверждены.</p>'
    contents+=f'<p class="msg">{h(message)}</p>'
    if not job:return page(contents+'<p>Нет направления.</p>')
    jid=job["id"]
    contents+=f'<section><h2>{h(job["name"])}</h2><p>ID {TRACK_ID} · бюджет {h(job["max_price"])} {h(job["currency"])}. Суммы в других валютах не пересчитываются.</p>'
    contents+=f'<form method="post">{b}<input type="hidden" name="action" value="apple-books"><input type="hidden" name="job" value="{jid}">{input_("countries","Коды витрин (до трёх)",DEFAULT_STOREFRONTS,True)}<button>Запросить цены Apple Books</button></form>'
    contents+='<p>Например: us,gb,de. Если источник недоступен, статус будет показан; предыдущие записи сохраняют собственную дату наблюдения.</p>'
    rows=offers.list_offers(jid)
    contents+=table(rows,jid,token) if rows else '<p>Пока нет наблюдений. Нажмите кнопку поиска.</p>'
    return page(contents+'</section>')

def serve(port=8765, *, ready=None):
    offers.init_db()
    token=secrets.token_urlsafe(32)
    class Handler(BaseHTTPRequestHandler):
        def send_page(self,status,html):
            raw=html.encode("utf-8")
            self.send_response(status);self.send_header("Content-Type","text/html; charset=utf-8");self.send_header("Content-Length",str(len(raw)))
            self.send_header("Cache-Control","no-store");self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("Content-Security-Policy","default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
            self.send_header("Referrer-Policy","no-referrer");self.end_headers();self.wfile.write(raw)
        def allowed_host(self):
            return self.headers.get("Host","") in {f"127.0.0.1:{self.server.server_port}",f"localhost:{self.server.server_port}"}
        def do_GET(self):
            if not self.allowed_host(): return self.send_page(403,"Forbidden")
            try:
                path=urlsplit(self.path)
                if path.path!="/":return self.send_page(404,"Not found")
                q=parse_qs(path.query); jid=int(q["job"][0]) if "job" in q else None
                self.send_page(200,render(token,jid))
            except (ValueError, KeyError) as e:
                self.send_page(400,render(token,message=str(e)))
        def do_POST(self):
            if not self.allowed_host() or self.path!="/": return self.send_page(403,"Forbidden")
            origin=self.headers.get("Origin")
            if origin and origin not in {f"http://127.0.0.1:{self.server.server_port}",f"http://localhost:{self.server.server_port}"}:return self.send_page(403,"Forbidden")
            jid=None
            try:
                amount=int(self.headers.get("Content-Length","0"))
                if not 0<amount<=24000:return self.send_page(400,"Invalid body")
                values=parse_qs(self.rfile.read(amount).decode("utf-8"),keep_blank_values=True)
                def get(name,default=""):return values.get(name,[default])[0]
                if not secrets.compare_digest(get("token").encode("utf-8"),token.encode("ascii")):return self.send_page(403,"Forbidden")
                action=get("action")
                if env("SHOPPING_AGENT_SUPPLIER_DEMO"):
                    from .supplier_dashboard import handle
                    jid,message=handle(get)
                    self.send_page(200,render(token,jid,message));return
                books_mode=bool(env("SHOPPING_AGENT_BOOKS_DEMO"))
                if books_mode and action not in {"apple-books","review"}:raise ValueError("Only public book lookup and review are enabled")
                if action=="job":
                    name,query=get("name").strip(),get("query").strip()
                    if not name or not query:raise ValueError("Введите название и комплектацию")
                    price=offers.amount(get("max_price"),required=True)
                    jid=db.add_job(name,query,get("countries"),float(price),offers.currency_code(get("currency")), payment="manual")
                    message="Направление создано"
                else:
                    jid=int(get("job"))
                    if not db.get_job(jid): raise ValueError("Job not found")
                    if action=="apple-books":
                        from .books_demo import TRACK_ID
                        if not books_mode or db.get_job(jid)["query"] != "Apple Books ID "+TRACK_ID:
                            raise ValueError("Apple Books demo is not enabled for this job")
                        from .search.apple_books import lookup_report
                        report=lookup_report(TRACK_ID,get("countries").split(","),jid)
                        labels={"observed":"цена получена","unavailable":"источник недоступен","no_price":"нет цены"}
                        message=" · ".join(f"{country.upper()}: {labels[status]}" for country,status in report["storefronts"].items())
                    elif action=="offer":
                        offers.add_offer(jid,source="demo" if env("SHOPPING_AGENT_DEMO") else "manual",**{k:get(k) for k in ("title","url","price","currency","shipping","country","condition_text","notes")})
                        message="Предложение сохранено"
                    elif action=="review":
                        if int(get("offer")) not in {x["id"] for x in offers.list_offers(jid)}:raise ValueError("Offer not found")
                        offers.set_review(int(get("offer")),get("status"));message="Решение сохранено"
                    elif action=="demo-search":
                        if not env("SHOPPING_AGENT_DEMO"):raise ValueError("Учебный поиск недоступен вне демо")
                        from .demo import search_fixture
                        count=search_fixture(jid)
                        message=f"Учебный каталог: {count} уникальных ссылок" if count else "В учебном каталоге нет подходящих товаров"
                    elif action=="search":
                        message=f"Найдено уникальных ссылок: {offers.search_job_offers(jid)}"
                    else:raise ValueError("Unknown action")
                self.send_page(200,render(token,jid,message))
            except (ValueError,RuntimeError,ImportError,KeyError,OSError) as exc:
                self.send_page(400,render(token,jid,str(exc) if isinstance(exc,ValueError) else "Поиск или операция недоступны; проверьте настройки и соединение."))
        def log_message(self,fmt,*args): pass
    server=ThreadingHTTPServer(("127.0.0.1",port),Handler)
    if ready:ready(server)
    print(f"Shopping Agent: http://127.0.0.1:{server.server_port}/",flush=True)
    try: server.serve_forever()
    finally: server.server_close()
