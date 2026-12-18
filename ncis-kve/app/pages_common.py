"""Shared helpers and constants for server-rendered pages."""
from __future__ import annotations

from datetime import datetime
from urllib.parse import quote

import core
import views
from views import (
    STATUS_CLASS, STATUS_LABELS, TICKET_STATUS_CLASS, TICKET_STATUS_LABELS, avatar, badge, chip,
    esc, fmt_date, fmt_dt, money, short_hash,
)

TZ = views.TZ

DOC_TYPE_LABELS = {
    "application": "Заявление",
    "ownership": "Правоустанавливающие документы",
    "project": "Проектная документация",
    "explanation": "Пояснительная записка",
    "survey": "Отчёт об изысканиях",
    "additional": "Дополнительные материалы",
    "contract": "Договор",
    "contract_appendix": "Приложение к договору",
    "act": "Акт выполненных работ",
    "conclusion": "Заключение экспертизы",
}
GRANT_STATUS_LABELS = {
    "pending": "Ожидает подтверждения",
    "active": "Активен",
    "rejected": "Отклонён",
    "revoked": "Отозван",
    "expired": "Истёк",
}
GRANT_STATUS_CLASS = {
    "pending": "s-rework",
    "active": "s-closed",
    "rejected": "s-rejected",
    "revoked": "s-draft",
    "expired": "s-draft",
}
CATEGORY_LABELS = {
    "auth_ecp": "ЭЦП и доступ",
    "documents": "Документы и загрузка",
    "application": "Заявка и статусы",
    "integration": "Интеграция",
    "other": "Другое",
}
STATUS_ORDER = [
    "DRAFT", "SUBMITTED", "COMPLETENESS_REWORK", "CONTRACT_SIGNING", "IN_PROGRESS",
    "ACT_SIGNING", "CLOSED", "COMPLETENESS_REJECTED", "CANCELLED",
]
DEMO_USERS = [
    ("customer", "Заказчик · ТОО «Астана-Стройпроект»", "Подаёт заявки, отвечает на замечания, подписывает договор и АВР."),
    ("customer2", "Представитель заказчика", "Второй пользователь той же организации: видит общие заявки организации."),
    ("lead1", "Руководитель экспертной группы", "Проверяет комплектность, ведёт заявку, формирует заключение и АВР."),
    ("expert1", "Эксперт", "Работает с замечаниями и версиями документов назначенных заявок."),
    ("signer1", "Подписант организации", "Подписывает договоры и АВР со стороны исполнителя."),
    ("admin1", "Администратор экспертной организации", "Управляет организацией; в демо видит те же очереди заявок."),
    ("operator", "Администратор оператора", "Видит все тенанты, интеграцию и журнал аудита."),
    ("support", "Техподдержка", "Ведёт тикеты и запрашивает временный доступ к данным."),
    ("auditor", "Аудитор", "Просматривает журнал аудита и проверяет целостность цепочки."),
]


def nl2br(v) -> str:
    return esc(v).replace("\n", "<br>")


def fmt_size(n) -> str:
    try:
        n = int(n)
    except (TypeError, ValueError):
        return "—"
    if n < 1024:
        return f"{n} Б"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} КБ"
    return f"{n / (1024 * 1024):.2f} МБ"


def unread_count(conn, user) -> int:
    if not user:
        return 0
    return int(core.scalar(conn, "SELECT COUNT(*) FROM notifications WHERE user_id=? AND read=0", (user["id"],)) or 0)


def expertise_name(code: str | None) -> str:
    return next((e["name"] for e in core.EXPERTISE if e["code"] == code), code or "—")


def region_name(code: str | None) -> str:
    return next((r["name"] for r in core.REGIONS if r["code"] == code), code or "—")


def options(items: list[tuple[str, str]], selected: str | None) -> str:
    return "".join(
        f'<option value="{esc(v)}"{" selected" if str(selected or "") == str(v) else ""}>{esc(t)}</option>'
        for v, t in items
    )


def status_options(selected: str | None = "", include_all: bool = True) -> str:
    items = []
    if include_all:
        items.append(("", "Все статусы"))
    items += [(s, STATUS_LABELS[s]) for s in STATUS_ORDER]
    return options(items, selected)


