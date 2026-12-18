"""НЦИС-КВЭ — demo core: SQLite schema, access rules, documents, workflow."""
from __future__ import annotations

import base64
import hashlib
import html
import json
import os
import re
import sqlite3
import threading
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = Path(os.environ.get("NCIS_DB", BASE_DIR / "ncis_kve.db"))
TZ = timezone(timedelta(hours=5))
AUDIT_LOCK = threading.Lock()
SERVER_SECRET = "ncis-kve-demo-signing-key"

STATUS_LABELS = {
    "DRAFT": "Черновик",
    "SUBMITTED": "Проверка комплектности",
    "COMPLETENESS_REWORK": "На доработке",
    "COMPLETENESS_REJECTED": "Отклонена",
    "CONTRACT_SIGNING": "Подписание договора",
    "IN_PROGRESS": "В работе",
    "ACT_SIGNING": "Подписание АВР",
    "CLOSED": "Закрыта",
    "CANCELLED": "Отменена",
}

STATUS_STAGE = {
    "DRAFT": 0,
    "SUBMITTED": 1,
    "COMPLETENESS_REWORK": 1,
    "COMPLETENESS_REJECTED": 1,
    "CONTRACT_SIGNING": 2,
    "IN_PROGRESS": 3,
    "ACT_SIGNING": 4,
    "CLOSED": 5,
    "CANCELLED": -1,
}

TERMINAL = {"CLOSED", "COMPLETENESS_REJECTED", "CANCELLED"}

EXPERTISE = [
    {"code": "construct", "name": "Конструктивные решения"},
    {"code": "arch", "name": "Архитектурно-планировочные решения"},
    {"code": "eng", "name": "Инженерные сети и оборудование"},
    {"code": "geo", "name": "Инженерно-геологические изыскания"},
    {"code": "fire", "name": "Пожарная безопасность"},
    {"code": "env", "name": "Экологическая безопасность"},
]

REGIONS = [
    {"code": "AST", "name": "г. Астана"},
    {"code": "ALM", "name": "г. Алматы"},
    {"code": "SHY", "name": "г. Шымкент"},
    {"code": "KAR", "name": "Карагандинская область"},
    {"code": "ATY", "name": "Атырауская область"},
    {"code": "MNG", "name": "Мангистауская область"},
]

REQUIREMENTS = [
    {
        "key": "application",
        "title": "Заявление на проведение экспертизы",
        "required": True,
        "hint": "Подписанное заявление по установленной форме",
    },
    {
        "key": "ownership",
        "title": "Правоустанавливающие документы на объект",
        "required": True,
        "hint": "Акт на землю, техпаспорт или договор",
    },
    {
        "key": "project",
        "title": "Проектная документация (АР, КР)",
        "required": True,
        "hint": "Основные разделы проекта, PDF или архив",
    },
    {
        "key": "explanation",
        "title": "Пояснительная записка",
        "required": True,
        "hint": "Общие сведения об объекте и принятых решениях",
    },
    {
        "key": "survey",
        "title": "Отчёт об инженерных изысканиях",
        "required": True,
        "hint": "Геология, геодезия, экология",
    },
    {
        "key": "additional",
        "title": "Дополнительные материалы",
        "required": False,
        "hint": "Согласования, расчёты, заключения — при наличии",
    },
]
REQ_BY_KEY = {r["key"]: r for r in REQUIREMENTS}

