"""Application card: overview, documents, remarks, contract/act, chat, history."""
from __future__ import annotations

import core
import views
from pages_common import (
    DOC_TYPE_LABELS, apps_table, expertise_name, fmt_size, nl2br, region_name, req_action, timeline,
    unread_count,
)
from views import (
    PACKAGE_LABELS, PACKAGE_STATUS_CLASS, PACKAGE_STATUS_LABELS, PRIORITY_CLASS, PRIORITY_LABELS,
    ROLE_LABELS, SEVERITY_CLASS, SEVERITY_LABELS, avatar, badge, chip, copy_btn, empty_state, esc,
    fmt_date, fmt_dt, money, short_hash, stepper,
)

REMARK_STATUS = {
    "open": ("Открыто", "s-rework"),
    "answered": ("На рассмотрении", "s-submitted"),
    "closed": ("Закрыто", "s-closed"),
}


def app_detail(conn, user: dict, app: dict, tab: str, msg=None, err=None) -> str:
    eid = app["id"]
    perms = core.permissions_for(conn, user, app)
    reqs = core.signature_summary(conn, eid, user)
    docs_all = core.get_documents(conn, eid)
    remarks = core.get_remarks(conn, eid)
    messages = core.get_messages(conn, eid, user)
    contracts = core.rows(conn, "SELECT * FROM contracts WHERE application_id=? ORDER BY id DESC", (eid,))
    acts = core.rows(conn, "SELECT * FROM acts WHERE application_id=? ORDER BY id DESC", (eid,))
    reviews = core.rows(conn, "SELECT * FROM expert_reviews WHERE application_id=? ORDER BY id DESC", (eid,))
    team = core.get_team(conn, eid)
    history = core.rows(conn, "SELECT * FROM status_history WHERE application_id=? ORDER BY id DESC", (eid,))
    chk = core.checklist(conn, app)
    open_cnt = sum(1 for r in remarks if r["status"] != "closed")

    is_support = user["role"] == "support"
    tabs = [
        ("overview", "Обзор"),
        ("documents", f"Документы · {len(docs_all)}"),
        ("remarks", f"Замечания · {open_cnt}" if open_cnt else "Замечания"),
        ("contract", "Договор / АВР"),
        ("chat", "Чат"),
        ("history", "История"),
    ]
    allowed = {"overview", "documents", "contract", "history"} if is_support else {t[0] for t in tabs}
    if tab not in allowed:
        tab = "overview"
    tabs_html = "".join(
        f'<a class="tab {"active" if key == tab else ""}" href="/apps/{eid}?tab={key}">{esc(label)}</a>'
        for key, label in tabs if key in allowed
    )

    if tab == "overview":
        content = _tab_overview(conn, user, app, perms, reqs, team, history, chk)
    elif tab == "documents":
        content = _tab_documents(conn, user, app, perms, docs_all, chk)
    elif tab == "remarks":
        content = _tab_remarks(conn, user, app, perms, remarks, docs_all)
    elif tab == "contract":
        content = _tab_contract(conn, user, app, reqs, contracts, acts, reviews, docs_all)
    elif tab == "chat":
        content = _tab_chat(conn, user, app, perms, messages)
    else:
        content = _tab_history(conn, app, history)

    head = f"""
<div class="crumbs"><a href="/apps">Заявки</a> / {esc(app["public_number"])}</div>
<div class="page-head"><div>
  <h1>{esc(app["title"])}</h1>
  <div class="head-badges">{badge(app["status"])} {chip(PRIORITY_LABELS.get(app["priority"], app["priority"]), PRIORITY_CLASS.get(app["priority"], "s-draft"))} {chip(expertise_name(app.get("expertise_type")), "s-draft")}</div>
  <p class="muted">Заказчик: {esc(app.get("customer_org_name") or app.get("customer_name") or "—")} · Исполнитель: {esc(app.get("tenant_name") or "—")} · Срок: {fmt_date(app.get("deadline_at"))}</p>
</div><div class="head-actions"><span class="num-big">{esc(app["public_number"])}</span>{copy_btn(app["public_number"], "Копировать номер")}</div></div>
{stepper(app)}
<div class="card flush tabbar"><nav class="tabs">{tabs_html}</nav></div>
"""
    return views.layout(user, f'{app["public_number"]} · {app["title"]}', head + content, active="apps",
                        unread=unread_count(conn, user), msg=msg, err=err)


