"""Landing, dashboards, lists, search and signing pages."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
import json

import core
import flows
import ncanode
import views
from pages_common import (
    CATEGORY_LABELS, DEMO_USERS, DOC_TYPE_LABELS, action_item, apps_table, demo_accounts,
    expertise_name, filter_apps, fmt_size, notif_link, notif_mini, options, region_name, stat_card,
    status_options, tickets_table, unread_count,
)
from views import (
    PACKAGE_LABELS, ROLE_LABELS, avatar, badge, chip, copy_btn, empty_state, esc, fmt_date, fmt_dt,
    layout, money, page_head, qs, short_hash, stepper,
)


# ---------------------------------------------------------------------------
# Landing
# ---------------------------------------------------------------------------

def landing(conn) -> str:
    accounts = demo_accounts(conn)
    groups = [("customer", "Заказчик / проектировщик"), ("executor", "Экспертная организация"),
              ("staff", "Платформа (оператор / поддержка / аудит)")]
    cards_html = ""
    for portal, title in groups:
        cards = []
        for a in accounts:
            if a["portal"] != portal:
                continue
            cards.append(
                f'<a class="demo-card" href="/login?u={a["username"]}">'
                f'<div class="demo-top">{avatar(a["full_name"], "avatar-lg")}<span class="demo-role-tag">{esc(a["role_label"])}</span></div>'
                f'<b>{esc(a["full_name"])}</b>'
                f'<div class="demo-role">{esc(a["label"])}</div>'
                f'<p>{esc(a["desc"])}</p>'
                '<span class="btn btn-primary btn-sm">Войти в демо</span></a>'
            )
        cards_html += f'<div class="demo-group"><h3>{esc(title)}</h3><div class="demo-grid">{"".join(cards)}</div></div>'

    body = f"""
<section class="hero">
  <div class="hero-badge">Демо-стенд · Республика Казахстан</div>
  <h1>Комплексная вневедомственная экспертиза<br>в одном защищённом контуре</h1>
  <p class="hero-lead">НЦИС-КВЭ — негосударственная цифровая информационная система: заявки, проверка комплектности,
  договоры и АВР с ЭЦП, замечания и версии документов, чат сделки, техподдержка и неизменяемый аудит.</p>
  <div class="hero-actions">
    <a class="btn btn-primary btn-lg" href="#accounts">Выбрать демо-роль</a>
    <a class="btn btn-outline-light btn-lg" href="/search">Открыть быстрый поиск</a>
  </div>
  <div class="hero-stats">
    <div><b>7</b><span>демо-заявок на всех этапах</span></div>
    <div><b>8</b><span>логических БД в архитектуре</span></div>
    <div><b>RU / KK</b><span>локализация и форматы РК</span></div>
    <div><b>WORM</b><span>версии, подписи, аудит</span></div>
  </div>
</section>

<section class="feature-grid">
  <div class="card"><div class="feature-ico">ЭЦП</div><h3>Клиентская ЭЦП</h3>
    <p>NCALayer и eGov Mobile. Закрытый ключ не покидает устройство, сервер проверяет CMS через NCANode: signing intent, цепочку, срок, OCSP/CRL и TSA.</p></div>
  <div class="card"><div class="feature-ico">DOC</div><h3>Версии и генерация</h3>
    <p>DOCX-шаблоны → PDF: договор, приложения, АВР и заключение. Каждая версия — SHA-256, замена только новой версией.</p></div>
  <div class="card"><div class="feature-ico">TEN</div><h3>Изоляция тенантов</h3>
    <p>Тенант — экспертная организация: отдельные роли БД, RLS, изолированные префиксы S3, единый 404 для чужих объектов.</p></div>
  <div class="card"><div class="feature-ico">AUD</div><h3>Неизменяемый аудит</h3>
    <p>Append-only журнал с хеш-цепочкой, проверка целостности, экспорт в SIEM, временные гранты доступа поддержки.</p></div>
</section>

<section id="accounts" class="accounts-section">
  <div class="section-head"><h2>Демо-доступ</h2>
  <p class="muted">Вход по ЭЦП имитируется: выберите роль — система откроет соответствующий кабинет с реальными данными стенда (SQLite).</p></div>
  {cards_html}
  <div class="card note-card"><b>Что можно попробовать:</b>
    <ul class="ticks">
      <li>Подать заявку с чек-листом документов, вернуть на доработку и принять комплектность.</li>
      <li>Подписать договор по этапам (заказчик → подписант исполнителя) и увидеть переход в работу.</li>
      <li>Создать замечание, ответить с новой версией документа, принять/отклонить ответ.</li>
      <li>Сформировать и подписать заключение, завершить работы, подписать АВР и закрыть заявку.</li>
      <li>Запросить доступ поддержки, подтвердить грант, проверить целостность аудита и повторить интеграционное событие.</li>
    </ul>
  </div>
