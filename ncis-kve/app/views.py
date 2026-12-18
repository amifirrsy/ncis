"""HTML layout and reusable UI components for the NCIS-KVE demo."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from html import escape
from urllib.parse import quote, urlencode

from core import STATUS_LABELS, STATUS_STAGE, fmt_money

TZ = timezone(timedelta(hours=5))

ROLE_LABELS = {
    "customer": "Заказчик",
    "tenant_admin": "Администратор организации",
    "team_lead": "Руководитель экспертной группы",
    "expert": "Эксперт",
    "signer": "Подписант",
    "operator_admin": "Администратор оператора",
    "support": "Техподдержка",
    "auditor": "Аудитор",
}
PORTAL_LABELS = {
    "customer": "Кабинет заказчика",
    "executor": "Кабинет экспертной организации",
    "staff": "Консоль платформы",
}

STATUS_CLASS = {
    "DRAFT": "s-draft",
    "SUBMITTED": "s-submitted",
    "COMPLETENESS_REWORK": "s-rework",
    "COMPLETENESS_REJECTED": "s-rejected",
    "CONTRACT_SIGNING": "s-contract",
    "IN_PROGRESS": "s-progress",
    "ACT_SIGNING": "s-act",
    "CLOSED": "s-closed",
    "CANCELLED": "s-cancelled",
}
PRIORITY_LABELS = {"low": "Низкий", "normal": "Обычный", "high": "Высокий", "critical": "Критический"}
PRIORITY_CLASS = {"low": "s-draft", "normal": "s-submitted", "high": "s-rework", "critical": "s-rejected"}
SEVERITY_LABELS = {"low": "Низкая", "normal": "Средняя", "high": "Высокая", "critical": "Критическая"}
SEVERITY_CLASS = {"low": "s-draft", "normal": "s-submitted", "high": "s-rework", "critical": "s-rejected"}
TICKET_STATUS_LABELS = {
    "new": "Новый",
    "in_progress": "В работе",
    "waiting_user": "Ждёт ответа",
    "resolved": "Решён",
    "closed": "Закрыт",
    "reopened": "Открыт повторно",
}
TICKET_STATUS_CLASS = {
    "new": "s-submitted",
    "in_progress": "s-progress",
    "waiting_user": "s-rework",
    "resolved": "s-closed",
    "closed": "s-draft",
    "reopened": "s-act",
}
SIG_STATUS_LABELS = {
    "pending": "Ожидает подписи",
    "signed": "Подписано",
    "declined": "Отклонено",
    "cancelled": "Отменено",
}
SIG_STATUS_CLASS = {
    "pending": "s-rework",
    "signed": "s-closed",
    "declined": "s-rejected",
    "cancelled": "s-draft",
}
PACKAGE_LABELS = {"contract": "Договор", "act": "АВР", "conclusion": "Заключение"}
PACKAGE_STATUS_LABELS = {
    "on_customer_signing": "На подписании у заказчика",
    "on_executor_signing": "На подписании у исполнителя",
    "on_signing": "На подписании",
    "signed": "Подписан",
    "declined": "Отклонён",
    "superseded": "Заменён",
    "draft": "Черновик",
}
PACKAGE_STATUS_CLASS = {
    "on_customer_signing": "s-contract",
    "on_executor_signing": "s-contract",
    "on_signing": "s-contract",
    "signed": "s-closed",
    "declined": "s-rejected",
    "superseded": "s-draft",
    "draft": "s-draft",
}


def esc(v) -> str:
    return escape(str(v if v is not None else ""), quote=True)


def fmt_dt(iso: str | None) -> str:
    if not iso:
        return "—"
    try:
        dt = datetime.fromisoformat(str(iso).replace("Z", "+00:00")).astimezone(TZ)
        return dt.strftime("%d.%m.%Y %H:%M")
    except Exception:
        return str(iso)[:16].replace("T", " ")


def fmt_date(iso: str | None) -> str:
    if not iso:
        return "—"
    try:
        dt = datetime.fromisoformat(str(iso).replace("Z", "+00:00")).astimezone(TZ)
        return dt.strftime("%d.%m.%Y")
    except Exception:
        return str(iso)[:10]


def money(v) -> str:
    return f"{fmt_money(v)} ₸"


def badge(status: str, labels: dict | None = None, classes: dict | None = None) -> str:
    labels = labels or STATUS_LABELS
    classes = classes or STATUS_CLASS
    return f'<span class="badge {classes.get(status, "s-draft")}">{esc(labels.get(status, status))}</span>'


def chip(text: str, tone: str = "s-draft") -> str:
    return f'<span class="badge {tone}">{esc(text)}</span>'


def avatar(name: str, size: str = "") -> str:
    parts = [p for p in str(name or "?").replace(".", " ").split() if p]
    initials = (parts[0][0] + (parts[1][0] if len(parts) > 1 else "")).upper() if parts else "?"
    return f'<span class="avatar {size}">{esc(initials)}</span>'


def short_hash(value: str | None, n: int = 12) -> str:
    if not value:
        return "—"
    return value[:n] + "…"


def copy_btn(value: str, label: str = "Копировать") -> str:
    return (
        f'<button type="button" class="btn btn-ghost btn-sm js-copy" data-copy="{esc(value)}">'
        f"{esc(label)}</button>"
    )


def flash(msg: str | None = None, err: str | None = None) -> str:
    out = ""
    if msg:
        out += f'<div class="flash flash-ok">{esc(msg)}</div>'
    if err:
        out += f'<div class="flash flash-err">{esc(err)}</div>'
    return out


def qs(params: dict) -> str:
    clean = {k: v for k, v in params.items() if v not in (None, "")}
    return ("?" + urlencode(clean)) if clean else ""


def stepper(app: dict) -> str:
    steps = ["Подана", "Комплектность", "Договор", "В работе", "АВР", "Закрыта"]
    if app["status"] in {"COMPLETENESS_REJECTED", "CANCELLED"}:
        return ""
    cur = STATUS_STAGE.get(app["status"], 0)
    items = []
    for i, label in enumerate(steps):
        cls = "done" if i < cur else ("current" if i == cur else "todo")
        if app["status"] == "DRAFT" and i == 0:
            cls = "current draft"
        items.append(
            f'<li class="{cls}"><span class="dot">{i + 1}</span><span class="lbl">{label}</span></li>'
        )
    return '<ol class="stepper">' + "".join(items) + "</ol>"


def _nav_items(user: dict) -> list[tuple[str, str, str]]:
    portal = user["portal"]
    role = user["role"]
    if portal == "customer":
        return [
            ("home", "/app", "Главная"),
            ("apps", "/apps", "Мои заявки"),
            ("new", "/apps/new", "Новая заявка"),
            ("signing", "/signing", "Подписание"),
            ("verify", "/verify", "Проверка ЭЦП"),
            ("support", "/support", "Поддержка"),
        ]
    if portal == "executor":
        return [
            ("home", "/app", "Главная"),
            ("apps", "/apps", "Заявки"),
            ("incoming", "/apps?status=SUBMITTED", "Входящие"),
            ("signing", "/signing", "Подписание"),
            ("verify", "/verify", "Проверка ЭЦП"),
            ("support", "/support", "Поддержка"),
        ]
    if role == "operator_admin":
        return [
            ("home", "/app", "Главная"),
            ("apps", "/apps", "Заявки"),
            ("tenants", "/tenants", "Тенанты"),
            ("integration", "/integration", "Интеграция"),
            ("verify", "/verify", "Проверка ЭЦП"),
            ("audit", "/audit", "Аудит"),
            ("support", "/support", "Поддержка"),
        ]
    if role == "support":
        return [
            ("home", "/app", "Главная"),
            ("verify", "/verify", "Проверка ЭЦП"),
            ("support", "/support", "Тикеты"),
        ]
    return [
        ("home", "/app", "Главная"),
        ("verify", "/verify", "Проверка ЭЦП"),
        ("audit", "/audit", "Аудит"),
    ]


def _header(user: dict | None, active: str, unread: int = 0) -> str:
    if not user:
        return (
            '<header class="topbar"><div class="topbar-inner">'
            '<a class="brand" href="/"><span class="brand-mark">Н</span>'
            '<span><b>НЦИС-КВЭ</b><small>Комплексная вневедомственная экспертиза</small></span></a>'
            '<div class="top-right"><span class="demo-pill">демо-стенд</span>'
            '<a class="btn btn-light btn-sm" href="/#accounts">Демо-вход</a></div>'
            "</div></header>"
        )
    items = []
    for key, href, label in _nav_items(user):
        cls = "active" if key == active else ""
        items.append(f'<a class="{cls}" href="{href}">{esc(label)}</a>')
    role_label = ROLE_LABELS.get(user["role"], user["role"])
    bell = (
        f'<a class="bell" href="/notifications" title="Уведомления">🔔'
        + (f'<span class="bell-count">{unread}</span>' if unread else "")
        + "</a>"
    )
    search = (
        '<form class="search" action="/search" method="get">'
        '<input type="search" name="q" placeholder="Номер заявки, название, объект…" aria-label="Поиск">'
        "</form>"
    )
    return (
        '<header class="topbar"><div class="topbar-inner">'
        '<a class="brand" href="/app"><span class="brand-mark">Н</span>'
        '<span><b>НЦИС-КВЭ</b><small>' + esc(PORTAL_LABELS.get(user["portal"], "")) + "</small></span></a>"
        f'<nav class="nav">{"".join(items)}</nav>'
        f'<div class="top-right">{search}{bell}'
        f'<div class="user-chip">{avatar(user["full_name"])}'
        f'<span><b>{esc(user["full_name"])}</b><small>{esc(role_label)}</small></span></div>'
        '<a class="btn btn-outline-light btn-sm" href="/logout">Выйти</a>'
        "</div></div></header>"
    )


def layout(
    user: dict | None,
    title: str,
    body: str,
    active: str = "",
    unread: int = 0,
    msg: str | None = None,
    err: str | None = None,
    wide: bool = False,
) -> str:
    shell = "shell wide" if wide else "shell"
    return (
        "<!doctype html><html lang=\"ru\"><head><meta charset=\"utf-8\">"
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{esc(title)} · НЦИС-КВЭ</title>"
        '<link rel="stylesheet" href="/static/style.css"></head><body>'
        f"{_header(user, active, unread)}"
        f'<main class="{shell}">{flash(msg, err)}{body}</main>'
        '<footer class="footer">НЦИС-КВЭ · демо-стенд · данные вымышлены, ЭЦП: демо-имитация или NCANode · '
        f'{datetime.now(TZ).year}</footer>'
        '<div id="toast" class="toast" role="status" aria-live="polite"></div>'
        '<script src="/static/app.js"></script></body></html>'
    )


def empty_state(text: str, hint: str = "", action_html: str = "") -> str:
    return (
        '<div class="empty"><div class="empty-icon">□</div>'
        f"<div><b>{esc(text)}</b>"
        + (f'<p class="muted">{esc(hint)}</p>' if hint else "")
        + f"</div>{action_html}</div>"
    )


def page_head(title: str, subtitle: str = "", right: str = "", crumbs: str = "") -> str:
    cr = f'<div class="crumbs">{crumbs}</div>' if crumbs else ""
    sub = f'<p class="muted">{subtitle}</p>' if subtitle else ""
    return (
        f'<div class="page-head"><div>{cr}<h1>{title}</h1>{sub}</div>'
        + (f'<div class="head-actions">{right}</div>' if right else "")
        + "</div>"
    )