# ---------------------------------------------------------------------------
# Overview
# ---------------------------------------------------------------------------

def _tab_overview(conn, user, app, perms, reqs, team, history, chk) -> str:
    eid = app["id"]
    missing = [c["title"] for c in chk if c["required"] and c["status"] == "missing"]
    uploaded_req = sum(1 for c in chk if c["required"] and c["status"] == "uploaded")
    total_req = sum(1 for c in chk if c["required"])
    blocks = []

    # customer: submit
    if perms["can_submit"]:
        if app["status"] == "COMPLETENESS_REWORK":
            last = next((h for h in history if h["to_status"] == "COMPLETENESS_REWORK"), None)
            reason = last["comment"] if last and last.get("comment") else ""
            blocks.append(f'<div class="banner banner-warn"><b>Заявка возвращена на доработку.</b> {esc(reason)}</div>')
        hint = ("Все обязательные документы приложены." if not missing
                else "Не приложены обязательные документы: " + "; ".join(missing))
        disabled = " disabled" if missing else ""
        label = "Подать заявку" if app["status"] == "DRAFT" else "Подать повторно"
        blocks.append(f'''<div class="action-card">
          <div><h3>Заявка не подана</h3><p class="muted">{esc(hint)}</p></div>
          <form method="post" action="/apps/{eid}/submit"><button class="btn btn-primary btn-lg"{disabled}>{label}</button></form>
        </div>''')

    # tenant: completeness decision
    if perms["can_check_completeness"]:
        rows = "".join(
            f'<li class="{"ok" if c["status"] == "uploaded" else "miss"}">{esc(c["title"])}'
            f'{" · обязательно" if c["required"] else " · дополнительно"}</li>' for c in chk
        )
        blocks.append(f'''<form class="action-card action-col" method="post" action="/apps/{eid}/completeness">
          <div><h3>Проверка комплектности</h3>
          <p class="muted">Обязательные документы: {uploaded_req} из {total_req}. Проверьте состав и содержимое во вкладке «Документы».</p>
          <ul class="mini-checklist">{rows}</ul></div>
          <div class="decision-fields">
            <label>Решение<select name="decision">
              <option value="accept">Принять комплектность и сформировать договор</option>
              <option value="rework">Вернуть на доработку</option>
              <option value="reject">Отклонить заявку</option></select></label>
            <label>Комментарий<textarea name="comment" rows="2" placeholder="Обязателен для возврата и отклонения"></textarea></label>
            <button class="btn btn-primary">Применить решение</button>
          </div></form>''')

    # tenant: work completion
    if app["status"] == "IN_PROGRESS" and (perms["can_generate_conclusion"] or perms["can_complete"]):
        open_rem = int(core.scalar(
            conn, "SELECT COUNT(*) FROM remarks WHERE application_id=? AND status<>'closed'", (eid,)) or 0)
        rev = core.row(conn, "SELECT * FROM expert_reviews WHERE application_id=? ORDER BY id DESC LIMIT 1", (eid,))
        parts = []
        if not rev or rev["status"] == "declined":
            disabled = " disabled" if open_rem else ""
            hint = (f"Сначала закройте замечания (осталось {open_rem})." if open_rem
                    else "Все замечания закрыты — можно сформировать заключение.")
            parts.append(f'<form method="post" action="/apps/{eid}/conclusion" class="inline-form">'
                         f'<button class="btn btn-primary"{disabled}>Сгенерировать заключение</button>'
                         f'<span class="muted small">{esc(hint)}</span></form>')
        elif rev["status"] == "on_signing":
            parts.append('<div class="note-row">Заключение сформировано и ожидает подписания руководителем группы. '
                         '<a href="/signing">Очередь подписания →</a></div>')
        else:
            parts.append('<div class="note-row ok">Заключение подписано.</div>')
        can_complete = bool(rev and rev["status"] == "signed" and not open_rem)
        reasons = []
        if open_rem:
            reasons.append(f"незакрытых замечаний: {open_rem}")
        if not rev or rev["status"] != "signed":
            reasons.append("нет подписанного заключения")
        hint = ("Все условия выполнены — сформируйте АВР." if can_complete
                else "Завершение недоступно: " + "; ".join(reasons))
        disabled = "" if can_complete else " disabled"
        parts.append(f'<form method="post" action="/apps/{eid}/complete" class="inline-form" '
                     f'data-confirm="Завершить работы и сформировать АВР?">'
                     f'<button class="btn btn-primary"{disabled}>Завершить работы и сформировать АВР</button>'
                     f'<span class="muted small">{esc(hint)}</span></form>')
        blocks.append('<div class="action-card action-col"><div><h3>Завершение работ</h3></div>'
                      '<div class="stack-sm">' + "".join(parts) + "</div></div>")

    # signing banners
    if app["status"] in {"CONTRACT_SIGNING", "ACT_SIGNING"}:
        mine = [r for r in reqs if r["status"] == "pending" and r["is_mine"]]
        if mine:
            btns = []
            for r in mine:
                if r["can_sign"]:
                    btns.append(f'<a class="btn btn-primary" href="/apps/{eid}/sign/{r["id"]}">Подписать: '
                                f'{esc(r["document_title"])} (этап {r["order_no"]})</a>')
                else:
                    btns.append(f'<span class="chip-note">{esc(r["document_title"])} — ожидает подписания '
                                'предыдущего этапа</span>')
            pkg = "act" if app["status"] == "ACT_SIGNING" else "contract"
            blocks.append('<div class="action-card"><div><h3>Требуется ваша подпись</h3>'
                          f'<p class="muted">Пакет: {esc(PACKAGE_LABELS[pkg])}. Документы этапа можно подписывать в любом порядке.</p>'
                          '<div class="btn-row">' + "".join(btns) + "</div></div></div>")
        if perms["can_withdraw_act"]:
            blocks.append(f'''<details class="card danger-zone"><summary>Отозвать АВР</summary>
              <form method="post" action="/apps/{eid}/withdraw-act">
              <p class="muted small">АВР будет помечен как заменённый, ожидающие подписи отменятся, заявка вернётся в работу.</p>
              <textarea name="reason" required minlength="5" placeholder="Причина отзыва (не менее 5 символов)"></textarea>
              <button class="btn btn-danger btn-sm">Отозвать АВР и вернуть в работу</button></form></details>''')

    if perms.get("is_support_grant"):
        blocks.append('<div class="banner banner-info">Вы просматриваете заявку в рамках временного гранта доступа '
                      'техподдержки. Все действия фиксируются в журнале аудита.</div>')

    customer = esc(app.get("customer_org_name") or "—")
    if app.get("customer_name"):
        customer += f'<div class="muted small">{esc(app["customer_name"])} · {esc(app.get("customer_email") or "")}</div>'
    executor = f'{esc(app.get("tenant_name") or "—")}<div class="muted small">{esc(app.get("tenant_city") or "")} · подписант: {esc(app.get("tenant_signer") or "—")}</div>'
    dl_items = [
        ("Заказчик", customer),
        ("Исполнитель", executor),
        ("Тип экспертизы", esc(expertise_name(app.get("expertise_type")))),
        ("Регион", esc(region_name(app.get("region_code")))),
        ("Объект", esc(app.get("object_name") or "—")),
        ("Адрес", esc(app.get("object_address") or "—")),
        ("Плановая сумма", esc(money(app.get("amount")))),
        ("Срок", esc(fmt_date(app.get("deadline_at")))),
        ("Создана", fmt_dt(app.get("created_at"))),
        ("Подана", fmt_dt(app.get("submitted_at"))),
    ]
    if app.get("closed_at"):
        dl_items.append(("Закрыта", fmt_dt(app.get("closed_at"))))
    if app.get("cancel_reason"):
        dl_items.append(("Причина отмены", esc(app["cancel_reason"])))
    if app.get("description"):
        dl_items.append(("Описание", nl2br(app["description"])))
    dl = "".join(f"<dt>{esc(k)}</dt><dd>{v}</dd>" for k, v in dl_items)
    checklist_dl = f'<div class="note-row">Обязательные документы: <b>{uploaded_req} из {total_req}</b> · <a href="/apps/{eid}?tab=documents">открыть документы</a></div>'

    if team:
        team_html = '<ul class="team-list">' + "".join(
            f'<li>{avatar(m["full_name"])}<div><b>{esc(m["full_name"])}</b>'
            f'<div class="muted small">{esc("Руководитель группы" if m["member_role"] == "leader" else "Эксперт")}'
            f' · {esc(m.get("position") or "")}</div></div></li>' for m in team) + "</ul>"
    else:
        team_html = '<p class="muted">Экспертная группа будет назначена при принятии комплектности.</p>'
    add_team_form = ""
    if perms.get("can_form_team"):
        existing_ids = {m["id"] for m in team}
        candidates = [x for x in core.get_experts(conn, app["tenant_id"]) if x["id"] not in existing_ids]
        if candidates:
            cand_opts = "".join(
                f'<option value="{x["id"]}">{esc(x["full_name"])} · {esc(ROLE_LABELS.get(x["role"], x["role"]))}</option>'
                for x in candidates
            )
            add_team_form = f'''<details class="inline-details team-add"><summary>Добавить участника группы</summary>
          <form method="post" action="/apps/{eid}/team" class="small-form">
            <label>Сотрудник<select name="user_id">{cand_opts}</select></label>
            <label>Роль в группе<select name="member_role"><option value="expert">Эксперт</option><option value="leader">Руководитель группы</option></select></label>
            <button class="btn btn-primary btn-sm">Добавить в группу</button>
          </form></details>'''

    cancel_html = ""
    if perms["can_cancel"]:
        cancel_html = f'''<details class="card danger-zone"><summary>Отменить заявку</summary>
          <form method="post" action="/apps/{eid}/cancel" data-confirm="Отменить заявку? Действие необратимо.">
          <textarea name="reason" required minlength="5" placeholder="Причина отмены (не менее 5 символов)"></textarea>
          <button class="btn btn-danger btn-sm">Отменить заявку</button></form></details>'''

    return f"""
{''.join(blocks)}
<div class="grid2">
  <div class="card"><h3>Сведения о заявке</h3><dl class="dl">{dl}</dl>{checklist_dl}</div>
  <aside class="stack">
    <div class="card"><h3>Экспертная группа</h3>{team_html}{add_team_form}</div>
    {cancel_html}
  </aside>
</div>
<div class="card"><h3>История статусов</h3>{timeline(history[:8])}</div>
"""