</section>
"""
    return layout(None, "Демо-стенд", body, wide=True)


# ---------------------------------------------------------------------------
# Dashboards
# ---------------------------------------------------------------------------

def _dash_customer(conn, user, apps) -> str:
    queue = flows.signing_queue(conn, user)
    unlocked = [r for r in queue if r["unlocked"]]
    by = Counter(a["status"] for a in apps)
    actions = []
    for a in apps:
        if a["status"] == "COMPLETENESS_REWORK":
            actions.append(action_item(a, "Заявка возвращена на доработку — исправьте и подайте повторно",
                                       "s-rework", f"/apps/{a['id']}?tab=documents"))
        elif a["status"] == "DRAFT":
            actions.append(action_item(a, "Черновик не подан", "s-draft", f"/apps/{a['id']}"))
        elif a["status"] == "IN_PROGRESS":
            open_rem = int(core.scalar(
                conn, "SELECT COUNT(*) FROM remarks WHERE application_id=? AND status='open'", (a["id"],)) or 0)
            if open_rem:
                actions.append(action_item(a, f"Замечаний ждут ответа: {open_rem}", "s-rework",
                                           f"/apps/{a['id']}?tab=remarks"))
    for r in unlocked:
        actions.append(action_item(r["app"], f"Требуется подпись: {r['document_title']}", "s-contract",
                                   f"/apps/{r['app']['id']}/sign/{r['id']}"))

    cards = "".join([
        stat_card("Требуют действия", len(actions), "подпись, доработка, замечания", "#actions", "stat-accent" if actions else ""),
        stat_card("В работе", by["IN_PROGRESS"] + by["ACT_SIGNING"], "экспертиза и подписание АВР", "/apps?status=IN_PROGRESS"),
        stat_card("Черновики", by["DRAFT"], "ещё не поданы", "/apps?status=DRAFT"),
        stat_card("Закрыто", by["CLOSED"], "завершённые заявки", "/apps?status=CLOSED"),
    ])
    actions_html = "".join(actions) if actions else empty_state(
        "Сейчас ничего не требует действия", "Мы сообщим, когда появятся замечания, запросы на подпись или решение по комплектности.",
        '<a class="btn btn-primary btn-sm" href="/apps/new">Создать заявку</a>')
    recent = apps[:5]
    body = f"""
<div class="queue-tabs">
  <a class="qtab" href="/apps?status=COMPLETENESS_REWORK">На доработке <b>{by['COMPLETENESS_REWORK']}</b></a>
  <a class="qtab" href="/apps?status=CONTRACT_SIGNING">Подписание договора <b>{by['CONTRACT_SIGNING']}</b></a>
  <a class="qtab" href="/apps?status=IN_PROGRESS">В работе <b>{by['IN_PROGRESS']}</b></a>
  <a class="qtab" href="/apps?status=ACT_SIGNING">Подписание АВР <b>{by['ACT_SIGNING']}</b></a>
