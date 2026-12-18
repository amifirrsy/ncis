"""Support tickets: list, creation form, ticket card with grants and context."""
from __future__ import annotations

import core
import views
from pages_common import (
    CATEGORY_LABELS, GRANT_STATUS_CLASS, GRANT_STATUS_LABELS, fmt_size, nl2br, options, tickets_table,
    unread_count,
)
from views import (
    PRIORITY_CLASS, PRIORITY_LABELS, ROLE_LABELS, TICKET_STATUS_CLASS, TICKET_STATUS_LABELS, chip, esc,
    fmt_dt, layout, page_head, qs,
)

TICKETS_SQL = """
    SELECT t.*, u.full_name author_name, a.full_name assignee_name, app.public_number, app.tenant_id
    FROM tickets t LEFT JOIN users u ON u.id=t.created_by_user_id
    LEFT JOIN users a ON a.id=t.assignee_user_id
    LEFT JOIN applications app ON app.id=t.application_id
"""


def _is_staff(user: dict) -> bool:
    return user["role"] in {"support", "operator_admin"}


def _match_filter(t: dict, f: str, now: str) -> bool:
    if not f:
        return True
    if f == "new":
        return t["status"] in {"new", "reopened"}
    if f == "resolved":
        return t["status"] in {"resolved", "closed"}
    if f == "overdue":
        return (t["status"] not in {"resolved", "closed"} and t.get("sla_resolve_at")
                and t["sla_resolve_at"] < now)
    return t["status"] == f


def support_list(conn, user: dict, query: dict, msg=None, err=None) -> str:
    staff = _is_staff(user)
    all_tickets = core.rows(conn, TICKETS_SQL + " ORDER BY t.updated_at DESC, t.id DESC")
    if not staff:
        all_tickets = [t for t in all_tickets if t["created_by_user_id"] == user["id"]]
    now = core.now_utc()
    f = query.get("status") or ""
    tickets = [t for t in all_tickets if _match_filter(t, f, now)]
    chips_def = [("", "Все"), ("new", "Новые"), ("in_progress", "В работе"), ("waiting_user", "Ждут ответа"),
                 ("resolved", "Решённые"), ("overdue", "Просрочены")]
    chips = ""
    for key, label in chips_def:
        cnt = sum(1 for t in all_tickets if _match_filter(t, key, now))
        chips += (f'<a class="qtab {"active" if f == key else ""}" href="/support{qs({"status": key})}">'
                  f'{esc(label)} <b>{cnt}</b></a>')
    title = "Техподдержка" if staff else "Мои обращения"
    sub = ("Очередь тикетов, SLA, гранты доступа" if staff
           else "Обращения в техподдержку и запросы доступа к вашим данным")
    body = f"""
{page_head(title, sub, '<a class="btn btn-primary" href="/support/new">+ Новое обращение</a>')}
<div class="queue-tabs">{chips}</div>
<div class="card flush">{tickets_table(tickets, "Обращений пока нет" if not staff else "Тикетов нет")}</div>
<div class="card note-card"><b>Как работает доступ техподдержки:</b>
  <ul class="ticks">
    <li>Поддержка не видит ваши заявки и документы, пока вы не подтвердите запрос доступа (грант) в тикете.</li>
    <li>Грант выдаётся на срок 24–168 часов, отображается в интерфейсе и может быть отозван вами в любой момент.</li>
    <li>Все просмотры и действия поддержки фиксируются в журнале аудита.</li>
  </ul>
</div>
"""
    return layout(user, title, body, active="support", unread=unread_count(conn, user), msg=msg, err=err)