# ---------------------------------------------------------------------------
# Documents
# ---------------------------------------------------------------------------

def _tab_documents(conn, user, app, perms, docs, chk) -> str:
    eid = app["id"]
    docs_by_id = {d["id"]: d for d in docs}

    rows = []
    for c in chk:
        d = c.get("document")
        full = docs_by_id.get(d["id"]) if d else None
        if d:
            status_chip = chip("Приложен", "s-closed")
            ver = (
                f'<b>v{esc(d["version_no"])}</b> · <code>{esc(short_hash(d.get("sha256"), 16))}</code> '
                f'{copy_btn(d.get("sha256") or "", "SHA")}'
                f'<div class="muted small">{esc(d.get("file_name") or "")} · {fmt_dt(d.get("created_at"))}</div>'
            )
            action = f'<a class="btn btn-ghost btn-sm" href="/docs/{d["current_version_id"]}" target="_blank" rel="noopener">Открыть</a>'
            if full and len(full.get("versions") or []) > 1:
                vrows = "".join(
                    f'<li><a href="/docs/{v["id"]}" target="_blank" rel="noopener">v{v["version_no"]}</a> · '
                    f'{esc(v["file_name"])} · <code>{esc(short_hash(v["sha256"], 16))}</code> · {fmt_dt(v["created_at"])}</li>'
                    for v in full["versions"]
                )
                action += f'<details class="inline-details"><summary>Версии ({len(full["versions"])})</summary><ul class="ver-list">{vrows}</ul></details>'
        elif c["required"]:
            status_chip = chip("Не приложен", "s-rejected")
            ver = '<span class="muted">—</span>'
            action = f'<a class="btn btn-outline btn-sm" href="/apps/{eid}?tab=documents#upload">Загрузить</a>'
        else:
            status_chip = chip("Необязательно", "s-draft")
            ver = '<span class="muted">—</span>'
            action = ""
        rows.append(
            f'<tr><td><b>{esc(c["title"])}</b><div class="muted small">{esc(c.get("hint") or "")}'
            f'{" · обязательно" if c["required"] else ""}</div></td><td>{status_chip}</td><td>{ver}</td>'
            f'<td class="nowrap">{action}</td></tr>'
        )

    upload_card = ""
    if perms["can_upload"]:
        req_opts = [(r["key"], r["title"] + (" *" if r["required"] else " (дополнительно)"))
                    for r in core.REQUIREMENTS if r["key"] != "additional"]
        req_opts.append(("additional", "Дополнительный документ (новая позиция)"))
        opts = "".join(f'<option value="{k}">{esc(t)}</option>' for k, t in req_opts)
        upload_card = f'''
<form class="card" id="upload" method="post" action="/apps/{eid}/upload" enctype="multipart/form-data">
  <h3>Загрузить документ</h3>
  <div class="form-grid">
    <label>Тип документа<select name="requirement_key">{opts}</select></label>
    <label>Файл<input type="file" name="file" required></label>
  </div>
  <p class="muted small">Загрузка по существующему типу создаёт новую версию (vN+1) и сохраняет предыдущие версии с их SHA-256. Допустимый размер в демо — до 15 МБ.</p>
  <button class="btn btn-primary">Загрузить</button>
</form>'''

    all_rows = "".join(
        f'<tr><td>{esc(d["title"])}</td><td>{esc(DOC_TYPE_LABELS.get(d["doc_type"], d["doc_type"]))}</td>'
        f'<td class="nowrap">v{esc(d.get("version_no") or 1)}</td>'
        f'<td><code>{esc(short_hash(d.get("sha256"), 16))}</code></td>'
        f'<td>{" · ".join(esc(s.get("signer_name") or "—") for s in d.get("signatures") or []) or "—"}</td>'
        f'<td><a class="btn btn-ghost btn-sm" href="/docs/{d["current_version_id"]}" target="_blank" rel="noopener">Открыть</a></td></tr>'
        for d in docs
    ) or '<tr><td colspan="6" class="muted">Документов пока нет.</td></tr>'

    hint = ""
    if not perms["can_upload"] and user["role"] == "customer" and app["status"] in "CLOSED COMPLETENESS_REJECTED CANCELLED".split():
        hint = '<p class="muted small">Заявка закрыта — загрузка документов недоступна, доступен только просмотр.</p>'

    return f"""
<h3 class="section-title">Чек-лист комплектности</h3>
<div class="card flush"><div class="table-wrap"><table class="table"><thead><tr>
<th>Требование</th><th>Статус</th><th>Версия / SHA-256</th><th></th></tr></thead>
<tbody>{''.join(rows)}</tbody></table></div></div>
{hint}
{upload_card}
<div class="card"><h3>Все документы заявки</h3>
<div class="table-wrap"><table class="table"><thead><tr><th>Документ</th><th>Тип</th><th>Версия</th><th>SHA-256</th><th>Подписи</th><th></th></tr></thead>
<tbody>{all_rows}</tbody></table></div></div>
"""