</div>
"""
    return body + _dash_shell(conn, user, cards, actions_html, recent, "Мои последние заявки")


def _dash_executor(conn, user, apps) -> str:
    queue = flows.signing_queue(conn, user)
    unlocked = [r for r in queue if r["unlocked"]]
    incoming = [a for a in apps if a["status"] == "SUBMITTED"]
    contract_signing = [a for a in apps if a["status"] == "CONTRACT_SIGNING"]
    in_progress = [a for a in apps if a["status"] == "IN_PROGRESS"]
    act_signing = [a for a in apps if a["status"] == "ACT_SIGNING"]
    now = core.now_utc()
    overdue = [a for a in apps if a.get("deadline_at") and a["deadline_at"] < now and a["status"] not in core.TERMINAL]
    answered = []
    for a in in_progress:
        c = int(core.scalar(conn, "SELECT COUNT(*) FROM remarks WHERE application_id=? AND status='answered'", (a["id"],)) or 0)
        if c:
            answered.append((a, c))
    by = Counter(a["status"] for a in apps)

    actions = []
    for r in unlocked[:4]:
        actions.append(action_item(r["app"], f"Подписать: {r['document_title']}", "s-contract",
                                   f"/apps/{r['app']['id']}/sign/{r['id']}"))
    for a in incoming[:3]:
        actions.append(action_item(a, "Проверить комплектность заявки", "s-submitted", f"/apps/{a['id']}"))
    for a, c in answered[:3]:
        actions.append(action_item(a, f"Ответов на замечания ждут решения: {c}", "s-rework", f"/apps/{a['id']}?tab=remarks"))

    cards = "".join([
        stat_card("Входящие", len(incoming), "на проверке комплектности", "/apps?status=SUBMITTED"),
        stat_card("Ожидают моей подписи", len(unlocked), "доступные запросы на подпись", "/signing",
                  "stat-accent" if unlocked else ""),
        stat_card("В работе", len(in_progress), "активные экспертизы", "/apps?status=IN_PROGRESS"),
        stat_card("Просрочено", len(overdue), "срок истёк", "#overdue", "stat-danger" if overdue else ""),
    ])
    actions_html = "".join(actions) if actions else empty_state("Очередь действий пуста", "Новые заявки и запросы на подпись появятся здесь.")
    extra = ""
    if overdue:
        extra += '<div class="card" id="overdue"><h3>Просроченные заявки</h3>' + apps_table(overdue, True) + "</div>"
    if in_progress:
        extra += '<div class="card"><h3>В работе</h3>' + apps_table(in_progress[:5], True, "Нет заявок в работе") + "</div>"
    if incoming:
        extra += '<div class="card"><h3>Входящие на проверку комплектности</h3>' + apps_table(incoming, True, "Входящих нет") + "</div>"
    return _dash_shell(conn, user, cards, actions_html, None, "", extra_html=extra, recent_apps=None)


def _dash_operator(conn, user, apps) -> str:
    tenants = core.rows(conn, "SELECT * FROM tenants ORDER BY id")
    errs = core.rows(
        conn,
        """SELECT ie.*, a.public_number FROM integration_errors ie
           LEFT JOIN applications a ON a.id=ie.application_id WHERE ie.resolved_at IS NULL ORDER BY ie.id DESC""",
    )
    day_ago = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat(timespec="seconds").replace("+00:00", "Z")
    events24 = int(core.scalar(conn, "SELECT COUNT(*) FROM audit_log WHERE occurred_at >= ?", (day_ago,)) or 0)
    chain = core.verify_audit_chain(conn)
    cards = "".join([
        stat_card("Тенанты", len(tenants), "экспертные организации", "/tenants"),
        stat_card("Заявки", len(apps), "во всех организациях", "/apps"),
        stat_card("Ошибки интеграции", len(errs), "неурегулированные", "/integration",
                  "stat-danger" if errs else ""),
        stat_card("Целостность аудита", "OK" if chain["ok"] else "СБОЙ", f"{events24} событий за 24 ч", "/audit?verify=1",
                  "" if chain["ok"] else "stat-danger"),
    ])
    extra = ""
    if errs:
        rows = "".join(
            f'<tr><td><a href="/integration">{esc(e["error_code"])}</a></td><td>{esc(e.get("public_number") or "—")}</td>'
            f'<td>{esc(e["error_text"])}</td><td>{fmt_dt(e["created_at"])}</td></tr>' for e in errs[:5]
        )
        extra += (
            '<div class="card"><h3>Ошибки интеграции с госшлюзом</h3><div class="table-wrap"><table class="table"><thead>'
            "<tr><th>Код</th><th>Заявка</th><th>Ошибка</th><th>Когда</th></tr></thead>"
            f"<tbody>{rows}</tbody></table></div></div>"
        )
    return _dash_shell(conn, user, cards, "", apps[:6], "Последние заявки", extra_html=extra)


def _dash_support(conn, user) -> str:
    tickets = core.rows(
        conn,
        """SELECT t.*, u.full_name author_name, a.full_name assignee_name, app.public_number
           FROM tickets t LEFT JOIN users u ON u.id=t.created_by_user_id
           LEFT JOIN users a ON a.id=t.assignee_user_id
           LEFT JOIN applications app ON app.id=t.application_id ORDER BY t.updated_at DESC""",
    )
    now = core.now_utc()
    new_cnt = sum(1 for t in tickets if t["status"] in {"new", "reopened"})
    in_prog = sum(1 for t in tickets if t["status"] == "in_progress")
    waiting = sum(1 for t in tickets if t["status"] == "waiting_user")
    overdue = sum(1 for t in tickets if t["status"] not in {"resolved", "closed"} and t.get("sla_resolve_at") and t["sla_resolve_at"] < now)
    cards = "".join([
        stat_card("Новые", new_cnt, "ожидают первого ответа", "/support?status=new", "stat-accent" if new_cnt else ""),
        stat_card("В работе", in_prog, "взяты в работу", "/support?status=in_progress"),
        stat_card("Ждут ответа", waiting, "от пользователя", "/support?status=waiting_user"),
        stat_card("Просрочены", overdue, "SLA решения", "/support?status=overdue", "stat-danger" if overdue else ""),
    ])
    my_grants = core.rows(
        conn,
        """SELECT g.*, t.public_number ticket_number, a.public_number app_number
           FROM access_grants g JOIN tickets t ON t.id=g.ticket_id
           LEFT JOIN applications a ON a.id=g.application_id
           WHERE g.support_user_id=? ORDER BY g.id DESC LIMIT 5""",
        (user["id"],),
    )
    grant_rows = ""
    for g in my_grants:
        if g["status"] == "active":
            active = not g.get("valid_until") or g["valid_until"] > now
            st = chip("Активен до " + fmt_dt(g["valid_until"]) if active else "Истёк", "s-closed" if active else "s-draft")
        else:
            st = chip(pages_grant_label(g["status"]), pages_grant_class(g["status"]))
        grant_rows += (f'<tr><td><a href="/support/{g["ticket_id"]}">{esc(g["ticket_number"])}</a></td>'
                       f'<td>{esc(g.get("app_number") or "—")}</td><td>{st}</td></tr>')
    grants_card = (
        '<div class="card"><h3>Мои запросы доступа</h3>'
        + (f'<div class="table-wrap"><table class="table"><thead><tr><th>Тикет</th><th>Заявка</th><th>Статус</th></tr></thead>'
           f'<tbody>{grant_rows}</tbody></table></div>' if grant_rows else '<p class="muted">Запросов доступа пока нет.</p>')
        + "</div>"
    )
    extra = tickets_table(tickets[:8])
    body = f"""
{page_head("Техподдержка", "Очередь обращений, SLA и временные гранты доступа")}
<div class="cards">{cards}</div>
<div class="grid2">
  <div class="stack">
    <div class="card"><h3>Очередь тикетов <a class="small-link" href="/support">все →</a></h3>{extra}</div>
  </div>
  <aside class="stack">{grants_card}<div class="card"><h3>Уведомления</h3>{notif_mini(conn, user)}</div></aside>