def support_new(conn, user: dict, form: dict | None = None, err=None) -> str:
    form = form or {}
    apps = core.visible_apps(conn, user)
    app_opts = '<option value="">Не привязывать к заявке</option>' + "".join(
        f'<option value="{a["id"]}"{" selected" if str(form.get("application_id") or "") == str(a["id"]) else ""}>'
        f'{esc(a["public_number"])} · {esc(a["title"])}</option>' for a in apps)
    cat_opts = "".join(f'<option value="{k}"{" selected" if (form.get("category") or "other") == k else ""}>{esc(v)}</option>'
                       for k, v in CATEGORY_LABELS.items())
    prio_opts = "".join(
        f'<option value="{k}"{" selected" if (form.get("priority") or "normal") == k else ""}>{esc(PRIORITY_LABELS[k])}</option>'
        for k in ("low", "normal", "high", "critical"))
    body = f"""
{page_head("Новое обращение в поддержку", "Опишите проблему и при необходимости привяжите её к заявке")}
<form class="card form-card" method="post" action="/support/new">
  <div class="form-grid">
    <label class="span2">Тема *<input name="subject" required minlength="3" value="{esc(form.get('subject', ''))}" placeholder="Кратко о проблеме"></label>
    <label>Категория<select name="category">{cat_opts}</select></label>
    <label>Приоритет<select name="priority">{prio_opts}</select></label>
    <label class="span2">Связанная заявка<select name="application_id">{app_opts}</select></label>
    <label class="span2">Описание *<textarea name="description" rows="5" required minlength="5" placeholder="Что произошло, что ожидали, какие шаги уже предприняли">{esc(form.get('description', ''))}</textarea></label>
  </div>
  <p class="muted small">Не указывайте пароли, коды из SMS и закрытые ключи ЭЦП — поддержка никогда их не запрашивает.</p>
  <div class="btn-row"><button class="btn btn-primary btn-lg">Создать обращение</button><a class="btn btn-ghost" href="/support">Отмена</a></div>
</form>
"""
    return layout(user, "Новое обращение", body, active="support", unread=unread_count(conn, user), err=err)