# ---------------------------------------------------------------------------
# Remarks
# ---------------------------------------------------------------------------

def _tab_remarks(conn, user, app, perms, remarks, docs) -> str:
    eid = app["id"]
    submission_docs = [d for d in docs if d["stage"] == "submission" and d["doc_type"] not in
                       {"contract", "contract_appendix", "act", "conclusion"}]
    doc_opts = '<option value="">Без привязки к документу</option>' + "".join(
        f'<option value="{d["id"]}">{esc(d["title"])}</option>' for d in submission_docs)
    sev_opts = "".join(f'<option value="{k}"{" selected" if k == "normal" else ""}>{SEVERITY_LABELS[k]}</option>'
                       for k in ("low", "normal", "high", "critical"))

    add_form = ""
    if perms["can_add_remark"]:
        add_form = f'''
<form class="card" method="post" action="/apps/{eid}/remarks">
  <h3>Новое замечание</h3>
  <div class="form-grid">
    <label class="span2">Суть замечания *<input name="title" required minlength="3" placeholder="Краткая формулировка"></label>
    <label>Раздел / лист<input name="section_ref" placeholder="Например: АР, лист 12"></label>
    <label>Критичность<select name="severity">{sev_opts}</select></label>
    <label>Документ<select name="document_id">{doc_opts}</select></label>
    <label>Срок ответа, дней<input type="number" name="due_days" min="1" max="60" value="10"></label>
    <label class="span2">Описание<textarea name="description" rows="3" placeholder="Подробное описание несоответствия и ссылки на нормы"></textarea></label>
  </div>
  <button class="btn btn-primary">Добавить замечание</button>
</form>'''

    cards = []
    for r in remarks:
        st_label, st_cls = REMARK_STATUS.get(r["status"], (r["status"], "s-draft"))
        resp_html = []
        for rr in r.get("responses") or []:
            dec = ""
            if rr.get("decision") == "accept":
                dec = " " + chip("Ответ принят", "s-closed")
            elif rr.get("decision") == "reject":
                dec = " " + chip("Ответ отклонён", "s-rejected")
            ver = ""
            if rr.get("document_version_id"):
                ver = (f'<div class="small">Новая версия: <a href="/docs/{rr["document_version_id"]}" target="_blank" '
                       f'rel="noopener">v{rr["version_no"]} · {esc(rr.get("file_name") or "")}</a></div>')
            resp_html.append(
                f'<div class="response"><div class="response-head"><b>{esc(rr.get("author_name") or "—")}</b>'
                f'<span class="muted small">{fmt_dt(rr["created_at"])}</span>{dec}</div>'
                + (f'<div class="small">{nl2br(rr.get("comment"))}</div>' if rr.get("comment") else "")
                + ver + "</div>"
            )

        action_form = ""
        if perms["can_respond_remark"] and r["status"] == "open":
            action_form = f'''
<form class="remark-form" method="post" action="/apps/{eid}/remarks/{r["id"]}/respond" enctype="multipart/form-data">
  <textarea name="comment" rows="2" placeholder="Ответ на замечание: что исправлено, что приложено"></textarea>
  <div class="chat-form-row">
    <label class="file-inline">Новая версия документа <input type="file" name="file"></label>
    <button class="btn btn-primary btn-sm">Отправить ответ</button>
  </div>
  <p class="muted small">Файл будет сохранён как новая версия документа «{esc(r.get("document_title") or "—")}».</p>
</form>'''
        elif perms["can_respond_remark"] and r["status"] == "answered":
            action_form = '<p class="muted small">Ответ отправлен и ожидает решения эксперта.</p>'
        if perms["can_decide_remark"] and r["status"] == "answered":
            action_form += f'''
<form class="remark-form" method="post" action="/apps/{eid}/remarks/{r["id"]}/decide">
  <textarea name="comment" rows="1" placeholder="Комментарий (обязателен при отклонении ответа)"></textarea>
  <div class="btn-row"><button class="btn btn-primary btn-sm" name="decision" value="accept">Принять ответ и закрыть</button>
  <button class="btn btn-danger btn-sm" name="decision" value="reject">Отклонить ответ</button></div>
</form>'''

        due_badge = ""
        if r["status"] != "closed" and r.get("due_at"):
            due_badge = (f' <span class="muted small">· срок {fmt_date(r["due_at"])}</span>')
        cards.append(
            f'<div class="card remark-card"><div class="remark-head"><div>'
            f'<span class="badge {SEVERITY_CLASS.get(r["severity"], "s-draft")}">{esc(SEVERITY_LABELS.get(r["severity"], r["severity"]))}</span> '
            f'<b>{esc(r["title"])}</b> {chip(st_label, st_cls)}'
            f'<div class="muted small">Автор: {esc(r.get("author_name") or "—")} · {fmt_dt(r["created_at"])}'
            + (f' · Документ: {esc(r.get("document_title"))}' if r.get("document_title") else "")
            + (f' · Раздел: {esc(r["section_ref"])}' if r.get("section_ref") else "")
            + f'{due_badge}</div></div></div>'
            + (f'<p class="remark-desc">{nl2br(r.get("description"))}</p>' if r.get("description") else "")
            + "".join(resp_html) + action_form + "</div>"
        )

    list_html = "".join(cards) if cards else '<div class="card">' + empty_state(
        "Замечаний пока нет", "Эксперт добавит замечания в процессе экспертизы.") + "</div>"
    return add_form + list_html