</div>
"""
    return body


def pages_grant_label(status: str) -> str:
    from pages_common import GRANT_STATUS_LABELS
    return GRANT_STATUS_LABELS.get(status, status)


def pages_grant_class(status: str) -> str:
    from pages_common import GRANT_STATUS_CLASS
    return GRANT_STATUS_CLASS.get(status, "s-draft")


def _dash_auditor(conn, user) -> str:
    total = int(core.scalar(conn, "SELECT COUNT(*) FROM audit_log") or 0)
    failures = int(core.scalar(conn, "SELECT COUNT(*) FROM audit_log WHERE outcome<>'success'") or 0)
    last = core.row(conn, "SELECT * FROM audit_log ORDER BY id DESC LIMIT 1")
    chain = core.verify_audit_chain(conn)
    recent = core.rows(conn, "SELECT * FROM audit_log ORDER BY id DESC LIMIT 8")
    cards = "".join([
        stat_card("Событий в журнале", total, "append-only", "/audit"),
        stat_card("Отказы и ошибки", failures, "outcome ≠ success", "/audit?outcome=failure"),
        stat_card("Последняя запись", fmt_dt(last["occurred_at"]) if last else "—", "время события", "/audit"),
        stat_card("Целостность цепи", "OK" if chain["ok"] else "СБОЙ", f"проверено записей: {chain['checked']}",
                  "/audit?verify=1", "" if chain["ok"] else "stat-danger"),
    ])
    rows = "".join(
        f'<tr><td class="nowrap">{fmt_dt(e["occurred_at"])}</td><td>{esc(e.get("actor_name") or "Система")}</td>'
        f'<td><code>{esc(e["action_code"])}</code></td><td>{esc(e.get("entity_type") or "—")} {esc(e.get("entity_id") or "")}</td>'
        f'<td>{chip(e["outcome"], "s-closed" if e["outcome"] == "success" else "s-rejected")}</td>'
        f'<td><code>{esc(short_hash(e["record_hash"], 10))}</code></td></tr>' for e in recent
    )
    body = f"""
{page_head("Аудит безопасности", "Журнал действий, целостность хеш-цепочки и выгрузки")}
<div class="cards">{cards}</div>
<div class="grid2">
  <div class="stack">
    <div class="card">
      <h3>Проверка целостности хеш-цепочки</h3>
      <p>Цепочка проверяется последовательно: каждая запись содержит хеш предыдущей. Нарушение обнаруживается при изменении или удалении любой записи.</p>
      <div class="flash {'flash-ok' if chain['ok'] else 'flash-err'}">
        {'Целостность подтверждена' if chain['ok'] else 'Обнаружено расхождение в записи #' + str(chain.get('broken_id'))}.
        Проверено записей: {chain['checked']}; последний хеш: <code>{esc(chain.get('last_hash') or '—')}</code>
      </div>
      <div class="btn-row"><a class="btn btn-primary" href="/audit">Открыть журнал</a>
      <a class="btn btn-outline" href="/audit/export">Выгрузить журнал (JSON)</a></div>
    </div>
    <div class="card"><h3>Последние события</h3><div class="table-wrap"><table class="table"><thead>
      <tr><th>Время</th><th>Субъект</th><th>Действие</th><th>Объект</th><th>Исход</th><th>Хеш</th></tr></thead>
      <tbody>{rows}</tbody></table></div></div>
  </div>
  <aside class="stack"><div class="card"><h3>Уведомления</h3>{notif_mini(conn, user)}</div>
  <div class="card"><h3>Режим аудитора</h3><p class="muted">Аудитор не имеет доступа к содержимому заявок и документов — только к журналу событий и метаданным. Выгрузки и проверки фиксируются в аудите.</p></div></aside>