CATEGORIES = {
    "auth_ecp": "ЭЦП и доступ",
    "documents": "Документы и загрузка",
    "application": "Заявка и статусы",
    "integration": "Интеграция",
    "other": "Другое",
}
TICKET_STATUS_LABELS = {
    "new": "Новый",
    "in_progress": "В работе",
    "waiting_user": "Ждёт ответа",
    "resolved": "Решён",
    "closed": "Закрыт",
    "reopened": "Открыт повторно",
}
PRIORITY_LABELS = {"low": "Низкий", "normal": "Обычный", "high": "Высокий", "critical": "Критический"}

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS sequences (kind TEXT PRIMARY KEY, value INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS tenants (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, bin TEXT, city TEXT, status TEXT DEFAULT 'active',
  specialization TEXT, signer_name TEXT, phone TEXT, email TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS customer_orgs (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, bin TEXT, address TEXT, director TEXT, phone TEXT, email TEXT
);
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE NOT NULL, full_name TEXT NOT NULL,
  role TEXT NOT NULL, portal TEXT NOT NULL, party TEXT, tenant_id INTEGER, customer_org_id INTEGER,
  position TEXT, email TEXT, phone TEXT, cert_serial TEXT, cert_issuer TEXT, cert_valid_to TEXT,
  avatar_color TEXT, is_demo INTEGER DEFAULT 1
);
CREATE TABLE IF NOT EXISTS sessions (
  token TEXT PRIMARY KEY, user_id INTEGER NOT NULL, created_at TEXT, expires_at TEXT
);
CREATE TABLE IF NOT EXISTS applications (
  id INTEGER PRIMARY KEY AUTOINCREMENT, public_number TEXT UNIQUE NOT NULL,
  tenant_id INTEGER NOT NULL, customer_user_id INTEGER NOT NULL, customer_org_id INTEGER,
  expertise_type TEXT, region_code TEXT, title TEXT, object_name TEXT, object_address TEXT,
  description TEXT, status TEXT NOT NULL, sub_status TEXT, amount REAL DEFAULT 0,
  currency TEXT DEFAULT 'KZT', priority TEXT DEFAULT 'normal', deadline_at TEXT,
  requirement_set TEXT DEFAULT 'base_v1', submitted_at TEXT, accepted_at TEXT,
  contract_signed_at TEXT, work_started_at TEXT, work_completed_at TEXT, act_signed_at TEXT,
  closed_at TEXT, created_at TEXT, updated_at TEXT, cancel_reason TEXT
);
CREATE TABLE IF NOT EXISTS status_history (
  id INTEGER PRIMARY KEY AUTOINCREMENT, application_id INTEGER NOT NULL,
  from_status TEXT, to_status TEXT, actor_name TEXT, actor_role TEXT, comment TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS team_members (
  id INTEGER PRIMARY KEY AUTOINCREMENT, application_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
  member_role TEXT NOT NULL, added_at TEXT, UNIQUE(application_id, user_id)
);
CREATE TABLE IF NOT EXISTS documents (
  id INTEGER PRIMARY KEY AUTOINCREMENT, application_id INTEGER NOT NULL, doc_type TEXT NOT NULL,
  requirement_key TEXT, title TEXT NOT NULL, stage TEXT NOT NULL, is_required INTEGER DEFAULT 0,
  owner_party TEXT, status TEXT DEFAULT 'active', current_version_id INTEGER,
  source_ref_type TEXT, source_ref_id INTEGER, created_by INTEGER, created_at TEXT
);
CREATE TABLE IF NOT EXISTS document_versions (
  id INTEGER PRIMARY KEY AUTOINCREMENT, document_id INTEGER NOT NULL, version_no INTEGER NOT NULL,
  file_name TEXT NOT NULL, mime_type TEXT NOT NULL, size_bytes INTEGER, sha256 TEXT NOT NULL,
  content BLOB, uploaded_by INTEGER, source TEXT DEFAULT 'web', created_at TEXT,
  UNIQUE(document_id, version_no)
);
CREATE TABLE IF NOT EXISTS contracts (
  id INTEGER PRIMARY KEY AUTOINCREMENT, application_id INTEGER NOT NULL, tenant_id INTEGER,
  number TEXT UNIQUE NOT NULL, doc_id INTEGER, amount REAL, currency TEXT DEFAULT 'KZT',
  status TEXT, starts_at TEXT, ends_at TEXT, signed_at TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS acts (
  id INTEGER PRIMARY KEY AUTOINCREMENT, application_id INTEGER NOT NULL, contract_id INTEGER,
  number TEXT UNIQUE NOT NULL, doc_id INTEGER, amount REAL, currency TEXT DEFAULT 'KZT',
  period_from TEXT, period_to TEXT, status TEXT, signed_at TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS expert_reviews (
  id INTEGER PRIMARY KEY AUTOINCREMENT, application_id INTEGER NOT NULL, status TEXT,
  doc_id INTEGER, created_at TEXT, updated_at TEXT, signed_at TEXT
);
CREATE TABLE IF NOT EXISTS remarks (
  id INTEGER PRIMARY KEY AUTOINCREMENT, application_id INTEGER NOT NULL, author_user_id INTEGER,
  document_id INTEGER, section_ref TEXT, severity TEXT, title TEXT, description TEXT,
  status TEXT DEFAULT 'open', due_at TEXT, created_at TEXT, closed_at TEXT
);
CREATE TABLE IF NOT EXISTS remark_responses (
  id INTEGER PRIMARY KEY AUTOINCREMENT, remark_id INTEGER NOT NULL, author_user_id INTEGER,
  party TEXT, comment TEXT, document_version_id INTEGER, decision TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS signature_requests (
  id INTEGER PRIMARY KEY AUTOINCREMENT, application_id INTEGER NOT NULL,
  package_type TEXT NOT NULL, package_id INTEGER NOT NULL, document_id INTEGER NOT NULL,
  document_version_id INTEGER NOT NULL, required_party TEXT NOT NULL, required_role TEXT NOT NULL,
  order_no INTEGER NOT NULL, signer_user_id INTEGER, signer_org_id INTEGER,
  status TEXT DEFAULT 'pending', decline_reason TEXT, expires_at TEXT, completed_at TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS signatures (
  id INTEGER PRIMARY KEY AUTOINCREMENT, request_id INTEGER UNIQUE NOT NULL,
  document_version_id INTEGER NOT NULL, signer_user_id INTEGER, signer_role TEXT,
  cert_serial TEXT, signed_hash TEXT, signature_value TEXT, signed_at TEXT,
  verification_status TEXT DEFAULT 'valid', verification_details TEXT,
  method TEXT DEFAULT 'ncalayer', created_at TEXT
);
CREATE TABLE IF NOT EXISTS challenges (
  id TEXT PRIMARY KEY, user_id INTEGER NOT NULL, request_id INTEGER NOT NULL,
  intent TEXT NOT NULL, intent_sha256 TEXT, expires_at TEXT, status TEXT DEFAULT 'pending',
  created_at TEXT
);
CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT, application_id INTEGER NOT NULL, author_user_id INTEGER,
  author_role TEXT, message_type TEXT DEFAULT 'text', body TEXT, file_name TEXT, file_mime TEXT,
  file_content BLOB, file_sha256 TEXT, file_size INTEGER, gif_key TEXT, visibility TEXT DEFAULT 'participants',
  created_at TEXT
);
CREATE TABLE IF NOT EXISTS tickets (
  id INTEGER PRIMARY KEY AUTOINCREMENT, public_number TEXT UNIQUE NOT NULL, created_by_user_id INTEGER,
  linked_user_id INTEGER, application_id INTEGER, subject TEXT, category TEXT, priority TEXT,
  status TEXT DEFAULT 'new', assignee_user_id INTEGER, created_at TEXT, updated_at TEXT,
  resolved_at TEXT, closed_at TEXT, satisfaction INTEGER, sla_first_response_at TEXT, sla_resolve_at TEXT
);
CREATE TABLE IF NOT EXISTS ticket_messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ticket_id INTEGER NOT NULL, author_user_id INTEGER,
  body TEXT, visibility TEXT DEFAULT 'participants', file_name TEXT, file_mime TEXT,
  file_content BLOB, file_sha256 TEXT, file_size INTEGER, created_at TEXT
);
CREATE TABLE IF NOT EXISTS ticket_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ticket_id INTEGER NOT NULL, actor_user_id INTEGER,
  event_type TEXT, from_val TEXT, to_val TEXT, comment TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS access_grants (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ticket_id INTEGER NOT NULL, support_user_id INTEGER,
  requested_by_user_id INTEGER, granted_by_user_id INTEGER, scope TEXT, application_id INTEGER,
  reason TEXT, requested_hours INTEGER DEFAULT 72, status TEXT DEFAULT 'pending', valid_until TEXT,
  created_at TEXT, decided_at TEXT, revoked_at TEXT
);
CREATE TABLE IF NOT EXISTS notifications (
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, title TEXT, body TEXT,
  entity_type TEXT, entity_id INTEGER, read INTEGER DEFAULT 0, created_at TEXT
);
CREATE TABLE IF NOT EXISTS audit_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT, occurred_at TEXT NOT NULL, actor_user_id INTEGER,
  actor_name TEXT, actor_role TEXT, action_code TEXT NOT NULL, entity_type TEXT, entity_id TEXT,
  application_id INTEGER, tenant_id INTEGER, outcome TEXT DEFAULT 'success', ip TEXT, details TEXT,
  prev_hash TEXT, record_hash TEXT
);
CREATE TABLE IF NOT EXISTS outbox_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT UNIQUE, event_type TEXT, application_id INTEGER,
  public_number TEXT, payload TEXT, status TEXT DEFAULT 'pending', attempts INTEGER DEFAULT 0,
  last_error TEXT, created_at TEXT, sent_at TEXT
);
CREATE TABLE IF NOT EXISTS integration_errors (
  id INTEGER PRIMARY KEY AUTOINCREMENT, direction TEXT DEFAULT 'out', outbox_event_id INTEGER,
  application_id INTEGER, error_code TEXT, error_text TEXT, retryable INTEGER DEFAULT 1,
  attempt_no INTEGER DEFAULT 1, resolved_at TEXT, resolved_by INTEGER, resolution_note TEXT, created_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_app_tenant ON applications(tenant_id, status);
CREATE INDEX IF NOT EXISTS idx_app_customer ON applications(customer_org_id, status);
CREATE INDEX IF NOT EXISTS idx_docs_app ON documents(application_id, doc_type);
CREATE INDEX IF NOT EXISTS idx_versions_doc ON document_versions(document_id, version_no DESC);
CREATE INDEX IF NOT EXISTS idx_sr_app ON signature_requests(application_id, status);
CREATE INDEX IF NOT EXISTS idx_msgs_app ON messages(application_id, created_at);
CREATE INDEX IF NOT EXISTS idx_tickets_status ON tickets(status, priority);
CREATE INDEX IF NOT EXISTS idx_audit_time ON audit_log(occurred_at DESC);
"""


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def _ensure_column(conn: sqlite3.Connection, table: str, column: str, ddl: str) -> None:
    cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")


def init_db() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = connect()
    try:
        conn.executescript(SCHEMA)
        # Миграции для уже существующих демо-БД (SQLite не поддерживает ADD COLUMN IF NOT EXISTS).
        _ensure_column(conn, "signatures", "verification_details", "TEXT")
        conn.commit()
    finally:
        conn.close()


def rows(conn: sqlite3.Connection, sql: str, params: tuple | list = ()) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


def row(conn: sqlite3.Connection, sql: str, params: tuple | list = ()) -> dict[str, Any] | None:
    r = conn.execute(sql, params).fetchone()
    return dict(r) if r else None


def scalar(conn: sqlite3.Connection, sql: str, params: tuple | list = ()) -> Any:
    r = conn.execute(sql, params).fetchone()
    return r[0] if r else None


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def iso_local(y: int, m: int, d: int, hh: int = 10, mm: int = 0) -> str:
    dt = datetime(y, m, d, hh, mm, tzinfo=TZ).astimezone(timezone.utc)
    return dt.isoformat(timespec="seconds").replace("+00:00", "Z")


def plus_days_iso(days: int, base: str | None = None) -> str:
    if base:
        dt = datetime.fromisoformat(base.replace("Z", "+00:00"))
    else:
        dt = datetime.now(timezone.utc)
    return (dt + timedelta(days=days)).isoformat(timespec="seconds").replace("+00:00", "Z")


def today_local() -> date:
    return datetime.now(TZ).date()


def fmt_date_ru(iso: str | None) -> str:
    if not iso:
        return "—"
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(TZ)
        months = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля",
                  "августа", "сентября", "октября", "ноября", "декабря"]
        return f"{dt.day} {months[dt.month - 1]} {dt.year} г."
    except Exception:
        return iso[:10]


def fmt_money(value: float | int | None) -> str:
    if value is None:
        return "0,00"
    return f"{value:,.2f}".replace(",", " ").replace(".", ",")


def esc(value: Any) -> str:
    return html.escape(str(value or ""), quote=True)


def next_number(conn: sqlite3.Connection, kind: str) -> str:
    prefixes = {"application": "КВЭ", "contract": "ДГ", "act": "АВР", "ticket": "SUP"}
    r = conn.execute("SELECT value FROM sequences WHERE kind=?", (kind,)).fetchone()
    value = (r["value"] if r else 0) + 1
    if r:
        conn.execute("UPDATE sequences SET value=? WHERE kind=?", (value, kind))
    else:
        conn.execute("INSERT INTO sequences(kind, value) VALUES (?, ?)", (kind, value))
    year = today_local().year
    prefix = prefixes[kind]
    if kind == "ticket":
        return f"{prefix}-{year}-{value:06d}"
    return f"{prefix}-{year}-{value:06d}"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def demo_sign(intent: str, cert_serial: str) -> str:
    return hashlib.sha256(f"{SERVER_SECRET}|{intent}|{cert_serial}".encode("utf-8")).hexdigest()


def audit_details(details: dict | None) -> str:
    return json.dumps(details or {}, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def insert_audit(
    conn: sqlite3.Connection,
    actor: dict | None,
    action_code: str,
    entity_type: str | None = None,
    entity_id: Any = None,
    application_id: int | None = None,
    tenant_id: int | None = None,
    outcome: str = "success",
    details: dict | None = None,
    occurred_at: str | None = None,
    ip: str | None = None,
) -> dict:
    with AUDIT_LOCK:
        occurred = occurred_at or now_utc()
        last = conn.execute("SELECT record_hash FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()
        prev_hash = last["record_hash"] if last else "GENESIS"
        actor_id = actor["id"] if actor else None
        actor_name = actor["full_name"] if actor else "Система"
        actor_role = actor["role"] if actor else "system"
        details_json = audit_details(details)
        payload = "|".join([
            prev_hash, occurred, str(actor_id or 0), action_code, entity_type or "",
            str(entity_id or ""), outcome, details_json,
        ])
        record_hash = hashlib.sha256(payload.encode("utf-8")).hexdigest()
        cur = conn.execute(
            """INSERT INTO audit_log(occurred_at, actor_user_id, actor_name, actor_role, action_code,
               entity_type, entity_id, application_id, tenant_id, outcome, ip, details, prev_hash, record_hash)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (occurred, actor_id, actor_name, actor_role, action_code, entity_type, str(entity_id) if entity_id else None,
             application_id, tenant_id, outcome, ip, details_json, prev_hash, record_hash),
        )
        conn.commit()
        return {"id": cur.lastrowid, "record_hash": record_hash, "occurred_at": occurred}


def verify_audit_chain(conn: sqlite3.Connection) -> dict:
    rows_ = conn.execute("SELECT * FROM audit_log ORDER BY id ASC").fetchall()
    prev = "GENESIS"
    for r in rows_:
        payload = "|".join([
            prev, r["occurred_at"], str(r["actor_user_id"] or 0), r["action_code"],
            r["entity_type"] or "", r["entity_id"] or "", r["outcome"], r["details"] or "{}",
        ])
        expected = hashlib.sha256(payload.encode("utf-8")).hexdigest()
        if r["prev_hash"] != prev or r["record_hash"] != expected:
            return {"ok": False, "broken_id": r["id"], "checked": len(rows_), "last_hash": prev}
        prev = expected
    return {"ok": True, "checked": len(rows_), "last_hash": prev, "last_id": rows_[-1]["id"] if rows_ else None}


def notify(conn: sqlite3.Connection, user_id: int | None, title: str, body: str,
           entity_type: str | None = None, entity_id: int | None = None) -> None:
    if not user_id:
        return
    conn.execute(
        "INSERT INTO notifications(user_id,title,body,entity_type,entity_id,read,created_at) VALUES (?,?,?,?,?,0,?)",
        (user_id, title, body, entity_type, entity_id, now_utc()),
    )


def enqueue_event(conn: sqlite3.Connection, app: dict, event_type: str, payload: dict,
                  status: str = "sent", created_at: str | None = None) -> int:
    # Unique idempotency key per outbox message: repeated transitions of the same
    # application (e.g. resubmit / regenerate within one second) must not collide.
    nonce = uuid.uuid4().hex
    event_id = hashlib.sha256(f"{app['id']}|{event_type}|{created_at or now_utc()}|{nonce}".encode()).hexdigest()[:32]
    cur = conn.execute(
        """INSERT INTO outbox_events(event_id,event_type,application_id,public_number,payload,status,attempts,created_at,sent_at)
           VALUES (?,?,?,?,?,?,?,?,?)""",
        (event_id, event_type, app["id"], app["public_number"],
         json.dumps(payload, ensure_ascii=False), status, 1 if status == "sent" else 0,
         created_at or now_utc(), created_at or now_utc() if status == "sent" else None),
    )
    return int(cur.lastrowid)


def add_history(conn: sqlite3.Connection, app_id: int, from_status: str | None, to_status: str,
                actor: dict | None, comment: str | None = None, created_at: str | None = None) -> None:
    conn.execute(
        """INSERT INTO status_history(application_id,from_status,to_status,actor_name,actor_role,comment,created_at)
           VALUES (?,?,?,?,?,?,?)""",
        (app_id, from_status, to_status, actor["full_name"] if actor else "Система",
         actor["role"] if actor else "system", comment, created_at or now_utc()),
    )


def get_user(conn: sqlite3.Connection, user_id: int) -> dict | None:
    return row(conn, "SELECT * FROM users WHERE id=?", (user_id,))


def get_app(conn: sqlite3.Connection, app_id: int) -> dict | None:
    return row(conn, """
        SELECT a.*, t.name tenant_name, t.bin tenant_bin, t.city tenant_city, t.signer_name tenant_signer,
               u.full_name customer_name, u.email customer_email, u.phone customer_phone,
               co.name customer_org_name, co.bin customer_bin, co.address customer_address,
               co.director customer_director, co.email customer_org_email, co.phone customer_org_phone
        FROM applications a
        LEFT JOIN tenants t ON t.id=a.tenant_id
        LEFT JOIN users u ON u.id=a.customer_user_id
        LEFT JOIN customer_orgs co ON co.id=a.customer_org_id
        WHERE a.id=?
    """, (app_id,))


def active_grant(conn: sqlite3.Connection, user: dict, app_id: int) -> dict | None:
    return row(conn, """
        SELECT * FROM access_grants WHERE support_user_id=? AND application_id=?
        AND status='active' AND valid_until > ? ORDER BY id DESC LIMIT 1
    """, (user["id"], app_id, now_utc()))


def is_team_member(conn: sqlite3.Connection, user_id: int, app_id: int) -> bool:
    return bool(scalar(conn, "SELECT 1 FROM team_members WHERE application_id=? AND user_id=?", (app_id, user_id)))


def can_view_app(conn: sqlite3.Connection, user: dict, app: dict) -> bool:
    role = user["role"]
    if role == "operator_admin":
        return True
    if role == "customer":
        return app["customer_user_id"] == user["id"] or (user["customer_org_id"] and app["customer_org_id"] == user["customer_org_id"])
    if role == "support":
        return bool(active_grant(conn, user, app["id"]))
    if role == "auditor":
        return False
    if app["tenant_id"] != user["tenant_id"]:
        return False
    if role == "expert":
        return is_team_member(conn, user["id"], app["id"])
    return role in {"tenant_admin", "team_lead", "signer"}


def visible_apps(conn: sqlite3.Connection, user: dict) -> list[dict]:
    base = """
        SELECT a.*, t.name tenant_name, u.full_name customer_name, co.name customer_org_name
        FROM applications a
        LEFT JOIN tenants t ON t.id=a.tenant_id
        LEFT JOIN users u ON u.id=a.customer_user_id
        LEFT JOIN customer_orgs co ON co.id=a.customer_org_id
    """
    params: list[Any] = []
    where: list[str] = []
    role = user["role"]
    if role == "operator_admin":
        pass
    elif role == "customer":
        where.append("(a.customer_user_id=? OR a.customer_org_id=?)")
        params += [user["id"], user["customer_org_id"] or -1]
    elif role in {"tenant_admin", "team_lead", "signer"}:
        where.append("a.tenant_id=?")
        params.append(user["tenant_id"])
    elif role == "expert":
        where.append("a.tenant_id=? AND EXISTS (SELECT 1 FROM team_members tm WHERE tm.application_id=a.id AND tm.user_id=?)")
        params += [user["tenant_id"], user["id"]]
    elif role == "support":
        where.append("EXISTS (SELECT 1 FROM access_grants g WHERE g.application_id=a.id AND g.support_user_id=? AND g.status='active' AND g.valid_until > ?)")
        params += [user["id"], now_utc()]
    elif role == "auditor":
        where.append("0=1")
    else:
        where.append("0=1")
    if where:
        base += " WHERE " + " AND ".join(where)
    base += " ORDER BY a.updated_at DESC, a.id DESC"
    return rows(conn, base, params)


def stage_info(app: dict) -> dict:
    return {"index": STATUS_STAGE.get(app["status"], 0), "label": STATUS_LABELS.get(app["status"], app["status"])}


def serialize_app(app: dict) -> dict:
    exp = next((e["name"] for e in EXPERTISE if e["code"] == app.get("expertise_type")), app.get("expertise_type"))
    reg = next((r["name"] for r in REGIONS if r["code"] == app.get("region_code")), app.get("region_code"))
    return {
        "id": app["id"], "number": app["public_number"], "title": app["title"],
        "object_name": app["object_name"], "object_address": app["object_address"],
        "status": app["status"], "status_label": STATUS_LABELS.get(app["status"], app["status"]),
        "stage": stage_info(app), "tenant_id": app["tenant_id"], "tenant_name": app.get("tenant_name"),
        "customer_name": app.get("customer_name"), "customer_org_name": app.get("customer_org_name"),
        "expertise": app.get("expertise_type"), "expertise_name": exp,
        "region": app.get("region_code"), "region_name": reg,
        "amount": app["amount"], "currency": app["currency"], "priority": app["priority"],
        "deadline_at": app["deadline_at"], "created_at": app["created_at"], "updated_at": app["updated_at"],
        "submitted_at": app["submitted_at"], "closed_at": app["closed_at"],
        "sub_status": app.get("sub_status"),
    }


def get_experts(conn: sqlite3.Connection, tenant_id: int) -> list[dict]:
    users_ = rows(conn, """
        SELECT id, full_name, role, position, cert_serial FROM users
        WHERE tenant_id=? AND role IN ('expert','team_lead') ORDER BY CASE role WHEN 'team_lead' THEN 0 ELSE 1 END, full_name
    """, (tenant_id,))
    for u in users_:
        if u["role"] == "expert":
            u["attestation"] = "Действует до 12.09.2027"
            u["competencies"] = "КР · Конструктивные решения"
        else:
            u["attestation"] = "Руководитель группы"
            u["competencies"] = "Комплексная экспертиза"
    return users_


def get_team(conn: sqlite3.Connection, app_id: int) -> list[dict]:
    return rows(conn, """
        SELECT tm.member_role, u.id, u.full_name, u.role, u.position, u.cert_serial
        FROM team_members tm JOIN users u ON u.id=tm.user_id
        WHERE tm.application_id=? ORDER BY CASE tm.member_role WHEN 'leader' THEN 0 ELSE 1 END, u.full_name
    """, (app_id,))


def get_tenant_signers(conn: sqlite3.Connection, tenant_id: int) -> list[dict]:
    return rows(conn, "SELECT * FROM users WHERE tenant_id=? AND role='signer' ORDER BY id", (tenant_id,))


def permissions_for(conn: sqlite3.Connection, user: dict, app: dict) -> dict:
    role = user["role"]
    status = app["status"]
    is_customer = role == "customer" and (app["customer_user_id"] == user["id"] or (user["customer_org_id"] and app["customer_org_id"] == user["customer_org_id"]))
    is_tenant = user["tenant_id"] == app["tenant_id"]
    team = is_team_member(conn, user["id"], app["id"]) if is_tenant else False
    can_manage = is_tenant and role in {"team_lead", "tenant_admin"}
    can_expert = is_tenant and role in {"expert", "team_lead"} and (role == "team_lead" or team)
    p = {
        "is_customer": bool(is_customer), "is_tenant": bool(is_tenant), "is_support_grant": role == "support",
        "can_submit": bool(is_customer and status in {"DRAFT", "COMPLETENESS_REWORK"}),
        "can_upload": bool((is_customer and status in {"DRAFT", "COMPLETENESS_REWORK"}) or (is_tenant and status == "IN_PROGRESS" and (role in {"team_lead", "tenant_admin"} or (role == "expert" and team)))),
        "can_check_completeness": bool(can_manage and status == "SUBMITTED"),
        "can_form_team": bool(can_manage and status == "IN_PROGRESS"),
        "can_add_remark": bool(can_expert and status == "IN_PROGRESS"),
        "can_respond_remark": bool(is_customer and status == "IN_PROGRESS"),
        "can_decide_remark": bool(can_expert and status == "IN_PROGRESS"),
        "can_generate_conclusion": bool(can_manage and status == "IN_PROGRESS"),
        "can_complete": bool(can_manage and status == "IN_PROGRESS"),
        "can_regenerate_contract": bool(can_manage and status == "CONTRACT_SIGNING"),
        "can_withdraw_act": bool(can_manage and status == "ACT_SIGNING"),
        "can_cancel": bool((is_customer and status in {"DRAFT", "SUBMITTED", "COMPLETENESS_REWORK", "CONTRACT_SIGNING"}) or (role == "operator_admin" and status not in TERMINAL)),
        "can_chat": bool((is_customer or (is_tenant and (role in {"team_lead", "tenant_admin", "signer"} or team))) and status not in TERMINAL),
        "can_view": True,
    }
    return p


def request_unlocked(conn: sqlite3.Connection, request: dict) -> bool:
    lower = scalar(conn, """
        SELECT 1 FROM signature_requests WHERE package_type=? AND package_id=? AND status='pending'
        AND order_no < ? LIMIT 1
    """, (request["package_type"], request["package_id"], request["order_no"]))
    return not bool(lower)


def get_requests(conn: sqlite3.Connection, app_id: int) -> list[dict]:
    return rows(conn, """
        SELECT sr.*, d.title document_title, dv.version_no, dv.sha256, dv.file_name,
               u.full_name signer_name
        FROM signature_requests sr
        LEFT JOIN documents d ON d.id=sr.document_id
        LEFT JOIN document_versions dv ON dv.id=sr.document_version_id
        LEFT JOIN users u ON u.id=sr.signer_user_id
        WHERE sr.application_id=? ORDER BY sr.package_type, sr.order_no, sr.id
    """, (app_id,))


def signature_summary(conn: sqlite3.Connection, app_id: int, viewer: dict) -> list[dict]:
    reqs = get_requests(conn, app_id)
    for r in reqs:
        r["can_sign"] = bool(
            r["status"] == "pending" and r["signer_user_id"] == viewer["id"]
            and (not r["expires_at"] or r["expires_at"] > now_utc()) and request_unlocked(conn, r)
        )
        r["is_mine"] = r["signer_user_id"] == viewer["id"]
    return reqs


def get_messages(conn: sqlite3.Connection, app_id: int, viewer: dict) -> list[dict]:
    msgs = rows(conn, """
        SELECT m.*, u.full_name author_name, u.role author_user_role
        FROM messages m LEFT JOIN users u ON u.id=m.author_user_id
        WHERE m.application_id=? AND m.visibility='participants' ORDER BY m.created_at, m.id
    """, (app_id,))
    for m in msgs:
        m.pop("file_content", None)
        m["is_mine"] = m["author_user_id"] == viewer["id"]
    return msgs


def get_remarks(conn: sqlite3.Connection, app_id: int) -> list[dict]:
    rem = rows(conn, """
        SELECT r.*, u.full_name author_name, d.title document_title
        FROM remarks r LEFT JOIN users u ON u.id=r.author_user_id
        LEFT JOIN documents d ON d.id=r.document_id
        WHERE r.application_id=? ORDER BY CASE r.status WHEN 'open' THEN 0 WHEN 'answered' THEN 1 ELSE 2 END, r.created_at DESC
    """, (app_id,))
    for r in rem:
        r["responses"] = rows(conn, """
            SELECT rr.*, u.full_name author_name, dv.version_no, dv.file_name
            FROM remark_responses rr LEFT JOIN users u ON u.id=rr.author_user_id
            LEFT JOIN document_versions dv ON dv.id=rr.document_version_id
            WHERE rr.remark_id=? ORDER BY rr.created_at
        """, (r["id"],))
    return rem


def get_documents(conn: sqlite3.Connection, app_id: int) -> list[dict]:
    docs = rows(conn, """
        SELECT d.*, dv.version_no current_version_no, dv.sha256 current_sha256, dv.file_name current_file_name,
               dv.mime_type current_mime, dv.size_bytes current_size, dv.created_at version_created_at,
               (SELECT COUNT(*) FROM document_versions x WHERE x.document_id=d.id) version_count
        FROM documents d LEFT JOIN document_versions dv ON dv.id=d.current_version_id
        WHERE d.application_id=? ORDER BY d.created_at, d.id
    """, (app_id,))
    for d in docs:
        d["versions"] = rows(conn, """
            SELECT id, version_no, file_name, mime_type, size_bytes, sha256, uploaded_by, source, created_at
            FROM document_versions WHERE document_id=? ORDER BY version_no DESC
        """, (d["id"],))
        d["signatures"] = rows(conn, """
            SELECT s.*, u.full_name signer_name FROM signatures s
            LEFT JOIN users u ON u.id=s.signer_user_id
            WHERE s.document_version_id IN (SELECT id FROM document_versions WHERE document_id=?)
            ORDER BY s.signed_at
        """, (d["id"],))
    return docs


def get_ticket(conn: sqlite3.Connection, ticket_id: int) -> dict | None:
    t = row(conn, """
        SELECT t.*, u.full_name author_name, a.full_name assignee_name, app.public_number, app.title app_title,
               app.status app_status, app.tenant_id
        FROM tickets t LEFT JOIN users u ON u.id=t.created_by_user_id
        LEFT JOIN users a ON a.id=t.assignee_user_id
        LEFT JOIN applications app ON app.id=t.application_id WHERE t.id=?
    """, (ticket_id,))
    if not t:
        return None
    t["messages"] = rows(conn, """
        SELECT tm.*, u.full_name author_name, u.role author_role FROM ticket_messages tm
        LEFT JOIN users u ON u.id=tm.author_user_id WHERE tm.ticket_id=? ORDER BY tm.created_at, tm.id
    """, (ticket_id,))
    t["events"] = rows(conn, """
        SELECT te.*, u.full_name actor_name FROM ticket_events te LEFT JOIN users u ON u.id=te.actor_user_id
        WHERE te.ticket_id=? ORDER BY te.created_at, te.id
    """, (ticket_id,))
    t["grants"] = rows(conn, """
        SELECT g.*, s.full_name support_name, gb.full_name granted_by_name
        FROM access_grants g LEFT JOIN users s ON s.id=g.support_user_id
        LEFT JOIN users gb ON gb.id=g.granted_by_user_id WHERE g.ticket_id=? ORDER BY g.id DESC
    """, (ticket_id,))
    return t


def create_generated_doc(conn: sqlite3.Connection, app: dict, doc_type: str, title: str,
                         stage: str, source_ref_type: str | None, source_ref_id: int | None,
                         content: str, actor_id: int | None, created_at: str | None = None) -> tuple[dict, dict]:
    created = created_at or now_utc()
    data = content.encode("utf-8")
    digest = sha256_bytes(data)
    cur = conn.execute("""
        INSERT INTO documents(application_id,doc_type,requirement_key,title,stage,is_required,owner_party,status,
        current_version_id,source_ref_type,source_ref_id,created_by,created_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
    """, (app["id"], doc_type, None, title, stage, 0, "executor", "active", None,
          source_ref_type, source_ref_id, actor_id, created))
    doc_id = cur.lastrowid
    fname = re.sub(r"[^0-9A-Za-zА-Яа-яЁё._-]+", "_", title).strip("_") + ".html"
    cur2 = conn.execute("""
        INSERT INTO document_versions(document_id,version_no,file_name,mime_type,size_bytes,sha256,content,uploaded_by,source,created_at)
        VALUES (?,?,?,?,?,?,?,?,?,?)
    """, (doc_id, 1, fname, "text/html; charset=utf-8", len(data), digest, data, actor_id, "generated", created))
    ver_id = cur2.lastrowid
    conn.execute("UPDATE documents SET current_version_id=? WHERE id=?", (ver_id, doc_id))
    doc = dict(conn.execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone())
    ver = dict(conn.execute("SELECT * FROM document_versions WHERE id=?", (ver_id,)).fetchone())
    ver.pop("content", None)
    return doc, ver


def create_uploaded_doc(conn: sqlite3.Connection, app: dict, user: dict, requirement_key: str,
                        file_name: str, mime_type: str, content: bytes, title: str | None = None,
                        created_at: str | None = None) -> tuple[dict, dict]:
    created = created_at or now_utc()
    digest = sha256_bytes(content)
    req = REQ_BY_KEY.get(requirement_key)
    doc_title = title or (req["title"] if req else file_name)
    existing = None
    if requirement_key and requirement_key != "additional":
        existing = row(conn, """SELECT * FROM documents WHERE application_id=? AND requirement_key=?
                              AND doc_type NOT IN ('contract','contract_appendix','act','conclusion') ORDER BY id LIMIT 1""",
                       (app["id"], requirement_key))
    if existing:
        doc_id = existing["id"]
        version_no = int(scalar(conn, "SELECT COALESCE(MAX(version_no),0)+1 FROM document_versions WHERE document_id=?", (doc_id,)))
        cur = conn.execute("""
            INSERT INTO document_versions(document_id,version_no,file_name,mime_type,size_bytes,sha256,content,uploaded_by,source,created_at)
            VALUES (?,?,?,?,?,?,?,?,?,?)
        """, (doc_id, version_no, file_name, mime_type, len(content), digest, content, user["id"], "web", created))
        ver_id = cur.lastrowid
        conn.execute("UPDATE documents SET current_version_id=? WHERE id=?", (ver_id, doc_id))
        doc = dict(conn.execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone())
        ver = dict(conn.execute("SELECT * FROM document_versions WHERE id=?", (ver_id,)).fetchone())
        ver.pop("content", None)
        return doc, ver
    cur = conn.execute("""
        INSERT INTO documents(application_id,doc_type,requirement_key,title,stage,is_required,owner_party,status,
        current_version_id,source_ref_type,source_ref_id,created_by,created_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
    """, (app["id"], requirement_key or "additional", requirement_key, doc_title, "submission",
          1 if req and req["required"] else 0, "customer", "active", None, None, None, user["id"], created))
    doc_id = cur.lastrowid
    cur2 = conn.execute("""
        INSERT INTO document_versions(document_id,version_no,file_name,mime_type,size_bytes,sha256,content,uploaded_by,source,created_at)
        VALUES (?,?,?,?,?,?,?,?,?,?)
    """, (doc_id, 1, file_name, mime_type, len(content), digest, content, user["id"], "web", created))
    ver_id = cur2.lastrowid
    conn.execute("UPDATE documents SET current_version_id=? WHERE id=?", (ver_id, doc_id))
    doc = dict(conn.execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone())
    ver = dict(conn.execute("SELECT * FROM document_versions WHERE id=?", (ver_id,)).fetchone())
    ver.pop("content", None)
    return doc, ver


def checklist(conn: sqlite3.Connection, app: dict) -> list[dict]:
    docs = rows(conn, """SELECT d.*, dv.version_no, dv.sha256, dv.file_name FROM documents d
                         LEFT JOIN document_versions dv ON dv.id=d.current_version_id
                         WHERE d.application_id=? AND d.stage='submission' ORDER BY d.created_at""", (app["id"],))
    out = []
    for req in REQUIREMENTS:
        matching = [d for d in docs if d["requirement_key"] == req["key"]]
        if req["key"] == "additional":
            if not matching:
                out.append({**req, "document": None, "status": "optional"})
            for d in matching:
                out.append({**req, "title": d["title"], "document": d, "status": "uploaded"})
        else:
            d = matching[0] if matching else None
            out.append({**req, "document": d, "status": "uploaded" if d else "missing"})
    return out


def contract_docs(conn: sqlite3.Connection, contract_id: int) -> list[dict]:
    return rows(conn, """SELECT d.*, dv.version_no, dv.sha256, dv.file_name FROM documents d
                         LEFT JOIN document_versions dv ON dv.id=d.current_version_id
                         WHERE d.source_ref_type='contract' AND d.source_ref_id=? ORDER BY d.id""", (contract_id,))


def act_docs(conn: sqlite3.Connection, act_id: int) -> list[dict]:
    return rows(conn, """SELECT d.*, dv.version_no, dv.sha256, dv.file_name FROM documents d
                         LEFT JOIN document_versions dv ON dv.id=d.current_version_id
                         WHERE d.source_ref_type='act' AND d.source_ref_id=? ORDER BY d.id""", (act_id,))


def doc_status_for_package(conn: sqlite3.Connection, doc_id: int) -> dict:
    reqs = rows(conn, "SELECT status, COUNT(*) c FROM signature_requests WHERE document_id=? GROUP BY status", (doc_id,))
    return {r["status"]: r["c"] for r in reqs}
