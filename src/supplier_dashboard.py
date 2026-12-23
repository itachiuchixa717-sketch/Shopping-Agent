"""Supplier-workflow UI. No external send or order routes exist."""
from . import supplier_workflow as wf

STAGES={"discovered":"Найден","draft_ready":"Черновик готов, не отправлен","needs_clarification":"Нужно уточнение",
        "review_ready":"Условия собраны","unavailable":"Нет наличия"}
COMPARISON={"within_budget":"В рамках бюджета","over_budget":"Выше бюджета","shipping_unknown":"Доставка неизвестна",
            "other_currency":"Другая валюта, не сравнивается","quote_unknown":"Цена не подтверждена",
            "moq_too_high":"Минимальная партия выше запроса","unavailable":"Нет наличия"}
REVIEW={"pending":"Ожидает решения","shortlisted":"Ручной список","rejected":"Отклонено"}
MSG={"draft":"Черновик запроса (не отправлен)","simulated_reply_1":"Вымышленный ответ №1",
     "draft_followup":"Черновик уточнения (не отправлен)","simulated_reply_2":"Вымышленный ответ №2"}
SOURCE={"fixture":"Учебные поставщики (все данные синтетические)","live_catalog":"Официальный открытый каталог Dinilu (один поставщик)"}
EVENT={"created":"Создано","searched":"Поиск","draft":"Черновик","simulation":"Симуляция","review":"Ручное решение"}