</div>
"""
    return body


def _dash_shell(conn, user, cards: str, actions_html: str, recent, recent_title: str,
                extra_html: str = "", recent_apps=None) -> str:
    left = ""
    if actions_html:
        left += f'<div class="card" id="actions"><h3>Требуют вашего действия</h3><div class="action-list">{actions_html}</div></div>'
    if recent_apps is not None:
        recent = recent_apps
    if recent is not None:
        left += (f'<div class="card"><h3>{esc(recent_title)} <a class="small-link" href="/apps">все →</a></h3>'
                 + apps_table(recent, show_customer=user["portal"] != "customer",
                              empty_text="Заявок пока нет",
                              empty_hint="Создайте первую заявку или дождитесь поступления.") + "</div>")
    left += extra_html
    right = (
        '<aside class="stack">'
        f'<div class="card"><h3>Уведомления <a class="small-link" href="/notifications">все →</a></h3>{notif_mini(conn, user)}</div>'
        '<div class="card"><h3>Нужна помощь?</h3><p class="muted">Опишите проблему в техподдержке — она увидит контекст только после вашего подтверждения доступа.</p>'
        '<a class="btn btn-outline btn-sm" href="/support?new=1">Обратиться в поддержку</a></div>'
        "</aside>"
    )
    return f'<div class="cards">{cards}</div><div class="grid2"><div class="stack">{left}</div>{right}</div>'


def dashboard(conn, user: dict, msg=None, err=None) -> str:
    apps = core.visible_apps(conn, user)
    role = user["role"]
    unread = unread_count(conn, user)
    if role == "customer":
        body = _dash_customer(conn, user, apps)
        sub = "Заявки, замечания, подписи и статусы экспертизы"
    elif role in {"tenant_admin", "team_lead", "expert", "signer"}:
        body = _dash_executor(conn, user, apps)
        sub = "Очереди комплектности, подписания и экспертизы"
    elif role == "operator_admin":
        body = _dash_operator(conn, user, apps)
        sub = "Тенанты, интеграция и контроль аудита"
    elif role == "support":
        body = _dash_support(conn, user)
        sub = "Тикеты и гранты доступа"
    else:
        body = _dash_auditor(conn, user)
        sub = "Журнал событий и целостность"
    hour = datetime.now(views.TZ).hour
    hello = "Доброе утро" if 5 <= hour < 12 else ("Добрый день" if 12 <= hour < 18 else "Добрый вечер")
    first_name = (user["full_name"].split() or [""])[-1]
    head = page_head(f"{hello}, {esc(first_name)}!", f"{esc(ROLE_LABELS.get(role, role))} · {sub}",
                     crumbs=f'<span>{fmt_date(core.now_utc())}</span>')
    return layout(user, "Главная", head + body, active="home", unread=unread, msg=msg, err=err)


def apps_list(conn, user: dict, query: dict, msg=None, err=None) -> str:
    all_apps = core.visible_apps(conn, user)
    q = (query.get("q") or "").strip()
    status = query.get("status") or ""
    date_from = query.get("date_from") or ""
    date_to = query.get("date_to") or ""
    apps = filter_apps(all_apps, q, status, date_from, date_to)
    title = "Мои заявки" if user["portal"] == "customer" else "Заявки"
    right = '<a class="btn btn-primary" href="/apps/new">+ Новая заявка</a>' if user["portal"] == "customer" else ""
    form = f"""
<form class="filter-bar card" method="get" action="/apps">
  <label>Поиск<input type="search" name="q" value="{esc(q)}" placeholder="Номер, название, объект, участник"></label>
  <label>Статус<select name="status">{status_options(status)}</select></label>
  <label>Создана с<input type="date" name="date_from" value="{esc(date_from)}"></label>
  <label>по<input type="date" name="date_to" value="{esc(date_to)}"></label>
  <div class="filter-actions"><button class="btn btn-primary">Найти</button><a class="btn btn-ghost" href="/apps">Сбросить</a></div>
</form>
"""
    count = f'<p class="muted small">Найдено заявок: <b>{len(apps)}</b></p>'
    body = (page_head(title, "Поиск и фильтры по доступным вам заявкам", right) + form + count
            + f'<div class="card flush">{apps_table(apps, show_customer=user["portal"] != "customer", empty_text="Ничего не найдено", empty_hint="Измените фильтры или сбросьте их.")}</div>')
    return layout(user, title, body, active="apps", unread=unread_count(conn, user), msg=msg, err=err)


def new_app_page(conn, user: dict, form: dict | None = None, err: str | None = None) -> str:
    form = form or {}
    tenants = core.rows(conn, "SELECT * FROM tenants WHERE status='active' ORDER BY name")
    tenant_opts = options([(str(t["id"]), f'{t["name"]} · {t["city"]}') for t in tenants],
                          form.get("tenant_id") or (str(tenants[0]["id"]) if tenants else ""))
    exp_opts = options([(e["code"], e["name"]) for e in core.EXPERTISE], form.get("expertise_type") or "construct")
    reg_opts = options([(r["code"], r["name"]) for r in core.REGIONS], form.get("region_code") or "AST")
    body = f"""
{page_head("Новая заявка", "Номер заявки присваивается сразу после сохранения черновика и не меняется")}
<div class="flash flash-info">Демо: заявка создаётся в статусе «Черновик». Затем загрузите обязательные документы и подайте её на проверку комплектности. Перечень документов — базовый набор требований.</div>
<form class="card form-card" method="post" action="/apps/new">
  <h3>1. Общие сведения</h3>
  <div class="form-grid">
    <label class="span2">Название заявки / объекта *<input name="title" required minlength="3" value="{esc(form.get('title', ''))}" placeholder="Например: Жилой комплекс «Нұрлы Тау», блок В"></label>
    <label>Экспертная организация<select name="tenant_id" required>{tenant_opts}</select></label>
    <label>Тип экспертизы<select name="expertise_type">{exp_opts}</select></label>
    <label>Регион<select name="region_code">{reg_opts}</select></label>
    <label>Плановая сумма, ₸<input name="amount" inputmode="decimal" value="{esc(form.get('amount', ''))}" placeholder="4 850 000"></label>
    <label class="span2">Полное наименование объекта<input name="object_name" value="{esc(form.get('object_name', ''))}" placeholder="ЖК «Нұрлы Тау», блок В (9 этажей, 180 квартир)"></label>
    <label class="span2">Адрес объекта<input name="object_address" value="{esc(form.get('object_address', ''))}" placeholder="г. Астана, район Есиль, ул. …"></label>
    <label class="span2">Описание<textarea name="description" rows="3" placeholder="Краткое описание объекта и состава работ">{esc(form.get('description', ''))}</textarea></label>
  </div>
  <div class="btn-row"><button class="btn btn-primary btn-lg">Создать черновик</button><a class="btn btn-ghost" href="/apps">Отмена</a></div>