# ---------------------------------------------------------------------------
# Contract / act / conclusion
# ---------------------------------------------------------------------------

def _requests_table(reqs, app) -> str:
    if not reqs:
        return ""
    rows = ""
    for r in reqs:
        signer = r.get("signer_name") or ("Заказчик" if r.get("required_party") == "customer" else "Подписант исполнителя")
        rows += (
            f'<tr><td><span class="order-pill">{r["order_no"]}</span></td>'
            f'<td>{esc(r.get("document_title") or "—")}<div class="muted small">v{r.get("version_no")} · '
            f'<code>{esc(short_hash(r.get("sha256"), 12))}</code></div></td>'
            f'<td>{esc(signer)}</td><td>{req_action(r, app)}</td></tr>'
        )
    return (
        '<h4>Подписание по этапам</h4><div class="table-wrap"><table class="table"><thead><tr>'
        "<th>Этап</th><th>Документ</th><th>Подписант</th><th>Статус / действие</th></tr></thead>"
        f"<tbody>{rows}</tbody></table></div>"
    )


def _package_card(title: str, status: str, meta_rows: list, docs: list, reqs: list, app: dict) -> str:
    st_label = PACKAGE_STATUS_LABELS.get(status, status)
    st_cls = PACKAGE_STATUS_CLASS.get(status, "s-draft")
    meta = "".join(f"<dt>{esc(k)}</dt><dd>{v}</dd>" for k, v in meta_rows)
    docs_html = ""
    if docs:
        dlis = "".join(
            f'<li><a href="/docs/{d["current_version_id"]}" target="_blank" rel="noopener">{esc(d["title"])}</a> '
            f'<span class="muted small">v{d.get("version_no") or 1} · SHA-256 {esc(short_hash(d.get("sha256"), 16))}</span></li>'
            for d in docs
        )
        docs_html = f'<h4>Документы пакета</h4><ul class="doc-list">{dlis}</ul>'
    return (
        f'<div class="card package-card"><div class="package-head"><div><h3>{esc(title)}</h3></div>'
        f'<span class="badge {st_cls}">{esc(st_label)}</span></div>'
        f'<dl class="dl dl-inline">{meta}</dl>{docs_html}{_requests_table(reqs, app)}</div>'
    )