def render(token,selected=None,message=""):
    from .dashboard import h,input_,page
    dirs=wf.directions()
    job=next((x for x in dirs if x["id"]==selected),None) if selected else (dirs[-1] if dirs else None)
    base=f'<input type="hidden" name="token" value="{h(token)}">'
    contents="""<h1>Shopping Agent — поиск поставщиков и переговоры</h1>
    <p><strong>Безопасный демонстрационный режим:</strong> только локальные черновики и явно вымышленные ответы для учебных поставщиков; сообщений, заказов и платежей нет.</p>
    <style>.suppliercard{border:1px solid #d5deeb;border-radius:10px;padding:14px;margin:12px 0}
    .suppliercard h3{margin:0 0 8px}pre{white-space:pre-wrap;overflow-wrap:anywhere;margin:4px 0 8px;padding:10px;background:#edf3fb;border-radius:6px;font:inherit}
    .meta{font-weight:bold;color:#2355a0}.note{font-size:13px;color:#42526b}.steps{display:flex;flex-wrap:wrap;gap:8px}.pill{padding:6px 12px;border-radius:6px;background:#dce7f7}</style>"""
    contents+=f'<p class="msg">{h(message)}</p><nav>'+''.join(f'<a href="/?job={x["id"]}">{h(x["name"])} ({h(x["mode"])})</a>' for x in dirs)+'</nav>'
    contents+='<section><h2>1. Новое направление → поиск</h2>'
    contents+=f'<form method="post">{base}<input type="hidden" name="action" value="supplier-create">{input_("name","Название","Канцтовары",True)}{input_("query","Что ищем?","карандаши",True)}{input_("quantity","Количество, шт.","1000",True)}{input_("countries","Страны (через запятую)","CN,UZ,KZ")}{input_("destination","Город/страна доставки (без адреса)","Ташкент")}{input_("budget","Общий бюджет (с доставкой)","200",True)}{input_("currency","Валюта ISO","USD",True)}'
    contents+='<label>Состояние<select name="condition"><option value="new">Новое</option><option value="any">Любое</option></select></label>'
    contents+='<label>Оплата (только предпочтение)<select name="payment"><option value="unspecified">Уточнить варианты</option><option value="invoice">По счёту после проверки</option><option value="card">Уточнить карту</option></select></label>'
    contents+='<label>Источник<select name="mode"><option value="fixture">Учебные поставщики: карандаши, ручки, блокноты</option><option value="live_catalog">Публичный каталог Dinilu NL (интернет, 1 поставщик)</option></select></label><button>Создать и найти поставщиков</button></form>'
    contents+='<p class="note">Учебный каталог фильтрует конкретные виды продукции; неизвестные товары дают честный ноль. Живой каталог отправляет только запрос каталога, не запрос сделки. Для него очистите страны или добавьте NL. Реальные цены и условия не имитируются.</p></section>'
    if not job:return page(contents)
    jid=job["id"];rows=wf.results(jid)
    def form(action,button,cid=None,extra=""):
        item=f'<input type="hidden" name="candidate" value="{cid}">' if cid else ""
        return f'<form method="post">{base}<input type="hidden" name="job" value="{jid}"><input type="hidden" name="action" value="{action}">{item}{extra}<button>{button}</button></form>'
    contents+=f'<section><h2>2. {h(job["name"])} · {h(job["query"])}</h2><p>{h(SOURCE[job["mode"]])} · {h(job["quantity"])} шт. · бюджет {h(job["max_price"])} {h(job["currency"])} · страны {h(job["countries"] or "любые")}</p>'
    counters=[("Найдено",len(rows)),("Черновики",sum(x["stage"]!="discovered" for x in rows)),("Условия",sum(x["stage"]=="review_ready" for x in rows)),("Ручной список",sum(x["review"]=="shortlisted" for x in rows))]
    contents+='<div class="steps">'+''.join(f'<span class="pill">{label}: {count}</span>' for label,count in counters)+'</div>'
    contents+=form("supplier-search","Повторить поиск (без дублей)")
    if not rows:contents+='<p>Совпадений пока нет. Смотрите журнал: недоступность источника не считается результатом.</p>'
    for x in rows:
        stage=x["stage"];cid=x["id"]
        qty=job["quantity"]
        total=(f'{x["total"]} {x["currency"]}' if x["total"] is not None else "неизвестен")
        price=(f'{x["unit_price"]} {x["currency"]}/шт.' if x["unit_price"] is not None else "не подтверждена")
        shipping=(f'{x["shipping"]} {x["currency"]}' if x["shipping"] is not None else "не подтверждена")
        stock={1:"есть",0:"нет",None:"не подтверждено"}[x["available"]]
        contents+=f'<article class="suppliercard"><h3>{h(x["seller"])} — {h(x["title"])}</h3><div class="meta">{h(STAGES[stage])} · {h(REVIEW[x["review"]])}</div>'
        if x["source"]=="fixture":
            contents+='<p class="note">Вымышленный поставщик и условия. Внешней переписки не было.</p>'
        else:
            contents+=f'<p><a href="{h(x["url"])}" target="_blank" rel="noopener noreferrer">Официальная карточка товара</a> · источник: <a href="{h(x["source_url"])}" target="_blank" rel="noopener noreferrer">открытый каталог</a></p>'
        contents+=f'<p class="note">{h(x["country"])} · {h(x["observed_at"][:19].replace("T"," "))} UTC · {h(x["note"])}</p>'
        contents+=f'<p>Наличие: {stock} · MOQ: {h(x["moq"])} · цена: {h(price)} · доставка: {h(shipping)} · итог за {qty} шт.: <strong>{h(total)}</strong> · {h(COMPARISON[x["comparison"]])}</p>'
        if x["delivery"] is not None:
            contents+=f'<p>Срок: {h(x["delivery"])} · гарантия: {h(x["warranty"])} · условия оплаты: {h(x["payment"])}.</p>'
        if stage=="discovered":
            contents+=form("supplier-draft","Подготовить индивидуальный черновик",cid)
        elif stage in ("draft_ready","needs_clarification") and x["source"]=="fixture":
            button="Сымитировать ответ поставщика" if stage=="draft_ready" else "Сымитировать ответ на уточнение"
            contents+=form("supplier-simulate",button,cid)
        elif x["source"]!="fixture":
            contents+='<p class="note">Реальному поставщику письмо не отправлялось; симуляция не подменяет его ответ.</p>'
        for m in wf.messages(cid):
            contents+=f'<details {"open" if m["kind"] in ("draft","draft_followup","simulated_reply_2") else ""}><summary>{h(MSG[m["kind"]])}</summary><pre>{h(m["body"])}</pre></details>'
        review_options=["pending","rejected"]
        if stage=="review_ready" and x["comparison"]=="within_budget":review_options.append("shortlisted")
        options='<label>Ручное решение<select name="status">'+''.join(f'<option value="{k}" {"selected" if x["review"]==k else ""}>{v}</option>' for k,v in REVIEW.items() if k in review_options)+'</select></label>'
        contents+=form("supplier-review","Сохранить решение (без заказа)",cid,options)
        contents+='</article>'
    contents+='</section><section><h2>3. Журнал действий</h2><ul>'
    for e in wf.events(jid):
        contents+=f'<li>{h(e["created_at"][:19].replace("T"," "))} UTC · {h(EVENT.get(e["action"],e["action"]))}: {h(e["detail"])}</li>'
    return page(contents+'</ul></section>')

def handle(get):
    action=get("action")
    if action=="supplier-create":
        jid=wf.create_direction(**{k:get(k) for k in ("name","query","quantity","countries","destination","budget","currency","condition","payment","mode")})
        return jid,wf.discover(jid)
    jid=int(get("job"))
    wf.get_direction(jid)
    if action=="supplier-search":return jid,wf.discover(jid)
    if action not in ("supplier-draft","supplier-simulate","supplier-review"):
        raise ValueError("Разрешены только поиск, черновик, учебная симуляция и ручная проверка")
    cid=int(get("candidate"))
    if wf.candidate(cid)["job_id"]!=jid:raise ValueError("Поставщик относится к другому направлению")
    if action=="supplier-draft":wf.prepare_draft(cid);return jid,"Черновик создан локально; ничего не отправлено"
    if action=="supplier-simulate":stage=wf.simulate_reply(cid);return jid,"Учебный ответ: "+STAGES[stage]
    wf.review(cid,get("status"))
    return jid,"Ручное решение сохранено, заказа нет"