</form>
"""
    return layout(user, "Новая заявка", body, active="new", unread=unread_count(conn, user), err=err)


def search_page(conn, user: dict, query: dict) -> str:
    q = (query.get("q") or "").strip()
    status = query.get("status") or ""
    all_apps = core.visible_apps(conn, user)
    apps = filter_apps(all_apps, q, status) if (q or status) else []
    results = ""
    if q or status:
        results = (f'<p class="muted small">Результатов: <b>{len(apps)}</b>. Если заявка не найдена или у вас нет доступа — '
                   'проверьте номер или обратитесь к администратору организации.</p>'
                   + f'<div class="card flush">{apps_table(apps, show_customer=user["portal"] != "customer", empty_text="Заявка не найдена или у вас нет доступа")}</div>')
    else:
        results = empty_state("Введите номер заявки", "Например: КВЭ-2026-000003. Поиск работает по номеру, названию, объекту и участникам.")
    body = f"""
{page_head("Поиск", "Быстрый поиск по номеру заявки и фильтрам")}
<form class="filter-bar card" method="get" action="/search">
  <label class="grow">Номер или название<input type="search" name="q" value="{esc(q)}" placeholder="КВЭ-2026-000003" autofocus></label>
  <label>Статус<select name="status">{status_options(status)}</select></label>
  <div class="filter-actions"><button class="btn btn-primary">Найти</button></div>