def stat_card(label: str, value, hint: str = "", href: str = "#", tone: str = "") -> str:
    return (
        f'<a class="stat {tone}" href="{href}"><span class="stat-label">{esc(label)}</span>'
        f'<span class="stat-value">{esc(value)}</span>'
        f'<span class="stat-hint">{esc(hint)}</span></a>'
    )


def action_item(app: dict, reason: str, tone: str, href: str) -> str:
    return (
        f'<a class="action-item" href="{href}"><span class="action-dot {tone}"></span>'
        f'<span class="action-text"><b>{esc(app["public_number"])} · {esc(app["title"])}</b>'
        f'<small>{esc(reason)}</small></span><span class="arrow">→</span></a>'
    )


def apps_table(apps: list[dict], show_customer: bool = True, empty_text: str = "Заявок пока нет",
               empty_hint: str = "") -> str:
    if not apps:
        return views.empty_state(empty_text, empty_hint)
    rows = []
    for a in apps:
        org = esc(a.get("tenant_name") or "—")
        if show_customer:
            cust = esc(a.get("customer_org_name") or a.get("customer_name") or "")
            org += f'<div class="muted small">{cust}</div>'
        rows.append(
            f'<tr><td><a class="num" href="/apps/{a["id"]}">{esc(a["public_number"])}</a>'
            f'<div class="muted small">{esc(a["title"])}</div></td>'
            f"<td>{org}</td><td>{badge(a['status'])}</td>"
            f'<td class="nowrap">{fmt_dt(a.get("updated_at"))}</td>'
            f'<td class="nowrap muted">{fmt_date(a.get("deadline_at"))}</td></tr>'
        )
    return (
        '<div class="table-wrap"><table class="table"><thead><tr>'
        "<th>Заявка</th><th>Исполнитель / заказчик</th><th>Статус</th><th>Обновлена</th><th>Срок</th>"
        f"</tr></thead><tbody>{''.join(rows)}</tbody></table></div>"
    )


def tickets_table(tickets: list[dict], empty_text: str = "Тикетов нет") -> str:
    if not tickets:
        return views.empty_state(empty_text)
    now = core.now_utc()
    rows = []
    for t in tickets:
        if t["status"] in {"resolved", "closed"}:
            sla = '<span class="muted small">закрыт</span>'
        elif t.get("sla_resolve_at") and t["sla_resolve_at"] < now:
            sla = chip("SLA просрочен", "s-rejected")
        else:
            sla = f'<span class="muted small">до {fmt_dt(t.get("sla_resolve_at"))}</span>'
        rows.append(
            f'<tr><td><a class="num" href="/support/{t["id"]}">{esc(t["public_number"])}</a>'
            f'<div class="muted small">{esc(t["subject"])}</div></td>'
            f'<td>{esc(t.get("author_name") or "—")}</td>'
            f'<td>{chip(views.PRIORITY_LABELS.get(t["priority"], t["priority"]), views.PRIORITY_CLASS.get(t["priority"], "s-draft"))}</td>'
            f'<td>{badge(t["status"], TICKET_STATUS_LABELS, TICKET_STATUS_CLASS)}</td>'
            f'<td>{esc(t.get("assignee_name") or "—")}</td>'
            f'<td class="nowrap">{fmt_dt(t.get("updated_at"))}</td><td>{sla}</td></tr>'
        )
    return (
        '<div class="table-wrap"><table class="table"><thead><tr>'
        "<th>Тикет</th><th>Автор</th><th>Приоритет</th><th>Статус</th><th>Исполнитель</th>"
        f"<th>Обновлён</th><th>SLA</th></tr></thead><tbody>{''.join(rows)}</tbody></table></div>"
    )