def _tab_contract(conn, user, app, reqs, contracts, acts, reviews, docs) -> str:
    parts = []
    for c in contracts:
        cdocs = [d for d in docs if d["doc_type"] in ("contract", "contract_appendix")
                 and d.get("source_ref_type") == "contract" and d.get("source_ref_id") == c["id"]]
        crs = [r for r in reqs if r["package_type"] == "contract" and r["package_id"] == c["id"]]
        meta = [("Сумма", esc(money(c["amount"]))),
                ("Срок", f'{fmt_date(c["starts_at"])} — {fmt_date(c["ends_at"])}'),
                ("Создан", fmt_dt(c["created_at"]))]
        parts.append(_package_card(f'Договор № {c["number"]}', c["status"], meta, cdocs, crs, app))
    for a in acts:
        adocs = [d for d in docs if d["doc_type"] == "act"
                 and d.get("source_ref_type") == "act" and d.get("source_ref_id") == a["id"]]
        ars = [r for r in reqs if r["package_type"] == "act" and r["package_id"] == a["id"]]
        meta = [("Сумма", esc(money(a["amount"]))),
                ("Период работ", f'{fmt_date(a["period_from"])} — {fmt_date(a["period_to"])}'),
                ("Создан", fmt_dt(a["created_at"]))]
        parts.append(_package_card(f'Акт выполненных работ № {a["number"]}', a["status"], meta, adocs, ars, app))
    for rev in reviews:
        rdocs = [d for d in docs if d["doc_type"] == "conclusion"
                 and d.get("source_ref_type") == "conclusion" and d.get("source_ref_id") == rev["id"]]
        rrs = [r for r in reqs if r["package_type"] == "conclusion" and r["package_id"] == rev["id"]]
        meta = [("Создано", fmt_dt(rev["created_at"])), ("Подписано", fmt_dt(rev.get("signed_at")))]
        parts.append(_package_card(f'Заключение экспертизы (#{rev["id"]})', rev["status"], meta, rdocs, rrs, app))
    if not parts:
        return '<div class="card">' + empty_state(
            "Пакеты документов ещё не сформированы",
            "Договор и приложения появятся после принятия комплектности; заключение и АВР — в процессе работы.") + "</div>"
    return "".join(parts)