</form>
{results}
"""
    return layout(user, "Поиск", body, active="", unread=unread_count(conn, user))


def notifications_page(conn, user: dict, msg=None, err=None) -> str:
    items = core.rows(conn, "SELECT * FROM notifications WHERE user_id=? ORDER BY id DESC LIMIT 100", (user["id"],))
    rows = []
    for n in items:
        rows.append(
            f'<li class="notif-item {"unread" if not n["read"] else ""}">'
            f'<span class="notif-ico">{esc((n.get("entity_type") or "n")[0].upper())}</span>'
            f'<div><a href="{notif_link(n)}"><b>{esc(n["title"])}</b></a>'
            f'<div class="muted">{esc(n["body"])}</div>'
            f'<div class="muted small">{fmt_dt(n["created_at"])}</div></div></li>'
        )
    body = page_head("Уведомления", "События по вашим заявкам, тикетам и подписям",
                     '<form method="post" action="/notifications/read"><button class="btn btn-outline">Отметить все прочитанными</button></form>')
    body += ('<div class="card"><ul class="notif-list big">' + "".join(rows) + "</ul></div>"
             if rows else '<div class="card">' + empty_state("Уведомлений пока нет") + "</div>")
    return layout(user, "Уведомления", body, active="", unread=unread_count(conn, user), msg=msg, err=err)


def signing_queue_page(conn, user: dict, msg=None, err=None) -> str:
    queue = flows.signing_queue(conn, user)
    available = [r for r in queue if r["unlocked"]]
    blocked = [r for r in queue if not r["unlocked"]]

    def row(r):
        pkg = PACKAGE_LABELS.get(r["package_type"], r["package_type"])
        exp = fmt_dt(r.get("expires_at"))
        if r["unlocked"]:
            action = f'<a class="btn btn-primary btn-sm" href="/apps/{r["app"]["id"]}/sign/{r["id"]}">Подписать</a>'
            st = chip("Ожидает подписи", "s-rework")
        elif r.get("expired"):
            action = chip("Срок истёк", "s-rejected")
            st = chip("Просрочено", "s-rejected")
        else:
            action = chip("Заблокировано", "s-draft")
            st = chip("Ожидает предыдущий этап", "s-draft")
        return (
            f'<tr><td><a class="num" href="/apps/{r["app"]["id"]}?tab=contract">{esc(r["app"]["public_number"])}</a>'
            f'<div class="muted small">{esc(r["app"]["title"])}</div></td>'
            f'<td>{esc(r.get("document_title") or "—")}<div class="muted small">{esc(pkg)} · этап {r["order_no"]}</div></td>'
            f'<td>v{esc(r.get("version_no"))} · <code>{esc(short_hash(r.get("sha256"), 10))}</code></td>'
            f'<td class="nowrap">{exp}</td><td>{st}</td><td>{action}</td></tr>'
        )

    def table(reqs):
        if not reqs:
            return empty_state("Нет запросов на подпись")
        rows = "".join(row(r) for r in reqs)
        return (
            '<div class="table-wrap"><table class="table"><thead><tr>'
            "<th>Заявка</th><th>Документ</th><th>Версия / SHA-256</th><th>Действует до</th><th>Статус</th><th></th>"
            f"</tr></thead><tbody>{rows}</tbody></table></div>"
        )

    recent = core.rows(
        conn,
        """SELECT s.*, sr.application_id, sr.package_type, d.title document_title, dv.version_no,
                  a.public_number
           FROM signatures s JOIN signature_requests sr ON sr.id=s.request_id
           LEFT JOIN documents d ON d.id=sr.document_id
           LEFT JOIN document_versions dv ON dv.id=s.document_version_id
           LEFT JOIN applications a ON a.id=sr.application_id
           WHERE s.signer_user_id=? ORDER BY s.signed_at DESC LIMIT 10""",
        (user["id"],),
    )
    def recent_verification(s):
        if s.get("method") == "ncanode":
            try:
                det = json.loads(s.get("verification_details") or "{}")
            except Exception:
                det = {}
            extra = []
            if det.get("ades_level"):
                extra.append(f'уровень CAdES {esc(det["ades_level"])}')
            if det.get("cert_serial"):
                extra.append(f'сер. {esc(det["cert_serial"])}')
            return (
                chip("NCANode · CMS валидна", "s-closed")
                + (f'<div class="muted small">{" · ".join(extra)}</div>' if extra else "")
                + f' <a class="btn btn-ghost btn-sm" href="/verify?sig={s["id"]}">Проверить CMS</a>'
            )
        return chip("Имитация ЭЦП", "s-draft") + '<div class="muted small">без CMS-проверки</div>'

    recent_rows = "".join(
        f'<tr><td><a class="num" href="/apps/{s["application_id"]}?tab=contract">{esc(s.get("public_number") or "—")}</a></td>'
        f'<td>{esc(s.get("document_title") or "—")} <span class="muted small">v{s.get("version_no")}</span></td>'
        f'<td>{esc(PACKAGE_LABELS.get(s["package_type"], s["package_type"]))}</td>'
        f'<td>{fmt_dt(s["signed_at"])}</td><td><code>{esc(short_hash(s["signed_hash"], 12))}</code> '
        f'{recent_verification(s)}</td></tr>' for s in recent
    ) or '<tr><td colspan="5" class="muted">Вы ещё не подписывали документы.</td></tr>'
    body = f"""
{page_head("Очередь подписания", "Документы, которые ожидают вашей ЭЦП. Этап 2 открывается после подписания всех документов этапа 1")}
<div class="card"><h3>Доступно для подписания <span class="count-pill">{len(available)}</span></h3>{table(available)}</div>
<div class="card"><h3>Заблокировано предыдущим этапом <span class="count-pill">{len(blocked)}</span></h3>{table(blocked)}</div>
<div class="card"><h3>Мои последние подписи</h3>
<div class="table-wrap"><table class="table"><thead><tr><th>Заявка</th><th>Документ</th><th>Пакет</th><th>Когда</th><th>Проверка</th></tr></thead>
<tbody>{recent_rows}</tbody></table></div></div>
"""
    return layout(user, "Очередь подписания", body, active="signing", unread=unread_count(conn, user), msg=msg, err=err)


def sign_page(conn, user: dict, app: dict, req: dict, doc: dict | None, dv: dict, msg=None, err=None) -> str:
    pkg = PACKAGE_LABELS.get(req["package_type"], req["package_type"])
    expires = fmt_dt(req.get("expires_at"))
    nc = ncanode.health()
    nc_key = ncanode.demo_key_available()
    nc_ok = bool(nc["available"] and nc_key)
    if nc_ok:
        nc_block = (
            '<div class="flash flash-info"><b>NCANode доступен:</b> <code>' + esc(nc["url"]) + '</code>'
            f' · {esc(nc.get("status") or "UP")} · {esc(nc.get("latency_ms"))} мс. '
            'Способ «NCANode» подпишет signing intent тестовым ключом стенда через <code>POST /cms/sign</code> '
            'и проверит CMS через <code>POST /cms/verify</code>: подпись, цепочка до тестового корня, срок '
            'сертификата. Ключ тестовый и хранится только на демо-стенде — в промышленном контуре так нельзя.</div>'
        )
        ncanode_radio = ('<label class="radio"><input type="radio" name="method" value="ncanode"> '
                         'NCANode — CMS-подпись демо-ключом и проверка сервисом</label>')
    elif not nc["available"]:
        nc_block = ('<div class="flash flash-err"><b>NCANode недоступен:</b> ' + esc(nc.get("error") or nc["url"])
                    + '. Запустите <code>./run_ncanode.sh</code> или используйте имитацию подписи.</div>')
        ncanode_radio = ('<label class="radio muted"><input type="radio" name="method" value="ncanode" disabled> '
                         'NCANode — CMS-подпись и проверка (сервис недоступен)</label>')
    else:
        nc_block = ('<div class="flash flash-err"><b>NCANode доступен, но тестовый ключ не найден:</b> '
                    + esc(ncanode.demo_key_display()) + '. Запустите <code>app/demo_keys/gen_demo_key.sh</code>.</div>')
        ncanode_radio = ('<label class="radio muted"><input type="radio" name="method" value="ncanode" disabled> '
                         'NCANode — CMS-подпись и проверка (нет демо-ключа)</label>')
    body = f"""
