"""Staff pages: audit journal, integration queue, tenants."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import json

import ncanode
import core
import views
from pages_common import stat_card, status_options, unread_count
from views import (
    ROLE_LABELS, STATUS_LABELS, badge, chip, copy_btn, esc, fmt_date, fmt_dt, layout, page_head, short_hash,
)

OUTBOX_STATUS = {
    "sent": ("Доставлено", "s-closed"),
    "pending": ("В очереди", "s-rework"),
    "failed": ("Ошибка", "s-rejected"),
    "dead": ("DLQ", "s-rejected"),
}


def _local_day_to_utc(value: str, end: bool = False) -> str | None:
    if not value:
        return None
    try:
        dt = datetime.strptime(value, "%Y-%m-%d").replace(tzinfo=views.TZ)
    except ValueError:
        return None
    if end:
        dt = dt.replace(hour=23, minute=59, second=59)
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


# ---------------------------------------------------------------------------
# Audit
# ---------------------------------------------------------------------------

def _audit_filters(query: dict):
    where, params = [], []
    action = query.get("action") or ""
    outcome = query.get("outcome") or ""
    q = (query.get("q") or "").strip()
    date_from = query.get("date_from") or ""
    date_to = query.get("date_to") or ""
    if action:
        where.append("action_code=?")
        params.append(action)
    if outcome:
        where.append("outcome=?")
        params.append(outcome)
    if q:
        like = f"%{q}%"
        where.append("(actor_name LIKE ? OR action_code LIKE ? OR entity_type LIKE ? OR entity_id LIKE ? OR details LIKE ?)")
        params += [like, like, like, like, like]
    frm = _local_day_to_utc(date_from)
    to = _local_day_to_utc(date_to, end=True)
    if frm:
        where.append("occurred_at >= ?")
        params.append(frm)
    if to:
        where.append("occurred_at <= ?")
        params.append(to)
    return (" WHERE " + " AND ".join(where)) if where else "", params


def audit_events(conn, query: dict, limit: int | None = 300) -> list[dict]:
    where_sql, params = _audit_filters(query)
    sql = "SELECT * FROM audit_log" + where_sql + " ORDER BY id DESC"
    if limit:
        sql += f" LIMIT {int(limit)}"
    return core.rows(conn, sql, params)


def audit_page(conn, user: dict, query: dict, msg=None, err=None) -> str:
    where_sql, params = _audit_filters(query)
    filtered = int(core.scalar(conn, "SELECT COUNT(*) FROM audit_log" + where_sql, params) or 0)
    total = int(core.scalar(conn, "SELECT COUNT(*) FROM audit_log") or 0)
    failures = int(core.scalar(conn, "SELECT COUNT(*) FROM audit_log WHERE outcome<>'success'") or 0)
    events = audit_events(conn, query, limit=300)
    actions = [r["action_code"] for r in core.rows(conn, "SELECT DISTINCT action_code FROM audit_log ORDER BY action_code")]
    action_opts = '<option value="">Все действия</option>' + "".join(
        f'<option value="{esc(a)}"{" selected" if (query.get("action") or "") == a else ""}>{esc(a)}</option>' for a in actions)
    outcome = query.get("outcome") or ""
    outcome_opts = "".join(
        f'<option value="{v}"{" selected" if outcome == v else ""}>{t}</option>'
        for v, t in (("", "Любой исход"), ("success", "Успех"), ("failure", "Отказ / ошибка")))
    export_params = {k: query.get(k) for k in ("action", "outcome", "q", "date_from", "date_to") if query.get(k)}
    export_url = "/audit/export" + (("?" + urlencode(export_params)) if export_params else "")

    verify_html = ""
    if query.get("verify"):
        res = core.verify_audit_chain(conn)
        if res["ok"]:
            verify_html = (
                '<div class="flash flash-ok"><b>Целостность хеш-цепочки подтверждена.</b> '
                f'Проверено записей: {res["checked"]}; последняя запись #{res.get("last_id")}; '
                f'хеш: <code>{esc(res.get("last_hash") or "—")}</code></div>')
        else:
            verify_html = (
                '<div class="flash flash-err"><b>Обнаружено расхождение!</b> '
                f'Первая повреждённая запись: #{res.get("broken_id")}; проверено до неё: {res["checked"]}.</div>')

    cards = "".join([
        stat_card("Всего событий", total, "в журнале аудита", "/audit"),
        stat_card("По фильтру", filtered, "записей найдено", "#journal"),
        stat_card("Отказы и ошибки", failures, "outcome ≠ success", "/audit?outcome=failure",
                  "stat-danger" if failures else ""),
        stat_card("Целостность цепи", "Проверить", "запустить проверку", "/audit?verify=1"),
    ])

    rows = "".join(
        f'<tr><td class="nowrap">{fmt_dt(e["occurred_at"])}</td>'
        f'<td>{esc(e.get("actor_name") or "Система")}<div class="muted small">{esc(ROLE_LABELS.get(e.get("actor_role"), e.get("actor_role") or ""))}</div></td>'
        f'<td><code>{esc(e["action_code"])}</code></td>'
        f'<td>{esc(e.get("entity_type") or "—")} {esc(e.get("entity_id") or "")}'
        + (f'<div class="muted small">заявка #{e["application_id"]}</div>' if e.get("application_id") else "")
        + f'</td><td>{chip(e["outcome"], "s-closed" if e["outcome"] == "success" else "s-rejected")}</td>'
        f'<td><code>{esc(short_hash(e["prev_hash"], 10))}</code> → <code>{esc(short_hash(e["record_hash"], 10))}</code>'
        f'<details class="inline-details"><summary>Детали</summary><pre class="json">{esc(e.get("details") or "{}")}</pre>'
        f'<div class="muted small">request/actor: {esc(e.get("actor_user_id") or "—")} · ip: {esc(e.get("ip") or "—")}</div></details></td></tr>'
        for e in events
    ) or '<tr><td colspan="6" class="muted">Событий по фильтру не найдено.</td></tr>'

    form = f"""
