#!/usr/bin/env python3
"""NCIS-KVE demo stand: stdlib-only HTTP server (ThreadingHTTPServer + SQLite).

Run:  python3 app/server.py --port 8787
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import secrets
import sys
import traceback
from datetime import datetime, timedelta, timezone
from email.parser import BytesParser
from email.policy import default as EMAIL_POLICY
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlencode, urlsplit, urlunsplit

import core
import flows
import ncanode
import pages
import seed
import views

APP_DIR = Path(__file__).resolve().parent
STATIC_DIR = APP_DIR / "static"
STATIC_FILES = {
    "style.css": "text/css; charset=utf-8",
    "app.js": "application/javascript; charset=utf-8",
}
SESSION_COOKIE = "ncis_session"
SESSION_DAYS = 7
MAX_BODY = 32 * 1024 * 1024
DEFAULT_HOST = os.environ.get("NCIS_HOST", "127.0.0.1")
DEFAULT_PORT = int(os.environ.get("NCIS_PORT", "8787"))

APP_CSP = (
    "default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; "
    "style-src 'self' 'unsafe-inline'; script-src 'self'; frame-src 'self'; "
    "object-src 'none'; base-uri 'none'; form-action 'self'"
)
DOC_CSP = "sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:"
STAFF_ROLES = {"support", "operator_admin"}
AUDIT_ROLES = {"operator_admin", "auditor"}


def _is_staff(user: dict) -> bool:
    return user["role"] in STAFF_ROLES


def _content_disposition(name: str, inline: bool) -> str:
    name = (name or "file.bin").replace('"', "").replace("\r", "").replace("\n", "")
    ascii_name = re.sub(r"[^0-9A-Za-z._\-]+", "_", name).strip("_") or "file.bin"
    return f"{'inline' if inline else 'attachment'}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}"


class BodyTooLarge(Exception):
    pass


ROUTES = [
    ("GET", re.compile(r"^/$"), "page_landing"),
    ("GET", re.compile(r"^/healthz$"), "page_healthz"),
    ("GET", re.compile(r"^/static/(?P<name>[A-Za-z0-9_.\-]+)$"), "page_static"),
    ("GET", re.compile(r"^/login$"), "page_login"),
    ("GET", re.compile(r"^/logout$"), "page_logout"),
    ("GET", re.compile(r"^/app$"), "page_dashboard"),
    ("GET", re.compile(r"^/apps$"), "page_apps"),
    ("GET", re.compile(r"^/apps/new$"), "page_new_app"),
    ("POST", re.compile(r"^/apps/new$"), "post_new_app"),
    ("GET", re.compile(r"^/apps/(?P<aid>\d+)$"), "page_app"),
    ("GET", re.compile(r"^/apps/(?P<aid>\d+)/sign/(?P<rid>\d+)$"), "page_sign"),
    ("POST", re.compile(r"^/apps/(?P<aid>\d+)/upload$"), "post_upload"),
    ("POST", re.compile(r"^/apps/(?P<aid>\d+)/submit$"), "post_submit"),
    ("POST", re.compile(r"^/apps/(?P<aid>\d+)/completeness$"), "post_completeness"),
    ("POST", re.compile(r"^/apps/(?P<aid>\d+)/team$"), "post_team"),
    ("POST", re.compile(r"^/apps/(?P<aid>\d+)/remarks$"), "post_remark_add"),
    ("POST", re.compile(r"^/apps/(?P<aid>\d+)/remarks/(?P<rid>\d+)/respond$"), "post_remark_respond"),
    ("POST", re.compile(r"^/apps/(?P<aid>\d+)/remarks/(?P<rid>\d+)/decide$"), "post_remark_decide"),
    ("POST", re.compile(r"^/apps/(?P<aid>\d+)/conclusion$"), "post_conclusion"),
    ("POST", re.compile(r"^/apps/(?P<aid>\d+)/complete$"), "post_complete"),
    ("POST", re.compile(r"^/apps/(?P<aid>\d+)/withdraw-act$"), "post_withdraw_act"),
    ("POST", re.compile(r"^/apps/(?P<aid>\d+)/cancel$"), "post_cancel"),
    ("POST", re.compile(r"^/apps/(?P<aid>\d+)/chat$"), "post_chat"),
    ("POST", re.compile(r"^/apps/(?P<aid>\d+)/sign/(?P<rid>\d+)$"), "post_sign"),
    ("POST", re.compile(r"^/apps/(?P<aid>\d+)/decline/(?P<rid>\d+)$"), "post_decline"),
    ("GET", re.compile(r"^/signing$"), "page_signing"),
    ("GET", re.compile(r"^/verify$"), "page_verify"),
    ("POST", re.compile(r"^/verify$"), "post_verify"),
    ("GET", re.compile(r"^/ncanode/demo-ca\.crt$"), "page_ncanode_ca"),
    ("GET", re.compile(r"^/search$"), "page_search"),
    ("GET", re.compile(r"^/notifications$"), "page_notifications"),
    ("POST", re.compile(r"^/notifications/read$"), "post_notifications_read"),
    ("GET", re.compile(r"^/support$"), "page_support"),
    ("GET", re.compile(r"^/support/new$"), "page_support_new"),
    ("POST", re.compile(r"^/support/new$"), "post_support_new"),
    ("GET", re.compile(r"^/support/(?P<tid>\d+)$"), "page_ticket"),
    ("POST", re.compile(r"^/support/(?P<tid>\d+)/message$"), "post_ticket_message"),
    ("POST", re.compile(r"^/support/(?P<tid>\d+)/status$"), "post_ticket_status"),
    ("POST", re.compile(r"^/support/(?P<tid>\d+)/grant$"), "post_ticket_grant"),
    ("POST", re.compile(r"^/support/grant/(?P<gid>\d+)/decide$"), "post_grant_decide"),
    ("POST", re.compile(r"^/support/grant/(?P<gid>\d+)/revoke$"), "post_grant_revoke"),
    ("GET", re.compile(r"^/audit$"), "page_audit"),
    ("GET", re.compile(r"^/audit/export$"), "page_audit_export"),
    ("GET", re.compile(r"^/integration$"), "page_integration"),
    ("POST", re.compile(r"^/integration/(?P<eid>\d+)/retry$"), "post_integration_retry"),
    ("POST", re.compile(r"^/integration/errors/(?P<eid>\d+)/resolve$"), "post_integration_resolve"),
    ("POST", re.compile(r"^/integration/ncanode/check$"), "post_ncanode_check"),
    ("GET", re.compile(r"^/tenants$"), "page_tenants"),
    ("GET", re.compile(r"^/docs/(?P<vid>\d+)$"), "page_doc"),
    ("GET", re.compile(r"^/files/message/(?P<mid>\d+)$"), "page_message_file"),
    ("GET", re.compile(r"^/files/ticket-message/(?P<mid>\d+)$"), "page_ticket_file"),
]


class AppHandler(BaseHTTPRequestHandler):
    server_version = "NCIS-KVE-Demo/1.0"
    protocol_version = "HTTP/1.1"

    # ------------------------------------------------------------------ infra
    def log_message(self, fmt, *args):
        if getattr(self, "_quiet", False):
            return
        sys.stderr.write("[%s] %s\n" % (self.log_date_time_string(), fmt % args))
        sys.stderr.flush()

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")

    def _handle(self, method: str):
        self._quiet = False
        parsed = urlsplit(self.path)
        path = parsed.path or "/"
        self.query = {k: v[-1] for k, v in parse_qs(parsed.query, keep_blank_values=True).items()}
        self.fields: dict = {}
        self.files: dict = {}
        self.body = b""
        if method == "POST":
            try:
                self.body = self._read_body()
                self.fields, self.files = self._parse_form(self.body)
            except BodyTooLarge:
                self.close_connection = True
                return self._plain(413, "Request body too large")
        conn = core.connect()
        self.user = None
        self.token = None
        try:
            self.conn = conn
            self.user, self.token = self._load_user(conn)
            for meth, rx, action in ROUTES:
                if meth != method:
                    continue
                m = rx.match(path)
                if m:
                    getattr(self, action)(**m.groupdict())
                    return
            if self.user is None:
                self._redirect("/")
            else:
                self._not_found("Страница не найдена.")
        except Exception:
            traceback.print_exc()
            try:
                u = getattr(self, "user", None)
                body = views.page_head("Внутренняя ошибка", "Попробуйте обновить страницу или вернуться на главную.") + (
                    '<div class="card">' + views.empty_state(
                        "Что-то пошло не так", "Ошибка записана в журнал сервера. Данные не изменены, если операция не завершилась.",
                        '<a class="btn btn-primary btn-sm" href="/app">На главную</a>') + "</div>"
                )
                self._html(500, views.layout(u, "Ошибка", body))
            except Exception:
                traceback.print_exc()
        finally:
            conn.close()

    def _read_body(self) -> bytes:
        raw = self.headers.get("Content-Length")
        try:
            n = int(raw) if raw else 0
        except ValueError:
            n = 0
        if n < 0:
            n = 0
        if n > MAX_BODY:
            raise BodyTooLarge()
        return self.rfile.read(n) if n else b""

    def _parse_form(self, body: bytes) -> tuple[dict, dict]:
        raw_ct = self.headers.get("Content-Type") or ""
        ctype = raw_ct.split(";")[0].strip().lower()
        if ctype == "application/x-www-form-urlencoded":
            qs = parse_qs(body.decode("utf-8", "replace"), keep_blank_values=True)
            return {k: v[-1] for k, v in qs.items()}, {}
        if ctype == "multipart/form-data":
            header = f"Content-Type: {raw_ct}\r\nMIME-Version: 1.0\r\n\r\n".encode("utf-8", "replace")
            msg = BytesParser(policy=EMAIL_POLICY).parsebytes(header + body)
            fields: dict = {}
            files: dict = {}
            if msg.is_multipart():
                for part in msg.iter_parts():
                    if part.get_content_disposition() != "form-data":
                        continue
                    name = part.get_param("name", header="content-disposition")
                    if not name:
                        continue
                    filename = part.get_filename()
                    payload = part.get_payload(decode=True) or b""
                    if filename is not None:
                        fname = filename.replace("\\", "/").rsplit("/", 1)[-1].strip() or "file.bin"
                        mime = part.get_content_type() or "application/octet-stream"
                        files[name] = (fname, mime, payload)
                    else:
                        charset = part.get_content_charset() or "utf-8"
                        fields[name] = payload.decode(charset, "replace")
            return fields, files
        return {}, {}

    def _file(self, field: str):
        f = self.files.get(field)
        if not f:
            return None
        filename, mime, content = f
        if not content:
            return None
        return filename, mime, content

    # -------------------------------------------------------------- responses
    def _send(self, status: int, body, ctype: str, headers: dict | None = None):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        if not headers or "Cache-Control" not in headers:
            self.send_header("Cache-Control", "no-store")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD" and body:
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def _html(self, status: int, html: str, headers: dict | None = None):
        hdr = {
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "same-origin",
            "X-Frame-Options": "SAMEORIGIN",
            "Content-Security-Policy": APP_CSP,
        }
        if headers:
            hdr.update(headers)
        self._send(status, html, "text/html; charset=utf-8", hdr)

    def _plain(self, status: int, text: str):
        self._send(status, text, "text/plain; charset=utf-8", {"X-Content-Type-Options": "nosniff"})

    def _json(self, status: int, obj):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self._send(status, data, "application/json; charset=utf-8", {"X-Content-Type-Options": "nosniff",
                                                                     "Cache-Control": "no-store"})

    def _send_doc(self, name: str, mime: str, content: bytes):
        base = (mime or "application/octet-stream").split(";")[0].strip().lower()
        inline = (base in {"text/html", "application/pdf", "text/plain"}
                  or base.startswith("image/") or base.startswith("video/"))
        if base == "image/svg+xml":
            inline = False
        headers = {
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
            "Content-Disposition": _content_disposition(name, inline),
        }
        if base in {"text/html", "application/xhtml+xml"}:
            headers["Content-Security-Policy"] = DOC_CSP
        elif base == "image/svg+xml":
            headers["Content-Security-Policy"] = "sandbox; default-src 'none'; style-src 'unsafe-inline'"
        else:
            # PDF and other inline-previewable uploads must not run scripts or navigate the top window.
            headers["Content-Security-Policy"] = "sandbox"
        ctype = base + ("; charset=utf-8" if base.startswith("text/") or base == "application/xhtml+xml" else "")
        self._send(200, content, ctype, headers)

    def _send_media(self, name: str, mime: str, content: bytes):
        base = (mime or "application/octet-stream").split(";")[0].strip().lower()
        inline = (base.startswith("image/") or base.startswith("video/") or base.startswith("audio/")
                  or base in {"application/pdf", "text/plain"})
        if base in {"image/svg+xml", "text/html", "application/xhtml+xml"}:
            inline = False
        headers = {
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
            "Content-Disposition": _content_disposition(name, inline),
            "Content-Security-Policy": "sandbox",
        }
        ctype = base + ("; charset=utf-8" if base.startswith("text/") else "")
        self._send(200, content, ctype, headers)

    def _redirect(self, location: str, msg: str | None = None, err: str | None = None, cookie: str | None = None):
        if msg or err:
            sp = urlsplit(location)
            params = {k: v[-1] for k, v in parse_qs(sp.query, keep_blank_values=True).items()}
            if msg:
                params["msg"] = str(msg)[:500]
            if err:
                params["err"] = str(err)[:500]
            location = urlunsplit(("", "", sp.path or "/", urlencode(params), sp.fragment))
        self.send_response(303)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        if cookie is not None:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()

    def _forbidden(self, message: str = "У вас нет доступа к этому разделу."):
        body = views.page_head("Доступ запрещён", "") + (
            '<div class="card">' + views.empty_state(
                "Недостаточно прав", message, '<a class="btn btn-primary btn-sm" href="/app">На главную</a>')
            + "</div>"
        )
        self._html(403, views.layout(self.user, "Доступ запрещён", body, active=""))

    def _not_found(self, text: str = "Страница не найдена или у вас нет доступа."):
        body = views.page_head("Не найдено", "") + (
            '<div class="card">' + views.empty_state(
                "Ничего не найдено", text, '<a class="btn btn-primary btn-sm" href="/app">На главную</a>')
            + "</div>"
        )
        self._html(404, views.layout(self.user, "Не найдено", body, active=""))

    # ---------------------------------------------------------------- session
    def _load_user(self, conn):
        raw = self.headers.get("Cookie")
        if not raw:
            return None, None
        cookie = SimpleCookie()
        try:
            cookie.load(raw)
        except Exception:
            return None, None
        morsel = cookie.get(SESSION_COOKIE)
        if not morsel or not morsel.value:
            return None, None
        token = morsel.value
        sess = core.row(conn, "SELECT * FROM sessions WHERE token=?", (token,))
        if not sess:
            return None, None
        if sess.get("expires_at") and sess["expires_at"] < core.now_utc():
            conn.execute("DELETE FROM sessions WHERE token=?", (token,))
            conn.commit()
            return None, None
        user = core.get_user(conn, sess["user_id"])
        if not user:
            return None, None
        return user, token

    def _need_user(self) -> bool:
        if not self.user:
            self._redirect("/")
            return False
        return True

    def _load_app(self, aid: str):
        try:
            app_id = int(aid)
        except (TypeError, ValueError):
            app_id = 0
        app = core.get_app(self.conn, app_id) if app_id else None
        if not app or not core.can_view_app(self.conn, self.user, app):
            self._not_found("Заявка не найдена или у вас нет доступа к ней.")
            return None
        return app

    def _app_redirect(self, aid: int, tab: str | None = None, msg: str | None = None, err: str | None = None):
        loc = f"/apps/{int(aid)}" + (f"?tab={tab}" if tab else "")
        self._redirect(loc, msg=msg, err=err)

    def _ticket_for_action(self, tid: str):
        ticket = core.get_ticket(self.conn, int(tid))
        if not ticket:
            self._not_found("Тикет не найден.")
            return None
        if not (_is_staff(self.user) or ticket["created_by_user_id"] == self.user["id"]):
            self._not_found("Тикет не найден или у вас нет доступа к нему.")
            return None
        return ticket

    # ------------------------------------------------------------------- auth
    def page_landing(self):
        if self.user:
            return self._redirect("/app")
        self._html(200, pages.landing(self.conn))

    def page_healthz(self):
        self._quiet = True
        try:
            n_users = int(core.scalar(self.conn, "SELECT COUNT(*) FROM users") or 0)
            n_apps = int(core.scalar(self.conn, "SELECT COUNT(*) FROM applications") or 0)
            nc = ncanode.health(timeout=1.0)
            self._json(200, {"status": "ok", "service": "ncis-kve-demo", "time": core.now_utc(),
                             "users": n_users, "applications": n_apps,
                             "ncanode": {"url": nc["url"], "available": nc["available"],
                                         "status": nc.get("status")}})
        except Exception as exc:
            self._json(503, {"status": "error", "error": str(exc)})

    def page_static(self, name: str):
        self._quiet = True
        ctype = STATIC_FILES.get(name)
        path = STATIC_DIR / name
        if not ctype or not path.is_file():
            return self._plain(404, "Not found")
        self._send(200, path.read_bytes(), ctype, {"Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff"})

    def page_login(self):
        username = (self.query.get("u") or "").strip()
        u = core.row(self.conn, "SELECT * FROM users WHERE username=?", (username,)) if username else None
        if not u:
            return self._redirect("/")
        if self.token:
            self.conn.execute("DELETE FROM sessions WHERE token=?", (self.token,))
        token = secrets.token_urlsafe(32)
        now_dt = datetime.now(timezone.utc)
        fmt = lambda d: d.isoformat(timespec="seconds").replace("+00:00", "Z")
        self.conn.execute("DELETE FROM sessions WHERE expires_at < ?", (core.now_utc(),))
        self.conn.execute(
            "INSERT INTO sessions(token, user_id, created_at, expires_at) VALUES (?,?,?,?)",
            (token, u["id"], fmt(now_dt), fmt(now_dt + timedelta(days=SESSION_DAYS))),
        )
        self.conn.commit()
        core.insert_audit(self.conn, u, "auth.demo_login", "user", u["id"], None, u.get("tenant_id"),
                          details={"username": username, "portal": u["portal"]}, ip=self.client_address[0])
        cookie = f"{SESSION_COOKIE}={token}; Path=/; Max-Age={SESSION_DAYS * 86400}; HttpOnly; SameSite=Lax"
        self._redirect("/app", msg=f"Вы вошли как {u['full_name']} · {views.ROLE_LABELS.get(u['role'], u['role'])}",
                       cookie=cookie)

    def page_logout(self):
        if self.token:
            self.conn.execute("DELETE FROM sessions WHERE token=?", (self.token,))
            self.conn.commit()
        self._redirect("/", cookie=f"{SESSION_COOKIE}=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax")

    # -------------------------------------------------------------- dashboards
    def page_dashboard(self):
        if not self._need_user():
            return
        html = pages.dashboard(self.conn, self.user, msg=self.query.get("msg"), err=self.query.get("err"))
        self._html(200, html)

    def page_apps(self):
        if not self._need_user():
            return
        if self.user["role"] == "auditor":
            return self._forbidden("Аудитор не имеет доступа к содержимому заявок — только к журналу аудита.")
        html = pages.apps_list(self.conn, self.user, self.query, msg=self.query.get("msg"), err=self.query.get("err"))
        self._html(200, html)

    def page_new_app(self):
        if not self._need_user():
            return
        if self.user["role"] != "customer":
            return self._forbidden("Создавать заявки могут только пользователи кабинета заказчика.")
        html = pages.new_app_page(self.conn, self.user, err=self.query.get("err"))
        self._html(200, html)

    def post_new_app(self):
        if not self._need_user():
            return
        if self.user["role"] != "customer":
            return self._forbidden("Создавать заявки могут только пользователи кабинета заказчика.")
        try:
            app = flows.create_application(self.conn, self.user, self.fields)
        except (ValueError, PermissionError) as exc:
            html = pages.new_app_page(self.conn, self.user, form=self.fields, err=str(exc))
            return self._html(200, html)
        self._app_redirect(app["id"], "documents",
                           msg=f"Черновик {app['public_number']} создан. Загрузите обязательные документы и подайте заявку.")

    def page_app(self, aid: str):
        if not self._need_user():
            return
        app = self._load_app(aid)
        if not app:
            return
        tab = self.query.get("tab") or "overview"
        if self.user["role"] == "support":
            core.insert_audit(self.conn, self.user, "support.grant.view", "application", app["id"], app["id"],
                              app["tenant_id"], details={"tab": tab, "grant_id": (core.active_grant(self.conn, self.user, app["id"]) or {}).get("id")},
                              ip=self.client_address[0])
        html = pages.app_detail(self.conn, self.user, app, tab, msg=self.query.get("msg"), err=self.query.get("err"))
        self._html(200, html)

    # ------------------------------------------------------- application POSTs
    def post_upload(self, aid: str):
        if not self._need_user():
            return
        app = self._load_app(aid)
        if not app:
            return
        perms = core.permissions_for(self.conn, self.user, app)
        if not perms["can_upload"]:
            return self._app_redirect(app["id"], "documents",
                                     err="Загрузка документов недоступна для вашей роли или статуса заявки")
        key = (self.fields.get("requirement_key") or "additional").strip()
        if key != "additional" and key not in core.REQ_BY_KEY:
            return self._app_redirect(app["id"], "documents", err="Неизвестный тип документа")
        f = self.files.get("file")
        if not f or not f[2]:
            return self._app_redirect(app["id"], "documents", err="Выберите файл для загрузки")
        filename, mime, content = f
        try:
            doc, ver = flows.upload_document(self.conn, app, self.user, key, filename, mime, content)
        except (ValueError, PermissionError) as exc:
            return self._app_redirect(app["id"], "documents", err=str(exc))
        self._app_redirect(app["id"], "documents",
                           msg=f"Документ «{doc['title']}» сохранён: версия v{ver['version_no']}, SHA-256 {ver['sha256'][:12]}…")

    def post_submit(self, aid: str):
        if not self._need_user():
            return
        app = self._load_app(aid)
        if not app:
            return
        perms = core.permissions_for(self.conn, self.user, app)
        if not perms["can_submit"]:
            return self._app_redirect(app["id"], err="Подать заявку может заказчик в статусе черновика или доработки")
        try:
            app2 = flows.submit_application(self.conn, app, self.user)
        except (ValueError, PermissionError) as exc:
            return self._app_redirect(app["id"], err=str(exc))
        self._app_redirect(app["id"], msg=f"Заявка {app2['public_number']} подана на проверку комплектности")

    def post_completeness(self, aid: str):
        if not self._need_user():
            return
        app = self._load_app(aid)
        if not app:
            return
        decision = self.fields.get("decision") or ""
        comment = self.fields.get("comment") or ""
        try:
            flows.completeness_decision(self.conn, app, self.user, decision, comment)
        except (ValueError, PermissionError) as exc:
            return self._app_redirect(app["id"], err=str(exc))
        msg = {
            "accept": "Комплектность принята: договор сформирован и направлен заказчику на подписание",
            "rework": "Заявка возвращена заказчику на доработку",
            "reject": "Заявка отклонена",
        }.get(decision, "Решение применено")
        self._app_redirect(app["id"], msg=msg)

    def post_team(self, aid: str):
        if not self._need_user():
            return
        app = self._load_app(aid)
        if not app:
            return
        if self.user["role"] not in {"team_lead", "tenant_admin"} or self.user.get("tenant_id") != app["tenant_id"]:
            return self._app_redirect(app["id"], err="Добавлять участников группы может руководитель или администратор экспертной организации")
        if app["status"] != "IN_PROGRESS":
            return self._app_redirect(app["id"], err="Состав группы можно менять только для заявки в работе")
        try:
            uid = int(self.fields.get("user_id") or 0)
        except ValueError:
            uid = 0
        member = core.get_user(self.conn, uid) if uid else None
        if not member or member.get("tenant_id") != app["tenant_id"] or member["role"] not in {"expert", "team_lead"}:
            return self._app_redirect(app["id"], err="Выберите эксперта вашей организации")
        if core.is_team_member(self.conn, uid, app["id"]):
            return self._app_redirect(app["id"], msg="Этот сотрудник уже входит в экспертную группу")
        member_role = self.fields.get("member_role") or ("leader" if member["role"] == "team_lead" else "expert")
        if member_role not in {"leader", "expert"}:
            member_role = "expert"
        if member_role == "leader":
            self.conn.execute("UPDATE team_members SET member_role='expert' WHERE application_id=? AND member_role='leader'",
                              (app["id"],))
        flows.add_team_member(self.conn, app["id"], uid, member_role)
        core.insert_audit(self.conn, self.user, "team.member.add", "application", app["id"], app["id"],
                          app["tenant_id"], details={"user_id": uid, "member_role": member_role},
                          ip=self.client_address[0])
        self.conn.commit()
        self._app_redirect(app["id"], msg=f"{member['full_name']} добавлен(а) в экспертную группу")

    def post_remark_add(self, aid: str):
        if not self._need_user():
            return
        app = self._load_app(aid)
        if not app:
            return
        try:
            flows.add_remark(self.conn, app, self.user, self.fields)
        except (ValueError, PermissionError) as exc:
            return self._app_redirect(app["id"], "remarks", err=str(exc))
        self._app_redirect(app["id"], "remarks", msg="Замечание добавлено и отправлено заказчику")

    def post_remark_respond(self, aid: str, rid: str):
        if not self._need_user():
            return
        app = self._load_app(aid)
        if not app:
            return
        remark = core.row(self.conn, "SELECT * FROM remarks WHERE id=? AND application_id=?", (int(rid), app["id"]))
        if not remark:
            return self._not_found("Замечание не найдено.")
        try:
            flows.respond_remark(self.conn, app, self.user, remark, self.fields.get("comment") or "",
                                 file=self._file("file"))
        except (ValueError, PermissionError) as exc:
            return self._app_redirect(app["id"], "remarks", err=str(exc))
        self._app_redirect(app["id"], "remarks", msg="Ответ на замечание отправлен эксперту")

    def post_remark_decide(self, aid: str, rid: str):
        if not self._need_user():
            return
        app = self._load_app(aid)
        if not app:
            return
        remark = core.row(self.conn, "SELECT * FROM remarks WHERE id=? AND application_id=?", (int(rid), app["id"]))
        if not remark:
            return self._not_found("Замечание не найдено.")
        decision = self.fields.get("decision") or ""
        try:
            flows.decide_remark(self.conn, app, self.user, remark, decision, self.fields.get("comment") or "")
        except (ValueError, PermissionError) as exc:
            return self._app_redirect(app["id"], "remarks", err=str(exc))
        msg = "Ответ принят, замечание закрыто" if decision == "accept" else "Ответ отклонён, замечание возвращено в работу"
        self._app_redirect(app["id"], "remarks", msg=msg)

    def post_conclusion(self, aid: str):
        if not self._need_user():
            return
        app = self._load_app(aid)
        if not app:
            return
        try:
            flows.generate_conclusion(self.conn, app, self.user)
        except (ValueError, PermissionError) as exc:
            return self._app_redirect(app["id"], err=str(exc))
        self._app_redirect(app["id"], msg="Заключение сформировано и передано на подписание руководителю группы")

    def post_complete(self, aid: str):
        if not self._need_user():
            return
        app = self._load_app(aid)
        if not app:
            return
        try:
            act = flows.complete_work(self.conn, app, self.user)
        except (ValueError, PermissionError) as exc:
            return self._app_redirect(app["id"], "contract", err=str(exc))
        self._app_redirect(app["id"], "contract",
                           msg=f"Работы завершены: сформирован АВР № {act['number']}, требуется подпись подписанта исполнителя")

    def post_withdraw_act(self, aid: str):
        if not self._need_user():
            return
        app = self._load_app(aid)
        if not app:
            return
        try:
            flows.withdraw_act(self.conn, app, self.user, self.fields.get("reason") or "")
        except (ValueError, PermissionError) as exc:
            return self._app_redirect(app["id"], err=str(exc))
        self._app_redirect(app["id"], msg="АВР отозван, заявка возвращена в работу")

    def post_cancel(self, aid: str):
        if not self._need_user():
            return
        app = self._load_app(aid)
        if not app:
            return
        try:
            flows.cancel_application(self.conn, app, self.user, self.fields.get("reason") or "")
        except (ValueError, PermissionError) as exc:
            return self._app_redirect(app["id"], err=str(exc))
        self._app_redirect(app["id"], msg="Заявка отменена")

    def post_chat(self, aid: str):
        if not self._need_user():
            return
        app = self._load_app(aid)
        if not app:
            return
        perms = core.permissions_for(self.conn, self.user, app)
        if not perms["can_chat"]:
            return self._app_redirect(app["id"], "chat", err="Чат недоступен для вашей роли или статуса заявки")
        try:
            flows.post_chat_message(self.conn, app, self.user, self.fields.get("body") or "", file=self._file("file"))
        except (ValueError, PermissionError) as exc:
            return self._app_redirect(app["id"], "chat", err=str(exc))
        self._app_redirect(app["id"], "chat")

    # ----------------------------------------------------------------- signing
    def page_signing(self):
        if not self._need_user():
            return
        html = pages.signing_queue_page(self.conn, self.user, msg=self.query.get("msg"), err=self.query.get("err"))
        self._html(200, html)

    # ------------------------------------------------------------ verify (NCANode)
    def page_verify(self):
        if not self._need_user():
            return
        form = {"cms": "", "data": "", "data_b64": False, "ocsp": True, "crl": True}
        sig_id = (self.query.get("sig") or "").strip()
        if sig_id.isdigit():
            sig = core.row(self.conn, "SELECT * FROM signatures WHERE id=?", (int(sig_id),))
            if sig and (sig["signer_user_id"] == self.user["id"] or self.user["role"] == "operator_admin"):
                try:
                    det = json.loads(sig.get("verification_details") or "{}")
                except Exception:
                    det = {}
                if sig.get("method") == "ncanode" and sig.get("signature_value"):
                    form["cms"] = sig["signature_value"]
                    form["data"] = det.get("intent") or ""
        html = pages.verify_page(self.conn, self.user, form=form, msg=self.query.get("msg"),
                                 err=self.query.get("err"))
        self._html(200, html)

    def post_verify(self):
        if not self._need_user():
            return
        cms = self.fields.get("cms") or ""
        data_raw = self.fields.get("data") or ""
        data_b64 = self.fields.get("data_b64") == "1"
        ocsp = self.fields.get("ocsp") == "1"
        crl = self.fields.get("crl") == "1"
        form = {"cms": cms.strip(), "data": data_raw, "data_b64": data_b64, "ocsp": ocsp, "crl": crl}
        data_param = None
        if data_raw.strip():
            if data_b64:
                data_param = data_raw.strip()
            else:
                data_param = base64.b64encode(data_raw.encode("utf-8")).decode("ascii")
        checks = [name for name, on in (("OCSP", ocsp), ("CRL", crl)) if on]
        try:
            report = flows.verify_signature(self.conn, self.user, cms, data_param, checks)
        except ValueError as exc:
            html = pages.verify_page(self.conn, self.user, form=form, err=str(exc))
            return self._html(200, html)
        html = pages.verify_page(self.conn, self.user, form=form, result=report, checks=checks)
        self._html(200, html)

    def page_ncanode_ca(self):
        """Публичный тестовый корневой сертификат стенда (не секрет; нужен NCANode для доверия демо-ключу)."""
        self._quiet = True
        path = ncanode.demo_ca_path()
        if not path.is_file():
            return self._plain(404, "Not found")
        self._send(200, path.read_bytes(), "application/x-x509-ca-cert", {
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": _content_disposition("ncis-kve-demo-ca.crt", False),
            "Cache-Control": "public, max-age=3600",
        })

    def _load_request_for_sign(self, aid: str, rid: str):
        app = self._load_app(aid)
        if not app:
            return None, None
        req = core.row(self.conn, "SELECT * FROM signature_requests WHERE id=? AND application_id=?", (int(rid), app["id"]))
        if not req:
            self._not_found("Запрос на подпись не найден.")
            return None, None
        if req["signer_user_id"] != self.user["id"]:
            self._forbidden("Подписать или отклонить документ может только назначенный подписант.")
            return None, None
        return app, req

    def page_sign(self, aid: str, rid: str):
        if not self._need_user():
            return
        app, req = self._load_request_for_sign(aid, rid)
        if not app:
            return
        if req["status"] != "pending":
            return self._app_redirect(app["id"], "contract", err="Запрос на подпись уже обработан.")
        if req.get("expires_at") and req["expires_at"] < core.now_utc():
            return self._app_redirect(app["id"], "contract",
                                      err="Срок подписания истёк — запросите перегенерацию документа.")
        if not core.request_unlocked(self.conn, req):
            return self._app_redirect(app["id"], "contract",
                                      err="Этап подписания заблокирован: сначала подписываются документы предыдущего этапа.")
        doc = core.row(self.conn, "SELECT * FROM documents WHERE id=?", (req["document_id"],))
        dv = core.row(
            self.conn,
            """SELECT id, document_id, version_no, file_name, mime_type, size_bytes, sha256, created_at,
                      uploaded_by, source FROM document_versions WHERE id=?""",
            (req["document_version_id"],),
        )
        if not dv:
            return self._not_found("Версия документа не найдена.")
        req["version_no"] = dv["version_no"]
        req["sha256"] = dv["sha256"]
        req["file_name"] = dv["file_name"]
        html = pages.sign_page(self.conn, self.user, app, req, doc, dv, msg=self.query.get("msg"),
                               err=self.query.get("err"))
        self._html(200, html)

    def post_sign(self, aid: str, rid: str):
        if not self._need_user():
            return
        app, req = self._load_request_for_sign(aid, rid)
        if not app:
            return
        method = self.fields.get("method") or "ncalayer"
        if method not in {"ncalayer", "egov_mobile", "ncanode"}:
            method = "ncalayer"
        try:
            flows.sign_request(self.conn, self.user, req, method=method)
        except (ValueError, PermissionError) as exc:
            return self._app_redirect(app["id"], "contract", err=str(exc))
        if method == "ncanode":
            msg = ("Документ подписан. CMS-подпись сформирована и проверена сервисом NCANode "
                   "(подпись, цепочка сертификатов, срок действия).")
        else:
            msg = "Документ подписан. Подпись сохранена, при необходимости открыт следующий этап."
        self._app_redirect(app["id"], "contract", msg=msg)

    def post_decline(self, aid: str, rid: str):
        if not self._need_user():
            return
        app, req = self._load_request_for_sign(aid, rid)
        if not app:
            return
        try:
            flows.decline_request(self.conn, self.user, req, self.fields.get("reason") or "")
        except (ValueError, PermissionError) as exc:
            return self._app_redirect(app["id"], "contract", err=str(exc))
        self._app_redirect(app["id"], msg="Подписание отклонено.")

    # -------------------------------------------------------- search & notices
    def page_search(self):
        if not self._need_user():
            return
        html = pages.search_page(self.conn, self.user, self.query)
        self._html(200, html)

    def page_notifications(self):
        if not self._need_user():
            return
        html = pages.notifications_page(self.conn, self.user, msg=self.query.get("msg"), err=self.query.get("err"))
        self._html(200, html)

    def post_notifications_read(self):
        if not self._need_user():
            return
        self.conn.execute("UPDATE notifications SET read=1 WHERE user_id=? AND read=0", (self.user["id"],))
        self.conn.commit()
        self._redirect("/notifications", msg="Все уведомления отмечены прочитанными")

    # ----------------------------------------------------------------- support
    def page_support(self):
        if not self._need_user():
            return
        if self.user["role"] == "auditor":
            return self._forbidden("Аудитор не имеет доступа к обращениям техподдержки.")
        html = pages.support_list(self.conn, self.user, self.query, msg=self.query.get("msg"), err=self.query.get("err"))
        self._html(200, html)

    def page_support_new(self):
        if not self._need_user():
            return
        if self.user["role"] == "auditor":
            return self._forbidden("Аудитор не имеет доступа к обращениям техподдержки.")
        html = pages.support_new(self.conn, self.user, err=self.query.get("err"))
        self._html(200, html)

    def post_support_new(self):
        if not self._need_user():
            return
        if self.user["role"] == "auditor":
            return self._forbidden("Аудитор не имеет доступа к обращениям техподдержки.")
        try:
            tid = flows.create_ticket(self.conn, self.user, self.fields)
        except (ValueError, PermissionError) as exc:
            html = pages.support_new(self.conn, self.user, form=self.fields, err=str(exc))
            return self._html(200, html)
        self._redirect(f"/support/{tid}", msg="Обращение создано и передано в техподдержку")

    def page_ticket(self, tid: str):
        if not self._need_user():
            return
        ticket = self._ticket_for_action(tid)
        if not ticket:
            return
        html = pages.ticket_page(self.conn, self.user, ticket, msg=self.query.get("msg"), err=self.query.get("err"))
        self._html(200, html)

    def post_ticket_message(self, tid: str):
        if not self._need_user():
            return
        ticket = self._ticket_for_action(tid)
        if not ticket:
            return
        internal = _is_staff(self.user) and str(self.fields.get("internal") or "") in {"1", "true", "on"}
        try:
            flows.post_ticket_message(self.conn, ticket, self.user, self.fields.get("body") or "", internal=internal,
                                      file=self._file("file"))
        except (ValueError, PermissionError) as exc:
            return self._redirect(f"/support/{ticket['id']}", err=str(exc))
        self._redirect(f"/support/{ticket['id']}", msg="Внутренняя заметка добавлена" if internal else "Сообщение отправлено")

    def post_ticket_status(self, tid: str):
        if not self._need_user():
            return
        ticket = self._ticket_for_action(tid)
        if not ticket:
            return
        if not _is_staff(self.user):
            return self._forbidden("Менять статус тикета может только техподдержка.")
        try:
            flows.set_ticket_status(self.conn, ticket, self.user, self.fields.get("status") or "")
        except (ValueError, PermissionError) as exc:
            return self._redirect(f"/support/{ticket['id']}", err=str(exc))
        self._redirect(f"/support/{ticket['id']}", msg="Статус тикета изменён")

    def post_ticket_grant(self, tid: str):
        if not self._need_user():
            return
        ticket = self._ticket_for_action(tid)
        if not ticket:
            return
        try:
            hours = int(self.fields.get("hours") or 72)
        except ValueError:
            hours = 72
        try:
            flows.request_grant(self.conn, ticket, self.user, self.fields.get("reason") or "", hours)
        except (ValueError, PermissionError) as exc:
            return self._redirect(f"/support/{ticket['id']}", err=str(exc))
        self._redirect(f"/support/{ticket['id']}", msg="Запрос доступа отправлен владельцу данных")

    def _grant_ticket(self, gid: str):
        grant = core.row(self.conn, "SELECT * FROM access_grants WHERE id=?", (int(gid),))
        if not grant:
            self._not_found("Запрос доступа не найден.")
            return None, None
        ticket = self._ticket_for_action(grant["ticket_id"])
        if not ticket:
            return None, None
        return grant, ticket

    def post_grant_decide(self, gid: str):
        if not self._need_user():
            return
        grant, ticket = self._grant_ticket(gid)
        if not grant:
            return
        decision = self.fields.get("decision") or ""
        try:
            flows.decide_grant(self.conn, grant, self.user, decision)
        except (ValueError, PermissionError) as exc:
            return self._redirect(f"/support/{ticket['id']}", err=str(exc))
        msg = "Доступ предоставлен техподдержке" if decision == "approve" else "Запрос доступа отклонён"
        self._redirect(f"/support/{ticket['id']}", msg=msg)

    def post_grant_revoke(self, gid: str):
        if not self._need_user():
            return
        grant, ticket = self._grant_ticket(gid)
        if not grant:
            return
        was_active = grant["status"] == "active"
        try:
            flows.revoke_grant(self.conn, grant, self.user)
        except (ValueError, PermissionError) as exc:
            return self._redirect(f"/support/{ticket['id']}", err=str(exc))
        self._redirect(f"/support/{ticket['id']}",
                       msg="Доступ техподдержки отозван" if was_active else "Запрос доступа отменён")

    # ------------------------------------------------- audit / integration / tenants
    def _require_audit(self) -> bool:
        if not self._need_user():
            return False
        if self.user["role"] not in AUDIT_ROLES:
            self._forbidden("Журнал аудита доступен администратору оператора и аудитору.")
            return False
        return True

    def _require_operator(self) -> bool:
        if not self._need_user():
            return False
        if self.user["role"] != "operator_admin":
            self._forbidden("Раздел доступен только администратору оператора.")
            return False
        return True

    def page_audit(self):
        if not self._require_audit():
            return
        html = pages.audit_page(self.conn, self.user, self.query, msg=self.query.get("msg"), err=self.query.get("err"))
        self._html(200, html)

    def page_audit_export(self):
        if not self._require_audit():
            return
        filters = {k: self.query[k] for k in ("action", "outcome", "q", "date_from", "date_to") if self.query.get(k)}
        events = pages.audit_events(self.conn, self.query, limit=None)
        core.insert_audit(self.conn, self.user, "audit.export", "audit_log", None, None, None,
                          details={"count": len(events), "filters": filters}, ip=self.client_address[0])
        payload = {
            "exported_at": core.now_utc(),
            "exported_by": {"id": self.user["id"], "full_name": self.user["full_name"], "role": self.user["role"]},
            "filters": filters,
            "count": len(events),
            "events": events,
        }
        data = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        fname = "ncis-kve-audit-" + datetime.now(views.TZ).strftime("%Y%m%d-%H%M%S") + ".json"
        self._send(200, data, "application/json; charset=utf-8", {
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": _content_disposition(fname, False),
            "Cache-Control": "no-store",
        })

    def page_integration(self):
        if not self._require_operator():
            return
        html = pages.integration_page(self.conn, self.user, msg=self.query.get("msg"), err=self.query.get("err"))
        self._html(200, html)

    def post_integration_retry(self, eid: str):
        if not self._require_operator():
            return
        event = core.row(self.conn, "SELECT * FROM outbox_events WHERE id=?", (int(eid),))
        if not event:
            return self._not_found("Событие outbox не найдено.")
        try:
            flows.retry_event(self.conn, event, self.user)
        except (ValueError, PermissionError) as exc:
            return self._redirect("/integration", err=str(exc))
        self._redirect("/integration", msg=f"Событие #{event['id']} отправлено повторно, связанные ошибки закрыты")

    def post_integration_resolve(self, eid: str):
        if not self._require_operator():
            return
        err_row = core.row(self.conn, "SELECT * FROM integration_errors WHERE id=?", (int(eid),))
        if not err_row:
            return self._not_found("Ошибка интеграции не найдена.")
        try:
            flows.resolve_error(self.conn, err_row, self.user, self.fields.get("note") or "Урегулировано вручную")
        except (ValueError, PermissionError) as exc:
            return self._redirect("/integration", err=str(exc))
        self._redirect("/integration", msg="Ошибка интеграции урегулирована")

    def post_ncanode_check(self):
        if not self._require_operator():
            return
        h = flows.check_ncanode(self.conn, self.user)
        if h["available"]:
            return self._redirect("/integration", msg=f"NCANode доступен: {h['url']} · {h.get('latency_ms')} мс · статус {h.get('status')}")
        return self._redirect("/integration", err=f"NCANode недоступен: {h.get('error') or h['url']}")

    def page_tenants(self):
        if not self._require_operator():
            return
        html = pages.tenants_page(self.conn, self.user, msg=self.query.get("msg"), err=self.query.get("err"))
        self._html(200, html)

    # ------------------------------------------------------------------- files
    def page_doc(self, vid: str):
        if not self.user:
            return self._not_found("Документ недоступен.")
        ver = core.row(self.conn, "SELECT * FROM document_versions WHERE id=?", (int(vid),))
        if not ver:
            return self._not_found("Документ не найден.")
        doc = core.row(self.conn, "SELECT * FROM documents WHERE id=?", (ver["document_id"],))
        app = core.get_app(self.conn, doc["application_id"]) if doc else None
        if not app or not core.can_view_app(self.conn, self.user, app):
            return self._not_found("Документ не найден или у вас нет доступа к нему.")
        if self.user["role"] == "support":
            core.insert_audit(self.conn, self.user, "support.grant.document.view", "document_version", ver["id"],
                              app["id"], app["tenant_id"],
                              details={"document_id": doc["id"], "version": ver["version_no"]},
                              ip=self.client_address[0])
        self._send_doc(ver["file_name"] or "document.html", ver["mime_type"] or "application/octet-stream",
                       ver["content"] or b"")

    def page_message_file(self, mid: str):
        if not self.user:
            return self._not_found()
        msg = core.row(self.conn, "SELECT * FROM messages WHERE id=?", (int(mid),))
        if not msg or not msg.get("file_content"):
            return self._not_found("Файл не найден.")
        app = core.get_app(self.conn, msg["application_id"])
        if not app or not core.can_view_app(self.conn, self.user, app):
            return self._not_found("Файл не найден или у вас нет доступа к нему.")
        if self.user["role"] == "support":
            return self._not_found("Файл не найден или у вас нет доступа к нему.")
        self._send_media(msg["file_name"] or "file.bin", msg.get("file_mime") or "application/octet-stream",
                         msg["file_content"])

    def page_ticket_file(self, mid: str):
        if not self.user:
            return self._not_found()
        msg = core.row(
            self.conn,
            """SELECT tm.*, t.created_by_user_id FROM ticket_messages tm JOIN tickets t ON t.id=tm.ticket_id
               WHERE tm.id=?""",
            (int(mid),),
        )
        if not msg or not msg.get("file_content"):
            return self._not_found("Файл не найден.")
        staff = _is_staff(self.user)
        if msg["visibility"] == "internal_support" and not staff:
            return self._not_found("Файл не найден или у вас нет доступа к нему.")
        if not (staff or msg["created_by_user_id"] == self.user["id"]):
            return self._not_found("Файл не найден или у вас нет доступа к нему.")
        self._send_media(msg["file_name"] or "file.bin", msg.get("file_mime") or "application/octet-stream",
                         msg["file_content"])


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="NCIS-KVE demo server (stdlib only)")
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--no-seed", action="store_true", help="do not create demo data in an empty database")
    parser.add_argument("--reset", action="store_true", help="delete the SQLite demo database before start")
    args = parser.parse_args(argv)

    if args.reset:
        for suffix in ("", "-wal", "-shm"):
            p = Path(str(core.DB_PATH) + suffix)
            if p.exists():
                p.unlink()
    core.init_db()
    seeded = False
    if not args.no_seed:
        seeded = seed.seed_if_empty()

    class Server(ThreadingHTTPServer):
        daemon_threads = True
        allow_reuse_address = True

    try:
        httpd = Server((args.host, args.port), AppHandler)
    except OSError as exc:
        print(f"Cannot bind {args.host}:{args.port}: {exc}", file=sys.stderr)
        return 1

    shown_host = "127.0.0.1" if args.host in {"0.0.0.0", "::", ""} else args.host
    print("NCIS-KVE demo stand is running", flush=True)
    print(f"  URL:  http://{shown_host}:{args.port}/", flush=True)
    print(f"  DB:   {core.DB_PATH} ({'demo data created' if seeded else 'existing data'})", flush=True)
    print("  Stop: Ctrl+C", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping NCIS-KVE demo...", flush=True)
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