# ---------------------------------------------------------------------------
# Chat
# ---------------------------------------------------------------------------

def _tab_chat(conn, user, app, perms, messages) -> str:
    eid = app["id"]
    feed = []
    last_date = None
    for m in messages:
        d = fmt_date(m["created_at"])
        if d != last_date:
            feed.append(f'<div class="chat-date">{d}</div>')
            last_date = d
        att = ""
        if m.get("file_name"):
            url = f'/files/message/{m["id"]}'
            if m.get("message_type") == "image":
                att = (f'<a href="{url}" target="_blank" rel="noopener"><img class="chat-img" src="{url}" '
                       f'alt="{esc(m["file_name"])}"></a>')
            elif m.get("message_type") == "video":
                att = (f'<video class="chat-video" controls preload="metadata" src="{url}"></video>'
                       f'<div class="muted small"><a href="{url}" target="_blank" rel="noopener">📹 {esc(m["file_name"])} '
                       f'· {fmt_size(m.get("file_size"))}</a></div>')
            else:
                att = (f'<a class="file-link" href="{url}" target="_blank" rel="noopener">📎 {esc(m["file_name"])} '
                       f'<span class="muted small">{fmt_size(m.get("file_size"))}</span></a>')
        text = f'<div class="msg-text">{nl2br(m.get("body"))}</div>' if m.get("body") else ""
        feed.append(
            f'<div class="msg {"mine" if m["is_mine"] else ""}"><div class="msg-head">'
            f'<b>{esc(m.get("author_name") or "—")}</b>'
            f'<span>{esc(ROLE_LABELS.get(m.get("author_user_role"), ""))}</span>'
            f'<time>{fmt_dt(m["created_at"])}</time></div>{att}{text}</div>'
        )
    feed_html = "".join(feed) if feed else empty_state(
        "Сообщений пока нет", "Напишите первое сообщение — его увидят только участники заявки.")
    if perms["can_chat"]:
        composer = f'''
<form class="chat-form" method="post" action="/apps/{eid}/chat" enctype="multipart/form-data">
  <textarea name="body" rows="2" placeholder="Сообщение участникам заявки…"></textarea>
  <div class="chat-form-row">
    <input type="file" name="file" accept="image/*,video/*,application/pdf,.doc,.docx,.xls,.xlsx,.txt,.gif">
    <button class="btn btn-primary">Отправить</button>
  </div>
</form>'''
    else:
        composer = '<div class="chat-readonly">Чат доступен только участникам заявки; для закрытой заявки — только чтение.</div>'
    return f"""
<div class="grid2 chat-layout">
  <div class="card chat-card">
    <div class="chat-feed">{feed_html}</div>
    {composer}
  </div>
  <aside class="card"><h3>Участники чата</h3>
    <p class="muted small">Заказчик и сотрудники экспертной организации в рамках заявки. Вложения проверяются антивирусом; фото, видео и файлы доступны только участникам.</p>
    <ul class="ticks small">
      <li>Текст, фото, видео, файлы; GIF — при включённом флаге.</li>
      <li>Вложения отдаются через API с проверкой членства, а не по прямой ссылке на хранилище.</li>
      <li>Чат закрывается для записи при переводе заявки в терминальный статус.</li>
    </ul>
  </aside>
</div>
"""