<form class="filter-bar card" method="get" action="/audit">
  <label>Действие<select name="action">{action_opts}</select></label>
  <label>Исход<select name="outcome">{outcome_opts}</select></label>
  <label>Поиск<input type="search" name="q" value="{esc(query.get('q') or '')}" placeholder="Субъект, объект, детали…"></label>
  <label>С даты<input type="date" name="date_from" value="{esc(query.get('date_from') or '')}"></label>
  <label>По дату<input type="date" name="date_to" value="{esc(query.get('date_to') or '')}"></label>
  <div class="filter-actions"><button class="btn btn-primary">Фильтровать</button>
  <a class="btn btn-ghost" href="/audit">Сбросить</a></div>
</form>"""

    body = f"""
{page_head("Журнал аудита", "Append-only журнал действий с хеш-цепочкой. Аудитор не имеет доступа к содержимому заявок.",
           f'<a class="btn btn-outline" href="/audit?verify=1">Проверить целостность</a> '
           f'<a class="btn btn-outline" href="{esc(export_url)}">Экспорт JSON</a>')}
<div class="cards">{cards}</div>
{verify_html}
{form}
<p class="muted small">Показано записей: <b>{len(events)}</b> из {filtered} (лимит вывода — 300; для полной выгрузки используйте экспорт). Время отображается в Asia/Almaty (UTC+5).</p>
<div class="card flush" id="journal"><div class="table-wrap"><table class="table"><thead><tr>
<th>Время</th><th>Субъект</th><th>Действие</th><th>Объект</th><th>Исход</th><th>Цепочка / детали</th></tr></thead>
<tbody>{rows}</tbody></table></div></div>
"""
    return layout(user, "Журнал аудита", body, active="audit", unread=unread_count(conn, user), msg=msg, err=err)


# ---------------------------------------------------------------------------
# Integration
# ---------------------------------------------------------------------------

def _ncanode_card() -> str:
    nc = ncanode.health()
    status = chip("Доступен", "s-closed") if nc["available"] else chip("Недоступен", "s-rejected")
    comps = "".join(
        f'<tr><td>{esc(name)}</td><td>{chip(str(st), "s-closed" if str(st).upper() == "UP" else "s-rejected")}</td></tr>'
        for name, st in (nc.get("components") or {}).items()
    )
    comps_html = (
        '<div class="table-wrap"><table class="table"><thead><tr><th>Компонент NCANode</th><th>Статус</th>'
        f"</tr></thead><tbody>{comps}</tbody></table></div>"
        if comps else '<p class="muted small">Компоненты не сообщены.</p>'
    )
    key_chip = chip("найден", "s-closed") if ncanode.demo_key_available() else chip("не найден", "s-rejected")
    err_html = f'<div class="flash flash-err">{esc(nc["error"])}</div>' if nc.get("error") else ""
    return f'''
<div class="card" id="ncanode">
  <div class="package-head"><div><h3>ЭЦП-сервис NCANode {status}</h3>
    <p class="muted small">Серверная проверка CMS-подписей: подпись, цепочка сертификатов, срок, OCSP/CRL, TSP.
    Источник: <code>github.com/ncanode-kz/NCANode</code>.</p></div>
    <form method="post" action="/integration/ncanode/check" class="inline-form"><button class="btn btn-primary btn-sm">Проверить соединение</button></form>
  </div>
  <dl class="dl dl-inline">
    <dt>Адрес API</dt><dd><code>{esc(nc["url"])}</code></dd>
    <dt>Health</dt><dd>{esc(nc.get("status") or "—")} · {esc(nc.get("latency_ms"))} мс</dd>
    <dt>Демо-ключ стенда</dt><dd>{key_chip} <span class="muted small">{esc(ncanode.demo_key_display())}</span></dd>
    <dt>Вызовы</dt><dd><code>POST /cms/verify</code> — проверка CMS; <code>POST /cms/sign</code> — только демо-режим (тестовый ключ); <code>GET /actuator/health</code> — мониторинг</dd>
  </dl>
  {err_html}
  {comps_html}
  <p class="muted small">Проверка CMS вручную: <a href="/verify">страница «Проверка ЭЦП»</a>. В промышленном контуре
  NCANode используется только для проверки CMS, закрытые ключи на сервере не хранятся. Журнал проверок — в аудите
  (<code>signature.verify</code>, <code>integration.ncanode.check</code>).</p>
</div>'''


def integration_page(conn, user: dict, msg=None, err=None) -> str:
    events = core.rows(
        conn,
        """SELECT o.*, a.public_number app_number FROM outbox_events o
           LEFT JOIN applications a ON a.id=o.application_id ORDER BY o.id DESC LIMIT 100""",
    )
    errors = core.rows(
        conn,
        """SELECT ie.*, a.public_number app_number, u.full_name resolved_name
           FROM integration_errors ie LEFT JOIN applications a ON a.id=ie.application_id
           LEFT JOIN users u ON u.id=ie.resolved_by ORDER BY ie.id DESC LIMIT 100""",
    )
    sent = sum(1 for e in events if e["status"] == "sent")
    pending = sum(1 for e in events if e["status"] == "pending")
    bad = sum(1 for e in events if e["status"] in {"failed", "dead"})
    open_err = sum(1 for e in errors if not e["resolved_at"])
    cards = "".join([
        stat_card("Событий в outbox", len(events), "последние 100", "#outbox"),
        stat_card("Доставлено", sent, "есть квитанция шлюза", "#outbox"),
        stat_card("В очереди / ошибки", f"{pending} / {bad}", "pending / failed+dead", "#outbox",
                  "stat-danger" if bad else ""),
        stat_card("Ошибки интеграции", open_err, "не урегулированы", "#errors",
                  "stat-danger" if open_err else ""),
    ])

    outbox_rows = "".join(
        f'<tr><td>{e["id"]}</td><td><code>{esc(e["event_type"])}</code>'
        f'<details class="inline-details"><summary>payload</summary><pre class="json">{esc(e.get("payload") or "")}</pre></details></td>'
        f'<td><a href="/apps/{e["application_id"]}">{esc(e.get("public_number") or e.get("app_number") or "—")}</a></td>'
        f'<td>{chip(*OUTBOX_STATUS.get(e["status"], (e["status"], "s-draft")))}</td><td>{e["attempts"]}</td>'
        f'<td class="nowrap">{fmt_dt(e["created_at"])}</td><td class="nowrap">{fmt_dt(e.get("sent_at"))}</td>'
        f'<td class="small">{esc(e.get("last_error") or "—")}</td>'
        f'<td>{("<form method=\'post\' action=\'/integration/" + str(e["id"]) + "/retry\' class=\'inline-form\'><button class=\'btn btn-outline btn-sm\'>Повторить</button></form>") if e["status"] != "sent" else "—"}</td></tr>'
        for e in events
    ) or '<tr><td colspan="8" class="muted">Событий нет.</td></tr>'

    error_rows = "".join(
        f'<tr><td>{"<span class=\'badge s-closed\'>урегулирована</span>" if e["resolved_at"] else "<span class=\'badge s-rejected\'>открыта</span>"}</td>'
        f'<td><code>{esc(e["error_code"])}</code></td>'
        f'<td><a href="/apps/{e["application_id"]}">{esc(e.get("app_number") or "—")}</a></td>'
        f'<td class="small">{esc(e["error_text"])}</td><td>{e["attempt_no"]}</td>'
        f'<td class="nowrap">{fmt_dt(e["created_at"])}</td>'
        f'<td class="small">{esc(e.get("resolved_name") or "")} {esc(e.get("resolution_note") or "")}'
        + (f'<div class="muted small">{fmt_dt(e["resolved_at"])}</div>' if e.get("resolved_at") else "")
        + '</td><td>'
        + (("—") if e["resolved_at"] else (
            f'<div class="btn-wrap">'
            + (f'<form method="post" action="/integration/{e["outbox_event_id"]}/retry" class="inline-form"><button class="btn btn-primary btn-sm">Повторить</button></form>'
               if e.get("outbox_event_id") else "")
            + f'<form method="post" action="/integration/errors/{e["id"]}/resolve" class="inline-form"><button class="btn btn-outline btn-sm">Урегулировать</button></form>'
            + "</div>"))
        + "</td></tr>"
        for e in errors
    ) or '<tr><td colspan="8" class="muted">Ошибок интеграции нет.</td></tr>'

    body = f"""
{page_head("Интеграция с государственным шлюзом", "Очередь исходящих событий (outbox), квитанции, ошибки и повторные отправки")}
{_ncanode_card()}
<div class="cards">{cards}</div>
<div class="card" id="outbox"><h3>Очередь исходящих событий</h3>
<div class="table-wrap"><table class="table"><thead><tr><th>ID</th><th>Событие / payload</th><th>Заявка</th><th>Статус</th><th>Попыток</th><th>Создано</th><th>Отправлено</th><th>Ошибка</th><th></th></tr></thead>
<tbody>{outbox_rows}</tbody></table></div>
<p class="muted small">Повторная отправка идемпотентна по event_id; при успехе связанные ошибки закрываются. Реальные форматы обмена определяются на этапе интеграционного проектирования.</p></div>
<div class="card" id="errors"><h3>Журнал ошибок интеграции</h3>
<div class="table-wrap"><table class="table"><thead><tr><th>Статус</th><th>Код</th><th>Заявка</th><th>Текст</th><th>Попытка</th><th>Когда</th><th>Решение</th><th></th></tr></thead>
<tbody>{error_rows}</tbody></table></div></div>
"""
    return layout(user, "Интеграция", body, active="integration", unread=unread_count(conn, user), msg=msg, err=err)


# ---------------------------------------------------------------------------
# Tenants
# ---------------------------------------------------------------------------

def tenants_page(conn, user: dict, msg=None, err=None) -> str:
    tenants = core.rows(conn, "SELECT * FROM tenants ORDER BY id")
    rows = []
    for t in tenants:
        experts = int(core.scalar(conn, "SELECT COUNT(*) FROM users WHERE tenant_id=? AND role IN ('expert','team_lead','signer','tenant_admin')", (t["id"],)) or 0)
        total = int(core.scalar(conn, "SELECT COUNT(*) FROM applications WHERE tenant_id=?", (t["id"],)) or 0)
        active = int(core.scalar(conn, "SELECT COUNT(*) FROM applications WHERE tenant_id=? AND status NOT IN ('CLOSED','CANCELLED','COMPLETENESS_REJECTED')", (t["id"],)) or 0)
        closed = int(core.scalar(conn, "SELECT COUNT(*) FROM applications WHERE tenant_id=? AND status='CLOSED'", (t["id"],)) or 0)
        sig = core.row(conn, "SELECT full_name, cert_serial, cert_valid_to FROM users WHERE tenant_id=? AND role='signer' ORDER BY id LIMIT 1", (t["id"],))
        rows.append(
            f'<tr><td><b>{esc(t["name"])}</b><div class="muted small">{esc(t["specialization"] or "")}</div></td>'
            f'<td><code>{esc(t["bin"] or "—")}</code></td><td>{esc(t["city"] or "—")}</td>'
            f'<td>{chip("Активен" if t["status"] == "active" else t["status"], "s-closed" if t["status"] == "active" else "s-draft")}</td>'
            f'<td>{experts}</td><td>{total} <span class="muted small">(в работе {active}, закрыто {closed})</span></td>'
            f'<td>{esc(sig["full_name"]) if sig else "—"}<div class="muted small">{esc(sig["cert_serial"]) if sig else ""} · до {esc(sig["cert_valid_to"]) if sig else ""}</div></td></tr>'
        )
    users_by_role = core.rows(conn, "SELECT role, COUNT(*) c FROM users GROUP BY role ORDER BY c DESC")
    role_chips = "".join(chip(f"{ROLE_LABELS.get(r['role'], r['role'])}: {r['c']}", "s-draft") + " " for r in users_by_role)
    body = f"""
{page_head("Тенанты", "Экспертные организации платформы: изоляция данных, специализации, подписанты")}
<div class="card"><h3>Организации</h3>
<div class="table-wrap"><table class="table"><thead><tr><th>Организация</th><th>БИН</th><th>Город</th><th>Статус</th><th>Сотрудники</th><th>Заявки</th><th>Подписант</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table></div></div>
<div class="card"><h3>Пользователи платформы по ролям</h3><p>{role_chips}</p>
<p class="muted small">В промышленной версии каждый тенант размещается в отдельной БД с ролью без BYPASSRLS; доступ оператора к данным — только через break-glass с аудитом.</p></div>
"""
    return layout(user, "Тенанты", body, active="tenants", unread=unread_count(conn, user), msg=msg, err=err)