def ticket_page(conn, user: dict, ticket: dict, msg=None, err=None) -> str:
    staff = _is_staff(user)
    is_creator = ticket["created_by_user_id"] == user["id"]
    is_operator = user["role"] == "operator_admin"
    now = core.now_utc()
    msgs = [m for m in ticket["messages"] if m["visibility"] == "participants" or staff]
    grants = ticket["grants"]

    def effective(g: dict) -> str:
        if g["status"] == "active" and (not g.get("valid_until") or g["valid_until"] <= now):
            return "expired"
        return g["status"]

    my_grants = [g for g in grants if g["support_user_id"] == user["id"]]
    my_active = next((g for g in my_grants if effective(g) == "active"), None)
    my_pending = next((g for g in my_grants if effective(g) == "pending"), None)

    # --- messages ---
    items = []
    for m in msgs:
        internal = m["visibility"] == "internal_support"
        att = ""
        if m.get("file_name"):
            url = f'/files/ticket-message/{m["id"]}'
            if (m.get("file_mime") or "").startswith("image/"):
                att = (f'<a href="{url}" target="_blank" rel="noopener"><img class="chat-img" src="{url}" '
                       f'alt="{esc(m["file_name"])}"></a>')
            else:
                att = (f'<a class="file-link" href="{url}" target="_blank" rel="noopener">📎 {esc(m["file_name"])} '
                       f'<span class="muted small">{fmt_size(m.get("file_size"))}</span></a>')
        items.append(
            f'<div class="msg {"mine" if m["author_user_id"] == user["id"] else ""} {"internal" if internal else ""}">'
            f'<div class="msg-head"><b>{esc(m.get("author_name") or "—")}</b>'
            f'<span>{esc(ROLE_LABELS.get(m.get("author_role"), ""))}</span>'
            f'<time>{fmt_dt(m["created_at"])}</time></div>'
            + ('<div class="internal-label">Внутренняя заметка · видно только поддержке</div>' if internal else "")
            + att + (f'<div class="msg-text">{nl2br(m.get("body"))}</div>' if m.get("body") else "") + "</div>"
        )
    feed_html = "".join(items) if items else views.empty_state("Сообщений пока нет")

    if ticket["status"] != "closed":
        staff_btn = ('<button class="btn btn-outline" name="internal" value="1">Внутренняя заметка</button>'
                     if staff else "")
        composer = f'''
<form class="chat-form" method="post" action="/support/{ticket["id"]}/message" enctype="multipart/form-data">
  <textarea name="body" rows="2" placeholder="Сообщение по обращению…"></textarea>
  <div class="chat-form-row">
    <input type="file" name="file" accept="image/*,video/*,application/pdf,.doc,.docx,.xls,.xlsx,.txt">
    <button class="btn btn-primary">Отправить</button>{staff_btn}
  </div>
</form>'''
    else:
        composer = '<div class="chat-readonly">Тикет закрыт. Для продолжения общения откройте его повторно или создайте новый.</div>'

    # --- status meta ---
    overdue_sla = (ticket["status"] not in {"resolved", "closed"} and ticket.get("sla_resolve_at")
                   and ticket["sla_resolve_at"] < now)
    linked_html = "—"
    if ticket.get("public_number"):
        if is_creator or staff and (my_active or is_operator):
            link = (f'/apps/{ticket["application_id"]}' if (is_creator or my_active or is_operator) else None)
            linked_html = (f'<a href="{link}">{esc(ticket["public_number"])}</a>' if link
                           else esc(ticket["public_number"]))
    status_buttons = ""
    if staff:
        btns = []
        cur = ticket["status"]
        if cur in {"new", "reopened"}:
            btns.append(("in_progress", "Взять в работу"))
        if cur == "in_progress":
            btns.append(("waiting_user", "Ждём ответа пользователя"))
            btns.append(("resolved", "Решён"))
        if cur == "waiting_user":
            btns.append(("resolved", "Решён"))
        if cur == "resolved":
            btns.append(("closed", "Закрыть"))
        if cur in {"closed"}:
            btns.append(("reopened", "Открыть снова"))
        if cur in {"resolved", "closed"}:
            btns.append(("in_progress", "Вернуть в работу"))
        if btns:
            status_buttons = (
                f'<div class="card"><h3>Действия поддержки</h3><form method="post" action="/support/{ticket["id"]}/status" class="btn-wrap">'
                + "".join(f'<button class="btn btn-outline btn-sm" name="status" value="{v}">{esc(t)}</button>'
                          for v, t in btns) + "</form></div>"
            )

    # --- grants ---
    grant_rows = []
    for g in grants:
        eff = effective(g)
        st = chip(GRANT_STATUS_LABELS.get(eff, eff) + (f" до {fmt_dt(g['valid_until'])}" if eff == "active" else ""),
                  GRANT_STATUS_CLASS.get(eff, "s-draft"))
        actions = []
        if (is_creator or is_operator) and eff == "pending":
            actions.append(
                f'<form method="post" action="/support/grant/{g["id"]}/decide" class="inline-form">'
                f'<button class="btn btn-primary btn-sm" name="decision" value="approve">Разрешить</button>'
                f'<button class="btn btn-outline btn-sm" name="decision" value="decline">Отклонить</button></form>')
        if eff in {"pending", "active"}:
            can_revoke = is_creator or is_operator or (staff and g["support_user_id"] == user["id"])
            if can_revoke:
                actions.append(
                    f'<form method="post" action="/support/grant/{g["id"]}/revoke" class="inline-form">'
                    f'<button class="btn btn-ghost btn-sm">{"Отозвать" if eff == "active" else "Отменить запрос"}</button></form>')
        grant_rows.append(
            f'<div class="grant-row"><div><b>{esc(g.get("support_name") or "—")}</b> {st}'
            f'<div class="muted small">Запрошено: {fmt_dt(g.get("created_at"))} · на {g.get("requested_hours") or 72} ч</div>'
            f'<div class="small">Причина: {esc(g.get("reason") or "—")}</div>'
            + (f'<div class="muted small">Подтвердил: {esc(g.get("granted_by_name") or "—")} · {fmt_dt(g.get("decided_at"))}</div>'
               if g.get("granted_by_user_id") else "")
            + f'</div><div class="grant-actions">{"".join(actions)}</div></div>'
        )
    grants_html = "".join(grant_rows) if grant_rows else '<p class="muted small">Запросов доступа по тикету нет.</p>'

    request_form = ""
    if staff and user["role"] == "support" and ticket.get("application_id") and not my_pending and not my_active:
        request_form = f'''
<details class="grant-form" {"open" if not grants else ""}><summary>Запросить доступ к заявке</summary>
<form method="post" action="/support/{ticket["id"]}/grant">
  <label>Причина запроса<textarea name="reason" rows="2" required minlength="5" placeholder="Зачем нужен доступ к данным заявки"></textarea></label>
  <label>Срок<select name="hours"><option value="24">24 часа</option><option value="72" selected>72 часа</option><option value="168">7 суток</option></select></label>
  <button class="btn btn-primary btn-sm">Отправить запрос пользователю</button>
</form></details>'''
    if staff and ticket.get("application_id") and (my_pending or my_active):
        request_form = ('<div class="note-row">' + ("Запрос доступа ожидает подтверждения пользователя." if my_pending
                                                    else "Доступ активен — контекст заявки открыт ниже.") + "</div>")

    # --- context ---
    context_card = ""
    if my_active and ticket.get("application_id"):
        app = core.get_app(conn, ticket["application_id"])
        if app:
            docs = core.get_documents(conn, app["id"])
            doc_rows = "".join(
                f'<li><a href="/docs/{d["current_version_id"]}" target="_blank" rel="noopener">{esc(d["title"])}</a> '
                f'<span class="muted small">v{d.get("version_no") or 1}</span></li>' for d in docs
            ) or "<li class='muted'>Документов нет</li>"
            context_card = f'''
<div class="card context-card">
  <h3>Контекст заявки <span class="badge s-rework">грант доступа</span></h3>
  <dl class="dl">
    <dt>Заявка</dt><dd><a href="/apps/{app["id"]}">{esc(app["public_number"])}</a> · {esc(app["title"])}</dd>
    <dt>Статус</dt><dd>{views.badge(app["status"])}</dd>
    <dt>Заказчик</dt><dd>{esc(app.get("customer_org_name") or app.get("customer_name") or "—")}</dd>
    <dt>Исполнитель</dt><dd>{esc(app.get("tenant_name") or "—")}</dd>
    <dt>Доступ до</dt><dd>{fmt_dt(my_active["valid_until"])}</dd>
  </dl>
  <h4>Документы заявки</h4><ul class="doc-list">{doc_rows}</ul>
  <p class="muted small">Просмотр в рамках гранта фиксируется в журнале аудита. Скачивание документов поддержке недоступно.</p>
  <form method="post" action="/support/grant/{my_active["id"]}/revoke" class="inline-form">
    <button class="btn btn-outline btn-sm">Завершить доступ досрочно</button>
  </form>
</div>'''
    elif staff and ticket.get("application_id"):
        context_card = ('<div class="card"><h3>Контекст заявки</h3><p class="muted small">Скрыт до подтверждения '
                        'гранта доступа владельцем данных. Запросите доступ в блоке «Доступы».</p></div>')

    # --- events ---
    event_rows = "".join(
        f'<tr><td class="nowrap">{fmt_dt(e["created_at"])}</td><td>{esc(e.get("actor_name") or "—")}</td>'
        f'<td><code>{esc(e["event_type"])}</code></td><td>{esc((e.get("from_val") or "—") + " → " + (e.get("to_val") or "—"))}</td>'
        f'<td>{esc(e.get("comment") or "")}</td></tr>' for e in ticket["events"]
    ) or '<tr><td colspan="5" class="muted">Событий нет.</td></tr>'

    body = f"""
<div class="crumbs"><a href="/support">← Все обращения</a></div>
<div class="page-head"><div>
  <h1>{esc(ticket["subject"])}</h1>
  <div class="head-badges">{views.badge(ticket["status"], TICKET_STATUS_LABELS, TICKET_STATUS_CLASS)}
  {chip(PRIORITY_LABELS.get(ticket["priority"], ticket["priority"]), PRIORITY_CLASS.get(ticket["priority"], "s-draft"))}</div>
  <p class="muted">{esc(ticket["public_number"])} · создан {fmt_dt(ticket["created_at"])} · автор {esc(ticket.get("author_name") or "—")}</p>
</div></div>
<div class="grid2">
  <div class="stack">
    <div class="card chat-card"><h3>Переписка</h3><div class="chat-feed">{feed_html}</div>{composer}</div>
    <div class="card"><h3>История тикета</h3><div class="table-wrap"><table class="table"><thead>
      <tr><th>Время</th><th>Кто</th><th>Событие</th><th>Переход</th><th>Комментарий</th></tr></thead>
      <tbody>{event_rows}</tbody></table></div></div>
  </div>
  <aside class="stack">
    <div class="card"><h3>Сведения о тикете</h3><dl class="dl">
      <dt>Статус</dt><dd>{views.badge(ticket["status"], TICKET_STATUS_LABELS, TICKET_STATUS_CLASS)}</dd>
      <dt>Категория</dt><dd>{esc(CATEGORY_LABELS.get(ticket["category"], ticket["category"] or "—"))}</dd>
      <dt>Приоритет</dt><dd>{esc(PRIORITY_LABELS.get(ticket["priority"], ticket["priority"] or "—"))}</dd>
      <dt>Исполнитель</dt><dd>{esc(ticket.get("assignee_name") or "не назначен")}</dd>
      <dt>Заявка</dt><dd>{linked_html}</dd>
      <dt>Первый ответ</dt><dd>{fmt_dt(ticket.get("sla_first_response_at"))}</dd>
      <dt>Решить до</dt><dd class="{'sla-over' if overdue_sla else ''}">{fmt_dt(ticket.get("sla_resolve_at"))}{' · просрочено' if overdue_sla else ''}</dd>
    </dl></div>
    {status_buttons}
    <div class="card"><h3>Доступы к данным</h3>{grants_html}{request_form}</div>
    {context_card}
  </aside>
</div>
"""
    return layout(user, f'Тикет {ticket["public_number"]}', body, active="support", unread=unread_count(conn, user),
                  msg=msg, err=err)