def timeline(history: list[dict]) -> str:
    if not history:
        return '<p class="muted">Событий пока нет.</p>'
    items = []
    for h in history:
        role = views.ROLE_LABELS.get(h.get("actor_role"), h.get("actor_role") or "")
        items.append(
            f'<li><span class="tl-dot"></span><div><b>{esc(STATUS_LABELS.get(h["to_status"], h["to_status"]))}</b> '
            f'<span class="muted small">{fmt_dt(h["created_at"])}</span>'
            + (f'<div class="small">{esc(h.get("comment") or "")}</div>' if h.get("comment") else "")
            + f'<div class="muted small">{esc(h.get("actor_name") or "—")} · {esc(role)}</div></div></li>'
        )
    return '<ul class="timeline">' + "".join(items) + "</ul>"


def notif_link(n: dict) -> str:
    et, eid = n.get("entity_type"), n.get("entity_id")
    if et == "application" and eid:
        return f"/apps/{eid}"
    if et == "ticket" and eid:
        return f"/support/{eid}"
    return "/notifications"


def notif_mini(conn, user: dict) -> str:
    items = core.rows(conn, "SELECT * FROM notifications WHERE user_id=? ORDER BY id DESC LIMIT 4", (user["id"],))
    if not items:
        return views.empty_state("Уведомлений пока нет")
    lis = []
    for n in items:
        dot = '<span class="dot-unread"></span>' if not n["read"] else ""
        lis.append(
            f'<li>{dot}<div><a href="{notif_link(n)}"><b>{esc(n["title"])}</b></a>'
            f'<div class="muted small">{esc(n["body"])}</div>'
            f'<div class="muted small">{fmt_dt(n["created_at"])}</div></div></li>'
        )
    return f'<ul class="notif-list">{"".join(lis)}</ul>'


def filter_apps(apps: list[dict], q: str = "", status: str = "", date_from: str = "", date_to: str = "") -> list[dict]:
    ql = (q or "").strip().lower()
    out = []
    for a in apps:
        if ql:
            hay = " ".join(str(a.get(k) or "") for k in (
                "public_number", "title", "object_name", "tenant_name", "customer_name", "customer_org_name",
            )).lower()
            if ql not in hay:
                continue
        if status and a["status"] != status:
            continue
        created = (a.get("created_at") or "")[:10]
        if date_from and created and created < date_from:
            continue
        if date_to and created and created > date_to:
            continue
        out.append(a)
    if ql:
        out.sort(key=lambda a: 0 if str(a["public_number"]).lower() == ql else 1)
    return out


def demo_accounts(conn) -> list[dict]:
    out = []
    for username, label, desc in DEMO_USERS:
        u = core.row(conn, "SELECT * FROM users WHERE username=?", (username,))
        if not u:
            continue
        org = ""
        if u.get("tenant_id"):
            org = core.scalar(conn, "SELECT name FROM tenants WHERE id=?", (u["tenant_id"],)) or ""
        elif u.get("customer_org_id"):
            org = core.scalar(conn, "SELECT name FROM customer_orgs WHERE id=?", (u["customer_org_id"],)) or ""
        out.append({
            "username": username, "full_name": u["full_name"], "label": label, "desc": desc,
            "role": u["role"], "role_label": views.ROLE_LABELS.get(u["role"], u["role"]),
            "portal": u["portal"], "org": org,
        })
    return out


def req_action(req: dict, app: dict) -> str:
    if req["status"] == "pending":
        if req.get("is_mine"):
            if req.get("can_sign"):
                return (f'<a class="btn btn-primary btn-sm" href="/apps/{app["id"]}/sign/{req["id"]}">'
                        "Подписать</a>")
            if req.get("expires_at") and req["expires_at"] < core.now_utc():
                return chip("Срок истёк", "s-rejected")
            return chip(f"Заблокировано: ожидает этап {int(req['order_no']) - 1}", "s-draft")
        return chip("Ожидает подписи", "s-rework")
    if req["status"] == "signed":
        return chip(f"Подписано {fmt_dt(req.get('completed_at'))}", "s-closed")
    if req["status"] == "declined":
        return chip("Отклонено: " + (req.get("decline_reason") or ""), "s-rejected")
    return chip(views.SIG_STATUS_LABELS.get(req["status"], req["status"]),
                views.SIG_STATUS_CLASS.get(req["status"], "s-draft"))