<div class="crumbs"><a href="/apps/{app['id']}?tab=contract">← К заявке {esc(app['public_number'])}</a></div>
<div class="page-head"><div><h1>Подписание: {esc(doc["title"] if doc else req.get("document_title") or "Документ")}</h1>
<p class="muted">{esc(pkg)} · этап {req["order_no"]} из 2 · действует до {expires}</p></div></div>
<div class="grid2 sign-grid">
  <div class="card preview-card">
    <h3>Предпросмотр документа</h3>
    <iframe class="doc-frame" src="/docs/{dv['id']}?embed=1" title="Предпросмотр документа" sandbox="allow-same-origin"></iframe>
    <p class="muted small">Файл: {esc(dv['file_name'])} · {fmt_size(dv['size_bytes'])} · <a href="/docs/{dv['id']}" target="_blank" rel="noopener">Открыть в новой вкладке</a></p>
  </div>
  <div class="stack">
    <div class="card">
      <h3>Что подписывается</h3>
      <dl class="dl">
        <dt>Заявка</dt><dd><a href="/apps/{app['id']}">{esc(app['public_number'])}</a> · {esc(app['title'])}</dd>
        <dt>Документ</dt><dd>{esc(doc['title'] if doc else '—')}</dd>
        <dt>Версия</dt><dd>v{req['version_no']} · {esc(dv['file_name'])}</dd>
        <dt>SHA-256</dt><dd class="hash">{esc(dv['sha256'])} {copy_btn(dv['sha256'], "Копировать")}</dd>
        <dt>Пакет</dt><dd>{esc(pkg)} · этап {req['order_no']}</dd>
        <dt>Подписант</dt><dd>{esc(user['full_name'])} · {esc(ROLE_LABELS.get(user['role'], user['role']))}</dd>
        <dt>Сертификат</dt><dd>Серийный номер <code>{esc(user.get('cert_serial') or '—')}</code> · {esc(user.get('cert_issuer') or 'НУЦ РК')} · действует до {esc(user.get('cert_valid_to') or '—')}</dd>
      </dl>
      <div class="flash flash-info">Демо-режим: для способов NCALayer / eGov Mobile закрытый ключ не используется, подпись имитируется на сервере (SHA-256 от signing intent). Способ «NCANode» выполняет реальную CMS-подпись тестовым ключом стенда и её проверку сервисом NCANode. В промышленной версии подпись выполняется в NCALayer / eGov Mobile на устройстве пользователя, а сервер проверяет CMS через NCANode: цепочку, срок, OCSP/CRL и TSA.</div>
      <form method="post" action="/apps/{app['id']}/sign/{req['id']}" class="sign-form">
        <fieldset><legend>Способ подписания</legend>
          <label class="radio"><input type="radio" name="method" value="ncalayer" checked> NCALayer (имитация подписи на стенде)</label>
          <label class="radio"><input type="radio" name="method" value="egov_mobile"> eGov Mobile (имитация QR-подписи)</label>
          {ncanode_radio}
        </fieldset>
        {nc_block}
        <button class="btn btn-primary btn-lg btn-block">Подписать документ</button>
      </form>
      <p class="muted small">Есть готовая CMS-подпись (например, из NCALayer)? <a href="/verify">Проверить её через NCANode →</a></p>
      <details class="danger-zone"><summary>Отклонить подписание</summary>
        <form method="post" action="/apps/{app['id']}/decline/{req['id']}" data-confirm="Отклонить подписание? Остальные ожидающие подписи этого пакета будут отменены." data-confirm-danger="1">
          <textarea name="reason" required minlength="5" placeholder="Причина отклонения (не менее 5 символов)"></textarea>
          <button class="btn btn-danger btn-sm">Отклонить</button>
        </form>
      </details>
    </div>
    <div class="card"><h3>Как это работает</h3>
      <ol class="steps-note">
        <li>Сервер проверяет, что ваша очередь подписи подошла, и создаёт одноразовый signing intent (5 минут).</li>
        <li>Подписант подписывает intent ключом: NCALayer / eGov Mobile на устройстве (в демо — имитация) либо тестовым ключом через NCANode (CMS, только демо-стенд).</li>
        <li>Для CMS сервер вызывает NCANode <code>/cms/verify</code>: подпись, цепочка, срок сертификата, при необходимости OCSP/CRL и TSA; сохраняет подпись и открывает следующий этап.</li>
      </ol>
    </div>
  </div>
</div>
"""
    return layout(user, "Подписание документа", body, active="", unread=unread_count(conn, user), msg=msg, err=err)