# ---------------------------------------------------------------------------
# History
# ---------------------------------------------------------------------------

def _tab_history(conn, app, history) -> str:
    events = core.rows(
        conn, "SELECT * FROM audit_log WHERE application_id=? ORDER BY id DESC LIMIT 80", (app["id"],))
    rows = "".join(
        f'<tr><td class="nowrap">{fmt_dt(e["occurred_at"])}</td><td>{esc(e.get("actor_name") or "Система")}'
        f'<div class="muted small">{esc(ROLE_LABELS.get(e.get("actor_role"), e.get("actor_role") or ""))}</div></td>'
        f'<td><code>{esc(e["action_code"])}</code></td>'
        f'<td>{esc(e.get("entity_type") or "—")} {esc(e.get("entity_id") or "")}</td>'
        f'<td>{chip(e["outcome"], "s-closed" if e["outcome"] == "success" else "s-rejected")}</td>'
        f'<td><code>{esc(short_hash(e["record_hash"], 12))}</code></td></tr>' for e in events
    ) or '<tr><td colspan="6" class="muted">Событий пока нет.</td></tr>'
    return f"""
<div class="card"><h3>История статусов</h3>{timeline(history)}</div>
<div class="card"><h3>События аудита по заявке</h3>
<div class="table-wrap"><table class="table"><thead><tr><th>Время</th><th>Субъект</th><th>Действие</th><th>Объект</th><th>Исход</th><th>Хеш</th></tr></thead>
<tbody>{rows}</tbody></table></div></div>
"""
