"""Business flows of the demo: lifecycle, signing, remarks, chat, support."""
from __future__ import annotations

import hashlib
import html
import json
import uuid
from datetime import datetime, timedelta, timezone

import core
import ncanode
from views import fmt_date, money as money_ui

TZ = timezone(timedelta(hours=5))


def _now() -> str:
    return core.now_utc()


def _plus(hours: int = 0, days: int = 0, minutes: int = 0) -> str:
    dt = datetime.now(timezone.utc) + timedelta(hours=hours, days=days, minutes=minutes)
    return dt.isoformat(timespec="seconds").replace("+00:00", "Z")


def _e(value) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def notify_role(conn, role: str, title: str, body: str, entity_type: str | None = None,
                entity_id: int | None = None, tenant_id: int | None = None) -> None:
    if tenant_id is not None:
        users = core.rows(conn, "SELECT id FROM users WHERE role=? AND tenant_id=?", (role, tenant_id))
    else:
        users = core.rows(conn, "SELECT id FROM users WHERE role=?", (role,))
    for u in users:
        core.notify(conn, u["id"], title, body, entity_type, entity_id)


def set_status(conn, app_id: int, to_status: str, actor: dict | None, comment: str = "") -> dict:
    app = core.get_app(conn, app_id)
    frm = app["status"]
    now = _now()
    conn.execute("UPDATE applications SET status=?, updated_at=? WHERE id=?", (to_status, now, app_id))
    core.add_history(conn, app_id, frm, to_status, actor, comment)
    return core.get_app(conn, app_id)


# ---------------------------------------------------------------------------
# Applications and documents
# ---------------------------------------------------------------------------

def create_application(conn, user: dict, data: dict) -> dict:
    tenant = core.row(conn, "SELECT * FROM tenants WHERE id=?", (int(data.get("tenant_id") or 0),))
    if not tenant:
        raise ValueError("Выберите экспертную организацию")
    title = (data.get("title") or "").strip()
    if len(title) < 3:
        raise ValueError("Укажите название заявки (не менее 3 символов)")
    object_name = (data.get("object_name") or "").strip() or title
    number = core.next_number(conn, "application")
    now = _now()
    try:
        amount = float(str(data.get("amount") or "0").replace(" ", "").replace(",", "."))
    except ValueError:
        amount = 0.0
    cur = conn.execute(
        """INSERT INTO applications(public_number, tenant_id, customer_user_id, customer_org_id,
           expertise_type, region_code, title, object_name, object_address, description, status, amount,
           currency, priority, deadline_at, created_at, updated_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (number, tenant["id"], user["id"], user.get("customer_org_id"),
         data.get("expertise_type") or "construct", data.get("region_code") or "AST",
         title, object_name, (data.get("object_address") or "").strip(),
         (data.get("description") or "").strip(), "DRAFT", amount, "KZT", "normal",
         _plus(days=30), now, now),
    )
    app_id = cur.lastrowid
    core.add_history(conn, app_id, None, "DRAFT", user, "Черновик создан, номер присвоен")
    core.insert_audit(conn, user, "application.create", "application", app_id, app_id, tenant["id"],
                      details={"number": number, "tenant_id": tenant["id"]})
    conn.commit()
    return core.get_app(conn, app_id)


def upload_document(conn, app: dict, user: dict, requirement_key: str, file_name: str,
                    mime: str, content: bytes) -> tuple[dict, dict]:
    if not content:
        raise ValueError("Файл пустой")
    if len(content) > 15 * 1024 * 1024:
        raise ValueError("Файл больше 15 МБ")
    requirement_key = requirement_key or "additional"
    filename = (file_name or "document.bin").replace("/", "_").replace("\\", "_")
    doc, ver = core.create_uploaded_doc(
        conn, app, user, requirement_key, filename, mime or "application/octet-stream", content
    )
    code = "document.version.upload" if int(ver["version_no"]) > 1 else "document.upload"
    core.insert_audit(conn, user, code, "document", doc["id"], app["id"], app["tenant_id"],
                      details={"version": ver["version_no"], "sha256": ver["sha256"], "file": filename})
    conn.commit()
    return doc, ver


def add_version_for_doc(conn, app: dict, user: dict, doc: dict, file_name: str, mime: str,
                        content: bytes) -> dict:
    ver_no = int(core.scalar(conn, "SELECT COALESCE(MAX(version_no),0)+1 FROM document_versions WHERE document_id=?",
                             (doc["id"],)))
    digest = core.sha256_bytes(content)
    now = _now()
    cur = conn.execute(
        """INSERT INTO document_versions(document_id, version_no, file_name, mime_type, size_bytes, sha256,
           content, uploaded_by, source, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)""",
        (doc["id"], ver_no, file_name, mime or "application/octet-stream", len(content), digest, content,
         user["id"], "web", now),
    )
    vid = cur.lastrowid
    conn.execute("UPDATE documents SET current_version_id=? WHERE id=?", (vid, doc["id"]))
    ver = dict(conn.execute("SELECT * FROM document_versions WHERE id=?", (vid,)).fetchone())
    ver.pop("content", None)
    core.insert_audit(conn, user, "document.version.upload", "document", doc["id"], app["id"], app["tenant_id"],
                      details={"version": ver_no, "sha256": digest, "file": file_name})
    return ver


def submit_application(conn, app: dict, user: dict) -> dict:
    app = core.get_app(conn, app["id"])
    if app["status"] not in {"DRAFT", "COMPLETENESS_REWORK"}:
        raise ValueError("Подать можно только черновик или заявку на доработке")
    chk = core.checklist(conn, app)
    missing = [c["title"] for c in chk if c["required"] and c["status"] == "missing"]
    if missing:
        raise ValueError("Не приложены обязательные документы: " + "; ".join(missing))
    now = _now()
    conn.execute(
        "UPDATE applications SET status='SUBMITTED', submitted_at=COALESCE(submitted_at, ?), updated_at=? WHERE id=?",
        (now, now, app["id"]),
    )
    core.add_history(conn, app["id"], app["status"], "SUBMITTED", user,
                     "Заявка подана на проверку комплектности")
    core.insert_audit(conn, user, "application.submit", "application", app["id"], app["id"], app["tenant_id"])
    app = core.get_app(conn, app["id"])
    notify_role(conn, "team_lead", f"Новая заявка {app['public_number']}",
                "Заявка поступила на проверку комплектности", "application", app["id"], app["tenant_id"])
    notify_role(conn, "tenant_admin", f"Новая заявка {app['public_number']}",
                "Заявка поступила на проверку комплектности", "application", app["id"], app["tenant_id"])
    core.enqueue_event(conn, app, "application.submitted", {"number": app["public_number"], "status": "SUBMITTED"})
    conn.commit()
    return app


def add_team_member(conn, app_id: int, user_id: int, member_role: str) -> None:
    exists = core.scalar(conn, "SELECT 1 FROM team_members WHERE application_id=? AND user_id=?",
                         (app_id, user_id))
    if exists:
        return
    conn.execute("INSERT INTO team_members(application_id, user_id, member_role, added_at) VALUES (?,?,?,?)",
                 (app_id, user_id, member_role, _now()))


def assign_default_team(conn, app: dict, actor: dict) -> None:
    if core.scalar(conn, "SELECT COUNT(*) FROM team_members WHERE application_id=?", (app["id"],)):
        return
    users_ = core.rows(
        conn,
        """SELECT * FROM users WHERE tenant_id=? AND role IN ('team_lead','expert')
           ORDER BY CASE role WHEN 'team_lead' THEN 0 ELSE 1 END, id""",
        (app["tenant_id"],),
    )
    lead = next((u for u in users_ if u["role"] == "team_lead"), None)
    experts = [u for u in users_ if u["role"] == "expert"][:2]
    if lead:
        add_team_member(conn, app["id"], lead["id"], "leader")
    for e in experts:
        add_team_member(conn, app["id"], e["id"], "expert")
    core.insert_audit(conn, actor, "team.auto_assign", "application", app["id"], app["id"], app["tenant_id"],
                      details={"leader": lead["id"] if lead else None, "experts": [e["id"] for e in experts]})


# ---------------------------------------------------------------------------
# Generated documents (HTML demo versions)
# ---------------------------------------------------------------------------

def _doc_html(title: str, inner: str) -> str:
    return f"""<!doctype html><html lang="ru"><head><meta charset="utf-8"><title>{_e(title)}</title>
<style>
body{{font-family:Georgia,'Times New Roman',serif;color:#1f2937;margin:0;background:#eef1f5}}
.page{{max-width:760px;margin:24px auto;background:#fff;padding:52px 60px;box-shadow:0 2px 12px rgba(15,23,42,.12)}}
h1{{font-size:21px;text-align:center;margin:0 0 6px}} h2{{font-size:15px;margin:24px 0 8px}}
.meta{{text-align:center;color:#6b7280;font-size:13px;margin-bottom:24px}}
p{{line-height:1.55;margin:8px 0;font-size:14px}}
table{{width:100%;border-collapse:collapse;margin:12px 0;font-size:13.5px}}
td,th{{border:1px solid #cbd5e1;padding:8px 10px;text-align:left;vertical-align:top}}
th{{background:#f1f5f9}}
.sign{{display:flex;gap:36px;margin-top:38px}} .sign div{{flex:1;border-top:1px solid #94a3b8;padding-top:8px;font-size:13px}}
.note{{margin-top:30px;font-size:11.5px;color:#6b7280;border-top:1px dashed #cbd5e1;padding-top:10px}}
</style></head><body><div class="page">{inner}
<p class="note">Демо-документ, сформированный автоматически системой НЦИС-КВЭ. Не является юридическим документом.</p>
</div></body></html>"""


def contract_html(app: dict, contract: dict) -> str:
    customer = app.get("customer_org_name") or app.get("customer_name") or "—"
    customer_rep = app.get("customer_director") or app.get("customer_name") or "—"
    executor = app.get("tenant_name") or "—"
    inner = f"""
<h1>ДОГОВОР № {_e(contract['number'])}</h1>
<div class="meta">на проведение комплексной вневедомственной экспертизы · г. {_e(app.get('tenant_city') or 'Алматы')} · {_e(fmt_date(contract['created_at']))}</div>
<p><b>{_e(executor)}</b>, именуемое в дальнейшем «Исполнитель», в лице подписанта {_e(app.get('tenant_signer') or '—')},
с одной стороны, и <b>{_e(customer)}</b>, именуемое в дальнейшем «Заказчик», в лице {_e(customer_rep)},
с другой стороны, заключили настоящий Договор о нижеследующем.</p>
<h2>1. Предмет договора</h2>
<p>Исполнитель обязуется провести комплексную вневедомственную экспертизу по заявке
<b>№ {_e(app['public_number'])}</b> в отношении объекта: <b>{_e(app['title'])}</b>,
расположенного по адресу: {_e(app.get('object_address') or '—')}.</p>
<h2>2. Стоимость и сроки</h2>
<table>
<tr><th>Стоимость работ</th><td>{_e(money_ui(contract['amount']))}</td></tr>
<tr><th>Срок выполнения работ</th><td>с {_e(fmt_date(contract['starts_at']))} по {_e(fmt_date(contract['ends_at']))}</td></tr>
<tr><th>Валюта</th><td>Казахстанский тенге (KZT)</td></tr>
</table>
<h2>3. Порядок подписания</h2>
<p>Договор подписывается электронной цифровой подписью: этап 1 — Заказчик, этап 2 — Исполнитель.
Документ считается заключённым с момента подписания обоими этапами.</p>
<h2>4. Прочие условия</h2>
<p>Стороны признают юридическую силу электронных документов и подписей. Результатом работ является
заключение экспертизы; завершение работ оформляется актом выполненных работ (АВР).</p>
<div class="sign"><div>Заказчик: {_e(customer)}<br>{_e(customer_rep)}</div>
<div>Исполнитель: {_e(executor)}<br>{_e(app.get('tenant_signer') or '—')}</div></div>
"""
    return _doc_html(f"Договор {contract['number']}", inner)


def appendix_html(app: dict, contract: dict) -> str:
    exp = next((e["name"] for e in core.EXPERTISE if e["code"] == app.get("expertise_type")), app.get("expertise_type"))
    inner = f"""
<h1>ПРИЛОЖЕНИЕ № 1</h1>
<div class="meta">к договору № {_e(contract['number'])} от {_e(fmt_date(contract['created_at']))}</div>
<h2>Перечень работ и состав экспертизы</h2>
<table>
<tr><th>№</th><th>Раздел экспертизы</th><th>Результат</th></tr>
<tr><td>1</td><td>{_e(exp or '—')}</td><td>Заключение экспертизы</td></tr>
<tr><td>2</td><td>Проверка комплектности и соответствия проектной документации</td><td>Раздел заключения</td></tr>
<tr><td>3</td><td>Обработка замечаний и версий документов</td><td>Закрытые замечания</td></tr>
</table>
<p>Общая стоимость работ по договору: <b>{_e(money_ui(contract['amount']))}</b>.</p>
<p>Срок выполнения работ: с {_e(fmt_date(contract['starts_at']))} по {_e(fmt_date(contract['ends_at']))}.</p>
<p>Объект: {_e(app['title'])}; адрес: {_e(app.get('object_address') or '—')}; заявка № {_e(app['public_number'])}.</p>
<div class="sign"><div>Заказчик</div><div>Исполнитель</div></div>
"""
    return _doc_html(f"Приложение № 1 к договору {contract['number']}", inner)


def act_html(app: dict, act: dict, contract: dict | None) -> str:
    customer = app.get("customer_org_name") or app.get("customer_name") or "—"
    inner = f"""
<h1>АКТ ВЫПОЛНЕННЫХ РАБОТ № {_e(act['number'])}</h1>
<div class="meta">по договору № {_e(contract['number'] if contract else '—')} · заявка № {_e(app['public_number'])}</div>
<p>Исполнитель <b>{_e(app.get('tenant_name') or '—')}</b> и Заказчик <b>{_e(customer)}</b> составили настоящий акт о том,
что работы по проведению экспертизы объекта <b>{_e(app['title'])}</b> выполнены в полном объёме.</p>
<table>
<tr><th>Период выполнения работ</th><td>с {_e(fmt_date(act['period_from']))} по {_e(fmt_date(act['period_to']))}</td></tr>
<tr><th>Стоимость выполненных работ</th><td>{_e(money_ui(act['amount']))}</td></tr>
<tr><th>Результат</th><td>Заключение экспертизы, замечания закрыты, претензий по объёму и качеству нет</td></tr>
</table>
<h2>Порядок подписания</h2>
<p>Акт подписывается электронной цифровой подписью: этап 1 — Исполнитель (подписант), этап 2 — Заказчик.
С момента подписания заявка считается закрытой.</p>
<div class="sign"><div>Исполнитель: {_e(app.get('tenant_name') or '—')}</div>
<div>Заказчик: {_e(customer)}</div></div>
"""
    return _doc_html(f"Акт выполненных работ {act['number']}", inner)


def conclusion_html(conn, app: dict, leader: dict) -> str:
    team = core.get_team(conn, app["id"])
    team_rows = "".join(
        f"<tr><td>{_e('Руководитель группы' if m['member_role'] == 'leader' else 'Эксперт')}</td>"
        f"<td>{_e(m['full_name'])}</td><td>{_e(m.get('position') or '—')}</td></tr>"
        for m in team
    ) or "<tr><td colspan='3'>—</td></tr>"
    remarks_closed = core.scalar(conn, "SELECT COUNT(*) FROM remarks WHERE application_id=? AND status='closed'", (app["id"],))
    exp = next((e["name"] for e in core.EXPERTISE if e["code"] == app.get("expertise_type")), app.get("expertise_type"))
    inner = f"""
<h1>ЗАКЛЮЧЕНИЕ ЭКСПЕРТИЗЫ</h1>
<div class="meta">по заявке № {_e(app['public_number'])} · {_e(abs(hash(app['public_number'])) % 9000 + 1000)}-ЭК · {_e(fmt_date(_now()))}</div>
<p>По заявке <b>№ {_e(app['public_number'])}</b> на проведение комплексной вневедомственной экспертизы объекта
<b>{_e(app['title'])}</b> (адрес: {_e(app.get('object_address') or '—')}), раздел: {_e(exp or '—')}.</p>
<h2>Состав экспертной группы</h2>
<table><tr><th>Роль</th><th>ФИО</th><th>Должность</th></tr>{team_rows}</table>
<h2>Выводы</h2>
<p>Рассмотрены представленные материалы, замечания экспертной группы урегулированы (закрыто замечаний: {remarks_closed}).
Проектная документация <b>соответствует</b> требованиям технических регламентов и нормативных документов Республики Казахстан
по рассмотренному разделу. Заключение подлежит подписанию руководителем экспертной группы.</p>
<div class="sign"><div>Руководитель экспертной группы: {_e(leader['full_name'])}</div><div>Подписано ЭЦП</div></div>
"""
    return _doc_html(f"Заключение по заявке {app['public_number']}", inner)


# ---------------------------------------------------------------------------
# Completeness & contract
# ---------------------------------------------------------------------------

def completeness_decision(conn, app: dict, actor: dict, decision: str, comment: str) -> dict:
    app = core.get_app(conn, app["id"])
    if app["status"] != "SUBMITTED":
        raise ValueError("Заявка не находится на проверке комплектности")
    if actor["role"] not in {"team_lead", "tenant_admin"} or actor.get("tenant_id") != app["tenant_id"]:
        raise PermissionError("Проверять комплектность может руководитель группы или администратор организации")
    comment = (comment or "").strip()
    if decision in {"rework", "reject"} and len(comment) < 5:
        raise ValueError("Укажите комментарий (не менее 5 символов)")
    now = _now()
    if decision == "accept":
        conn.execute("UPDATE applications SET accepted_at=?, updated_at=? WHERE id=?", (now, now, app["id"]))
        conn.commit()
        app = core.get_app(conn, app["id"])
        assign_default_team(conn, app, actor)
        contract = generate_contract_package(conn, app, actor)
        app = set_status(conn, app["id"], "CONTRACT_SIGNING", actor,
                         f"Комплектность подтверждена, сформирован договор № {contract['number']}")
        core.insert_audit(conn, actor, "completeness.accept", "application", app["id"], app["id"], app["tenant_id"],
                          details={"contract": contract["number"]})
        enter = "; ".join(sorted({f"{r['order_no']}" for r in core.get_requests(conn, app["id"])}))
        core.notify(conn, app["customer_user_id"], "Договор готов к подписанию",
                    f"Заявка {app['public_number']}: подпишите договор № {contract['number']} (этап 1)",
                    "application", app["id"])
        core.enqueue_event(conn, app, "contract.issued", {"contract": contract["number"], "orders": enter})
        conn.commit()
        return app
    if decision == "rework":
        app = set_status(conn, app["id"], "COMPLETENESS_REWORK", actor, f"Возврат на доработку: {comment}")
        core.insert_audit(conn, actor, "completeness.rework", "application", app["id"], app["id"], app["tenant_id"],
                          details={"comment": comment})
        core.notify(conn, app["customer_user_id"], "Заявка возвращена на доработку",
                    f"Заявка {app['public_number']}: {comment}", "application", app["id"])
        core.enqueue_event(conn, app, "application.rework", {"comment": comment})
        conn.commit()
        return app
    if decision == "reject":
        conn.execute("UPDATE applications SET closed_at=?, updated_at=? WHERE id=?", (now, now, app["id"]))
        app = set_status(conn, app["id"], "COMPLETENESS_REJECTED", actor, f"Отклонено: {comment}")
        core.insert_audit(conn, actor, "completeness.reject", "application", app["id"], app["id"], app["tenant_id"],
                          details={"comment": comment})
        core.notify(conn, app["customer_user_id"], "Заявка отклонена",
                    f"Заявка {app['public_number']}: {comment}", "application", app["id"])
        core.enqueue_event(conn, app, "application.rejected", {"comment": comment})
        conn.commit()
        return app
    raise ValueError("Неизвестное решение")


def generate_contract_package(conn, app: dict, actor: dict) -> dict:
    existing = core.row(
        conn,
        """SELECT * FROM contracts WHERE application_id=?
           AND status IN ('on_customer_signing','on_executor_signing','signed') ORDER BY id DESC LIMIT 1""",
        (app["id"],),
    )
    if existing:
        return existing
    signer = core.row(conn, "SELECT * FROM users WHERE tenant_id=? AND role='signer' ORDER BY id LIMIT 1",
                      (app["tenant_id"],))
    if not signer:
        raise ValueError("В экспертной организации не назначен подписант")
    customer = core.get_user(conn, app["customer_user_id"])
    if not customer:
        raise ValueError("Заказчик не найден")
    number = core.next_number(conn, "contract")
    now = _now()
    cur = conn.execute(
        """INSERT INTO contracts(application_id, tenant_id, number, amount, currency, status, starts_at,
           ends_at, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)""",
        (app["id"], app["tenant_id"], number, app["amount"] or 0, "KZT", "on_customer_signing",
         now, _plus(days=45), now, now),
    )
    cid = cur.lastrowid
    contract = core.row(conn, "SELECT * FROM contracts WHERE id=?", (cid,))
    main_doc, _ = core.create_generated_doc(conn, app, "contract", f"Договор № {number}", "contract",
                                            "contract", cid, contract_html(app, contract), actor["id"], now)
    conn.execute("UPDATE contracts SET doc_id=? WHERE id=?", (main_doc["id"], cid))
    app_doc, _ = core.create_generated_doc(conn, app, "contract_appendix", f"Приложение № 1 к договору № {number}",
                                           "contract", "contract", cid, appendix_html(app, contract), actor["id"], now)
    for doc in (main_doc, app_doc):
        for order_no, role_req, party, u, org_id in (
            (1, "customer", "customer", customer, app.get("customer_org_id")),
            (2, "signer", "executor", signer, app["tenant_id"]),
        ):
            conn.execute(
                """INSERT INTO signature_requests(application_id, package_type, package_id, document_id,
                   document_version_id, required_party, required_role, order_no, signer_user_id, signer_org_id,
                   status, expires_at, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (app["id"], "contract", cid, doc["id"], doc["current_version_id"], party, role_req, order_no,
                 u["id"], org_id, "pending", _plus(days=7), now),
            )
    core.insert_audit(conn, actor, "contract.generate", "contract", cid, app["id"], app["tenant_id"],
                      details={"number": number, "documents": 2})
    conn.commit()
    return core.row(conn, "SELECT * FROM contracts WHERE id=?", (cid,))


# ---------------------------------------------------------------------------
# Signing
# ---------------------------------------------------------------------------

def _after_signature(conn, req: dict, user: dict) -> None:
    app = core.get_app(conn, req["application_id"])
    reqs = core.rows(conn, "SELECT * FROM signature_requests WHERE package_type=? AND package_id=? ORDER BY id",
                     (req["package_type"], req["package_id"]))
    all_signed = all(r["status"] == "signed" for r in reqs)
    ptype, pid = req["package_type"], req["package_id"]
    now = _now()
    if all_signed:
        if ptype == "contract":
            c = core.row(conn, "SELECT * FROM contracts WHERE id=?", (pid,))
            conn.execute("UPDATE contracts SET status='signed', signed_at=?, updated_at=? WHERE id=?", (now, now, pid))
            if app["status"] == "CONTRACT_SIGNING":
                conn.execute("UPDATE applications SET work_started_at=?, updated_at=? WHERE id=?", (now, now, app["id"]))
                app = set_status(conn, app["id"], "IN_PROGRESS", user,
                                 f"Договор № {c['number'] if c else ''} подписан сторонами, заявка в работе")
                core.enqueue_event(conn, app, "contract.signed",
                                   {"contract": c["number"] if c else "", "status": "IN_PROGRESS"})
                core.notify(conn, app["customer_user_id"], "Договор подписан",
                            f"Заявка {app['public_number']} переведена в работу", "application", app["id"])
                for u in core.rows(conn, "SELECT id FROM users WHERE tenant_id=? AND role IN ('team_lead','tenant_admin')",
                                   (app["tenant_id"],)):
                    core.notify(conn, u["id"], "Договор подписан",
                                f"Заявка {app['public_number']} в работе", "application", app["id"])
        elif ptype == "act":
            a = core.row(conn, "SELECT * FROM acts WHERE id=?", (pid,))
            conn.execute("UPDATE acts SET status='signed', signed_at=?, updated_at=? WHERE id=?", (now, now, pid))
            if app["status"] == "ACT_SIGNING":
                conn.execute("UPDATE applications SET act_signed_at=?, closed_at=?, updated_at=? WHERE id=?",
                             (now, now, now, app["id"]))
                app = set_status(conn, app["id"], "CLOSED", user,
                                 f"АВР № {a['number'] if a else ''} подписан сторонами, заявка закрыта")
                core.enqueue_event(conn, app, "application.closed",
                                   {"act": a["number"] if a else "", "status": "CLOSED"})
                core.notify(conn, app["customer_user_id"], "Заявка закрыта",
                            f"Заявка {app['public_number']} закрыта актом № {a['number'] if a else ''}",
                            "application", app["id"])
                for u in core.rows(conn, "SELECT id FROM users WHERE tenant_id=? AND role IN ('team_lead','tenant_admin')",
                                   (app["tenant_id"],)):
                    core.notify(conn, u["id"], "Заявка закрыта",
                                f"Заявка {app['public_number']} закрыта", "application", app["id"])
        elif ptype == "conclusion":
            rev = core.row(conn, "SELECT * FROM expert_reviews WHERE id=?", (pid,))
            if rev:
                conn.execute("UPDATE expert_reviews SET status='signed', signed_at=?, updated_at=? WHERE id=?",
                             (now, now, pid))
            for u in core.rows(conn, "SELECT id FROM users WHERE tenant_id=? AND role IN ('team_lead','tenant_admin','expert')",
                               (app["tenant_id"],)):
                core.notify(conn, u["id"], "Заключение подписано",
                            f"Заявка {app['public_number']}: заключение подписано, можно завершать работы",
                            "application", app["id"])
    else:
        for r in reqs:
            if r["status"] == "pending" and r["order_no"] > req["order_no"] and core.request_unlocked(conn, r):
                core.notify(conn, r["signer_user_id"], "Документ ожидает вашей подписи",
                            f"Заявка {app['public_number']}: этап {r['order_no']} открыт", "application", app["id"])


def sign_request(conn, user: dict, req: dict, method: str = "ncalayer") -> dict:
    req = core.row(conn, "SELECT * FROM signature_requests WHERE id=?", (req["id"],))
    if not req:
        raise ValueError("Запрос на подпись не найден")
    if req["signer_user_id"] != user["id"]:
        raise PermissionError("Подписать документ может только назначенный подписант")
    if req["status"] != "pending":
        raise ValueError("Запрос на подпись уже обработан")
    if not core.request_unlocked(conn, req):
        raise ValueError("Этап подписания заблокирован: сначала подписываются документы предыдущего этапа")
    if method not in {"ncalayer", "egov_mobile", "ncanode"}:
        method = "ncalayer"
    now = _now()
    if req["expires_at"] and req["expires_at"] < now:
        raise ValueError("Срок подписания истёк — запросите перегенерацию документа")
    dv = core.row(conn, "SELECT * FROM document_versions WHERE id=?", (req["document_version_id"],))
    app = core.get_app(conn, req["application_id"])
    nonce = uuid.uuid4().hex
    intent = f"NCIS-KVE-SIGN-V1|{req['id']}|{dv['sha256']}|{user['id']}|{nonce}"
    nc_details = None
    if method == "ncanode":
        # Демо-режим NCANode: CMS тестовым ключом стенда + серверная проверка /cms/verify.
        # В промышленном контуре закрытый ключ не покидает устройство подписанта,
        # а сервер вызывает только /cms/verify для CMS от NCALayer / eGov Mobile.
        try:
            nc = ncanode.sign_demo_intent(intent)
        except ncanode.NcanodeError as exc:
            raise ValueError(str(exc)) from exc
        cert_serial = nc["cert_serial"] or user.get("cert_serial") or f"DEMO-CERT-{user['id']}"
        signature_value = nc["cms"]
        verification_status = nc["verification_status"]
        nc_details = nc["details"]
        verification_details = json.dumps(nc_details, ensure_ascii=False, sort_keys=True)
    else:
        cert_serial = user.get("cert_serial") or f"DEMO-CERT-{user['id']}"
        signature_value = core.demo_sign(intent, cert_serial)
        verification_status = "valid"
        verification_details = None
    challenge_id = uuid.uuid4().hex
    conn.execute(
        """INSERT INTO challenges(id, user_id, request_id, intent, intent_sha256, expires_at, status, created_at)
           VALUES (?,?,?,?,?,?,?,?)""",
        (challenge_id, user["id"], req["id"], intent, core.sha256_bytes(intent.encode("utf-8")),
         _plus(minutes=5), "pending", now),
    )
    conn.execute("UPDATE challenges SET status='used' WHERE id=?", (challenge_id,))
    conn.execute(
        """INSERT OR REPLACE INTO signatures(request_id, document_version_id, signer_user_id, signer_role,
           cert_serial, signed_hash, signature_value, signed_at, verification_status, verification_details,
           method, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
        (req["id"], dv["id"], user["id"], user["role"], cert_serial, dv["sha256"], signature_value, now,
         verification_status, verification_details, method, now),
    )
    conn.execute("UPDATE signature_requests SET status='signed', completed_at=? WHERE id=?", (now, req["id"]))
    audit_details = {"document": req["document_id"], "version": dv["version_no"],
                     "sha256": dv["sha256"], "method": method, "order_no": req["order_no"],
                     "package": f"{req['package_type']}:{req['package_id']}"}
    if nc_details is not None:
        audit_details["ncanode"] = {"valid": True, "cert_serial": cert_serial,
                                    "ades_level": nc_details.get("ades_level"),
                                    "signer_status": nc_details.get("signer_status"),
                                    "url": nc_details.get("url"), "demo_key": True}
    core.insert_audit(conn, user, "signature.apply", "signature_request", req["id"], app["id"], app["tenant_id"],
                      details=audit_details)
    _after_signature(conn, req, user)
    conn.commit()
    return core.row(conn, "SELECT * FROM signature_requests WHERE id=?", (req["id"],))


def verify_signature(conn, user: dict, cms: str, data_b64: str | None = None,
                     revocation_check: tuple | list = ()) -> dict:
    """Проверить CMS-подпись через NCANode (внешняя проверка, страница /verify)."""
    cms = (cms or "").strip()
    if not cms:
        raise ValueError("Вставьте CMS-подпись в base64.")
    data_b64 = (data_b64 or "").strip() or None
    checks = [c for c in ("OCSP", "CRL") if c in {str(c).upper() for c in (revocation_check or ())}]
    try:
        report = ncanode.verify_cms(cms, data_b64, checks)
    except ncanode.NcanodeError as exc:
        core.insert_audit(conn, user, "signature.verify", "cms", None, None, user.get("tenant_id"),
                          outcome="failure",
                          details={"revocation_check": checks, "error": str(exc)[:300]})
        raise ValueError(str(exc)) from exc
    signer = report["signers"][0] if report["signers"] else {}
    cert = (signer.get("certificates") or [{}])[0] if signer else {}
    core.insert_audit(conn, user, "signature.verify", "cms", None, None, user.get("tenant_id"),
                      details={"valid": report["valid"], "revocation_check": checks,
                               "signers": len(report["signers"]), "status": signer.get("status"),
                               "sub_indication": signer.get("sub_indication"),
                               "cert_serial": cert.get("serial") or ""})
    return report


def decline_request(conn, user: dict, req: dict, reason: str) -> dict:
    req = core.row(conn, "SELECT * FROM signature_requests WHERE id=?", (req["id"],))
    if not req:
        raise ValueError("Запрос на подпись не найден")
    if req["signer_user_id"] != user["id"]:
        raise PermissionError("Отклонить подписание может только назначенный подписант")
    if req["status"] != "pending":
        raise ValueError("Запрос на подпись уже обработан")
    reason = (reason or "").strip()
    if len(reason) < 5:
        raise ValueError("Укажите причину отказа (не менее 5 символов)")
    now = _now()
    app = core.get_app(conn, req["application_id"])
    conn.execute("UPDATE signature_requests SET status='declined', decline_reason=?, completed_at=? WHERE id=?",
                 (reason, now, req["id"]))
    conn.execute(
        """UPDATE signature_requests SET status='cancelled'
           WHERE package_type=? AND package_id=? AND status='pending' AND id<>?""",
        (req["package_type"], req["package_id"], req["id"]),
    )
    ptype, pid = req["package_type"], req["package_id"]
    if ptype == "contract":
        c = core.row(conn, "SELECT * FROM contracts WHERE id=?", (pid,))
        conn.execute("UPDATE contracts SET status='declined', updated_at=? WHERE id=?", (now, pid))
        if app["status"] == "CONTRACT_SIGNING":
            app = set_status(conn, app["id"], "COMPLETENESS_REWORK", user,
                             f"Отказ от подписания договора № {c['number'] if c else ''}: {reason}")
            core.notify(conn, app["customer_user_id"] if user["role"] != "customer" else app["customer_user_id"],
                        "Договор отклонён", f"Заявка {app['public_number']} возвращена на доработку: {reason}",
                        "application", app["id"])
            notify_role(conn, "team_lead", "Договор отклонён",
                        f"Заявка {app['public_number']}: {reason}", "application", app["id"], app["tenant_id"])
    elif ptype == "act":
        a = core.row(conn, "SELECT * FROM acts WHERE id=?", (pid,))
        conn.execute("UPDATE acts SET status='declined', updated_at=? WHERE id=?", (now, pid))
        if app["status"] == "ACT_SIGNING":
            app = set_status(conn, app["id"], "IN_PROGRESS", user,
                             f"Отказ от подписания АВР № {a['number'] if a else ''}: {reason}")
            notify_role(conn, "team_lead", "АВР отклонён",
                        f"Заявка {app['public_number']}: {reason}", "application", app["id"], app["tenant_id"])
            notify_role(conn, "tenant_admin", "АВР отклонён",
                        f"Заявка {app['public_number']}: {reason}", "application", app["id"], app["tenant_id"])
    elif ptype == "conclusion":
        rev = core.row(conn, "SELECT * FROM expert_reviews WHERE id=?", (pid,))
        if rev:
            conn.execute("UPDATE expert_reviews SET status='declined', updated_at=? WHERE id=?", (now, pid))
        notify_role(conn, "team_lead", "Заключение отклонено",
                    f"Заявка {app['public_number']}: {reason}", "application", app["id"], app["tenant_id"])
    core.insert_audit(conn, user, "signature.decline", "signature_request", req["id"], app["id"],
                      app["tenant_id"], details={"reason": reason, "package": ptype})
    conn.commit()
    return core.row(conn, "SELECT * FROM signature_requests WHERE id=?", (req["id"],))


# ---------------------------------------------------------------------------
# Remarks
# ---------------------------------------------------------------------------

def add_remark(conn, app: dict, user: dict, data: dict) -> int:
    app = core.get_app(conn, app["id"])
    if app["status"] != "IN_PROGRESS":
        raise ValueError("Замечания можно добавлять только по заявке в работе")
    if user["role"] not in {"expert", "team_lead", "tenant_admin"} or user.get("tenant_id") != app["tenant_id"]:
        raise PermissionError("Недостаточно прав для добавления замечания")
    title = (data.get("title") or "").strip()
    if len(title) < 3:
        raise ValueError("Укажите суть замечания (не менее 3 символов)")
    description = (data.get("description") or "").strip()
    severity = data.get("severity") if data.get("severity") in {"low", "normal", "high", "critical"} else "normal"
    due_days = 10
    try:
        due_days = max(1, min(60, int(data.get("due_days") or 10)))
    except ValueError:
        pass
    doc_id = None
    if data.get("document_id"):
        try:
            doc_id = int(data["document_id"])
        except (TypeError, ValueError):
            doc_id = None
        if doc_id and not core.scalar(conn, "SELECT 1 FROM documents WHERE id=? AND application_id=?",
                                      (doc_id, app["id"])):
            doc_id = None
    now = _now()
    cur = conn.execute(
        """INSERT INTO remarks(application_id, author_user_id, document_id, section_ref, severity, title,
           description, status, due_at, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)""",
        (app["id"], user["id"], doc_id, (data.get("section_ref") or "").strip(), severity, title, description,
         "open", _plus(days=due_days), now),
    )
    rid = cur.lastrowid
    core.insert_audit(conn, user, "remark.create", "remark", rid, app["id"], app["tenant_id"],
                      details={"severity": severity, "title": title})
    core.notify(conn, app["customer_user_id"], f"Новое замечание по заявке {app['public_number']}",
                f"{title}. Срок ответа: {fmt_date(_plus(days=due_days))}", "application", app["id"])
    conn.commit()
    return rid


def respond_remark(conn, app: dict, user: dict, remark: dict, comment: str, file=None) -> None:
    remark = core.row(conn, "SELECT * FROM remarks WHERE id=?", (remark["id"],))
    app = core.get_app(conn, app["id"])
    if not remark or remark["application_id"] != app["id"]:
        raise ValueError("Замечание не найдено")
    if app["status"] != "IN_PROGRESS":
        raise ValueError("Ответить на замечание можно только по заявке в работе")
    if remark["status"] != "open":
        raise ValueError("Замечание уже не ожидает ответа заказчика")
    comment = (comment or "").strip()
    version_id = None
    if file:
        filename, mime, content = file
        if not content:
            file = None
        elif not remark["document_id"]:
            raise ValueError("К замечанию не привязан документ — приложите файл в раздел «Документы»")
        else:
            doc = core.row(conn, "SELECT * FROM documents WHERE id=?", (remark["document_id"],))
            if not doc:
                raise ValueError("Документ замечания не найден")
            ver = add_version_for_doc(conn, app, user, doc, filename, mime, content)
            version_id = ver["id"]
    if not comment and not version_id:
        raise ValueError("Добавьте комментарий или новую версию документа")
    conn.execute(
        """INSERT INTO remark_responses(remark_id, author_user_id, party, comment, document_version_id, created_at)
           VALUES (?,?,?,?,?,?)""",
        (remark["id"], user["id"], "customer", comment, version_id, _now()),
    )
    conn.execute("UPDATE remarks SET status='answered' WHERE id=?", (remark["id"],))
    core.insert_audit(conn, user, "remark.respond", "remark", remark["id"], app["id"], app["tenant_id"],
                      details={"version_id": version_id, "has_comment": bool(comment)})
    core.notify(conn, remark["author_user_id"], f"Ответ на замечание по заявке {app['public_number']}",
                remark["title"], "application", app["id"])
    conn.commit()


def decide_remark(conn, app: dict, user: dict, remark: dict, decision: str, comment: str) -> None:
    remark = core.row(conn, "SELECT * FROM remarks WHERE id=?", (remark["id"],))
    app = core.get_app(conn, app["id"])
    if not remark or remark["application_id"] != app["id"]:
        raise ValueError("Замечание не найдено")
    if user["role"] not in {"expert", "team_lead", "tenant_admin"} or user.get("tenant_id") != app["tenant_id"]:
        raise PermissionError("Недостаточно прав для решения по замечанию")
    if app["status"] != "IN_PROGRESS":
        raise ValueError("Решения по замечаниям доступны только для заявки в работе")
    if remark["status"] != "answered":
        raise ValueError("Замечание не ожидает решения эксперта")
    comment = (comment or "").strip()
    if decision not in {"accept", "reject"}:
        raise ValueError("Неизвестное решение")
    if decision == "reject" and not comment:
        raise ValueError("При отклонении ответа укажите комментарий")
    resp = core.row(conn, "SELECT * FROM remark_responses WHERE remark_id=? ORDER BY id DESC LIMIT 1",
                    (remark["id"],))
    now = _now()
    if resp:
        conn.execute("UPDATE remark_responses SET decision=? WHERE id=?", (decision, resp["id"]))
    new_status = "closed" if decision == "accept" else "open"
    conn.execute("UPDATE remarks SET status=?, closed_at=? WHERE id=?",
                 (new_status, now if decision == "accept" else None, remark["id"]))
    core.insert_audit(conn, user, "remark.decision", "remark", remark["id"], app["id"], app["tenant_id"],
                      details={"decision": decision, "comment": comment})
    core.notify(conn, app["customer_user_id"],
                f"Замечание {'принято' if decision == 'accept' else 'отклонено'} — {app['public_number']}",
                remark["title"] + (f": {comment}" if comment else ""), "application", app["id"])
    conn.commit()


# ---------------------------------------------------------------------------
# Conclusion, act, cancel
# ---------------------------------------------------------------------------

def generate_conclusion(conn, app: dict, actor: dict) -> dict:
    app = core.get_app(conn, app["id"])
    if app["status"] != "IN_PROGRESS":
        raise ValueError("Заключение формируется только для заявки в работе")
    if actor["role"] not in {"team_lead", "tenant_admin"} or actor.get("tenant_id") != app["tenant_id"]:
        raise PermissionError("Формировать заключение может руководитель группы или администратор организации")
    open_remarks = core.scalar(conn, "SELECT COUNT(*) FROM remarks WHERE application_id=? AND status<>'closed'",
                               (app["id"],))
    if open_remarks:
        raise ValueError(f"Нельзя сформировать заключение: остались незакрытые замечания ({open_remarks})")
    rev = core.row(conn, "SELECT * FROM expert_reviews WHERE application_id=? ORDER BY id DESC LIMIT 1",
                   (app["id"],))
    if rev and rev["status"] in {"on_signing", "signed"}:
        return rev
    leader = core.row(
        conn,
        """SELECT u.* FROM team_members tm JOIN users u ON u.id=tm.user_id
           WHERE tm.application_id=? AND tm.member_role='leader' LIMIT 1""",
        (app["id"],),
    )
    if not leader:
        leader = core.row(conn, "SELECT * FROM users WHERE tenant_id=? AND role='team_lead' ORDER BY id LIMIT 1",
                          (app["tenant_id"],))
    if not leader:
        raise ValueError("В организации не найден руководитель экспертной группы")
    now = _now()
    if rev and rev["status"] == "declined":
        rev_id = rev["id"]
        conn.execute("UPDATE expert_reviews SET status='on_signing', updated_at=? WHERE id=?", (now, rev_id))
    else:
        cur = conn.execute(
            "INSERT INTO expert_reviews(application_id, status, created_at, updated_at) VALUES (?,?,?,?)",
            (app["id"], "on_signing", now, now),
        )
        rev_id = cur.lastrowid
    doc, _ = core.create_generated_doc(
        conn, app, "conclusion", f"Заключение экспертизы по заявке № {app['public_number']}", "conclusion",
        "conclusion", rev_id, conclusion_html(conn, app, leader), actor["id"], now,
    )
    conn.execute("UPDATE expert_reviews SET doc_id=? WHERE id=?", (doc["id"], rev_id))
    conn.execute(
        """INSERT INTO signature_requests(application_id, package_type, package_id, document_id,
           document_version_id, required_party, required_role, order_no, signer_user_id, signer_org_id,
           status, expires_at, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (app["id"], "conclusion", rev_id, doc["id"], doc["current_version_id"], "executor", "team_lead", 1,
         leader["id"], app["tenant_id"], "pending", _plus(days=3), now),
    )
    core.insert_audit(conn, actor, "conclusion.generate", "expert_review", rev_id, app["id"], app["tenant_id"],
                      details={"document_id": doc["id"], "signer": leader["id"]})
    core.notify(conn, leader["id"], "Заключение готово к подписанию",
                f"Заявка {app['public_number']}: подпишите заключение экспертизы", "application", app["id"])
    conn.commit()
    return core.row(conn, "SELECT * FROM expert_reviews WHERE id=?", (rev_id,))


def complete_work(conn, app: dict, actor: dict) -> dict:
    app = core.get_app(conn, app["id"])
    if app["status"] != "IN_PROGRESS":
        raise ValueError("Завершить работы можно только для заявки в работе")
    if actor["role"] not in {"team_lead", "tenant_admin"} or actor.get("tenant_id") != app["tenant_id"]:
        raise PermissionError("Завершать работы может руководитель группы или администратор организации")
    open_remarks = core.scalar(conn, "SELECT COUNT(*) FROM remarks WHERE application_id=? AND status<>'closed'",
                               (app["id"],))
    if open_remarks:
        raise ValueError(f"Нельзя завершить работы: остались незакрытые замечания ({open_remarks})")
    rev = core.row(conn, "SELECT * FROM expert_reviews WHERE application_id=? ORDER BY id DESC LIMIT 1",
                   (app["id"],))
    if not rev or rev["status"] != "signed":
        raise ValueError("Необходимо сформировать и подписать заключение экспертизы")
    contract = core.row(
        conn,
        "SELECT * FROM contracts WHERE application_id=? AND status='signed' ORDER BY id DESC LIMIT 1",
        (app["id"],),
    )
    if not contract:
        raise ValueError("Нет подписанного договора")
    signer = core.row(conn, "SELECT * FROM users WHERE tenant_id=? AND role='signer' ORDER BY id LIMIT 1",
                      (app["tenant_id"],))
    customer = core.get_user(conn, app["customer_user_id"])
    if not signer or not customer:
        raise ValueError("Не найдены подписанты для АВР")
    number = core.next_number(conn, "act")
    now = _now()
    period_from = app.get("work_started_at") or app.get("contract_signed_at") or app.get("created_at") or now
    cur = conn.execute(
        """INSERT INTO acts(application_id, contract_id, number, amount, currency, period_from, period_to,
           status, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)""",
        (app["id"], contract["id"], number, contract["amount"] or app["amount"] or 0, "KZT", period_from, now,
         "on_executor_signing", now, now),
    )
    aid = cur.lastrowid
    act = core.row(conn, "SELECT * FROM acts WHERE id=?", (aid,))
    doc, _ = core.create_generated_doc(conn, app, "act", f"Акт выполненных работ № {number}", "act", "act",
                                       aid, act_html(app, act, contract), actor["id"], now)
    conn.execute("UPDATE acts SET doc_id=? WHERE id=?", (doc["id"], aid))
    for order_no, role_req, party, u, org_id in (
        (1, "signer", "executor", signer, app["tenant_id"]),
        (2, "customer", "customer", customer, app.get("customer_org_id")),
    ):
        conn.execute(
            """INSERT INTO signature_requests(application_id, package_type, package_id, document_id,
               document_version_id, required_party, required_role, order_no, signer_user_id, signer_org_id,
               status, expires_at, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (app["id"], "act", aid, doc["id"], doc["current_version_id"], party, role_req, order_no, u["id"],
             org_id, "pending", _plus(days=7), now),
        )
    app = set_status(conn, app["id"], "ACT_SIGNING", actor,
                     f"Работы завершены, сформирован АВР № {number}")
    core.insert_audit(conn, actor, "work.complete", "act", aid, app["id"], app["tenant_id"],
                      details={"number": number, "contract": contract["number"]})
    core.notify(conn, signer["id"], "АВР ожидает вашей подписи",
                f"Заявка {app['public_number']}: АВР № {number} (этап 1)", "application", app["id"])
    core.notify(conn, app["customer_user_id"], "Работы завершены",
                f"Заявка {app['public_number']}: сформирован АВР № {number}", "application", app["id"])
    core.enqueue_event(conn, app, "act.issued", {"act": number, "status": "ACT_SIGNING"})
    conn.commit()
    return core.row(conn, "SELECT * FROM acts WHERE id=?", (aid,))


def withdraw_act(conn, app: dict, actor: dict, reason: str) -> None:
    app = core.get_app(conn, app["id"])
    if app["status"] != "ACT_SIGNING":
        raise ValueError("Отозвать АВР можно только на этапе подписания АВР")
    if actor["role"] not in {"team_lead", "tenant_admin"} or actor.get("tenant_id") != app["tenant_id"]:
        raise PermissionError("Отозвать АВР может руководитель группы или администратор организации")
    reason = (reason or "").strip()
    if len(reason) < 5:
        raise ValueError("Укажите причину отзыва (не менее 5 символов)")
    act = core.row(conn, "SELECT * FROM acts WHERE application_id=? ORDER BY id DESC LIMIT 1", (app["id"],))
    now = _now()
    if act:
        conn.execute("UPDATE acts SET status='superseded', updated_at=? WHERE id=?", (now, act["id"]))
        conn.execute(
            "UPDATE signature_requests SET status='cancelled' WHERE package_type='act' AND package_id=? AND status='pending'",
            (act["id"],),
        )
    app = set_status(conn, app["id"], "IN_PROGRESS", actor,
                     f"АВР № {act['number'] if act else ''} отозван: {reason}")
    core.insert_audit(conn, actor, "act.withdraw", "act", act["id"] if act else None, app["id"], app["tenant_id"],
                      details={"reason": reason})
    core.notify(conn, app["customer_user_id"], "АВР отозван исполнителем",
                f"Заявка {app['public_number']}: {reason}", "application", app["id"])
    conn.commit()


def cancel_application(conn, app: dict, actor: dict, reason: str) -> None:
    app = core.get_app(conn, app["id"])
    if app["status"] in core.TERMINAL:
        raise ValueError("Заявка уже закрыта")
    if actor["role"] == "customer":
        if app["customer_user_id"] != actor["id"] and not (actor.get("customer_org_id") and actor["customer_org_id"] == app.get("customer_org_id")):
            raise PermissionError("Это не ваша заявка")
        if app["status"] not in {"DRAFT", "SUBMITTED", "COMPLETENESS_REWORK", "CONTRACT_SIGNING"}:
            raise ValueError("Заказчик может отменить заявку только до начала работ")
    elif actor["role"] != "operator_admin":
        raise PermissionError("Отменить заявку может заказчик или администратор оператора")
    reason = (reason or "").strip()
    if len(reason) < 5:
        raise ValueError("Укажите причину отмены (не менее 5 символов)")
    now = _now()
    conn.execute("UPDATE applications SET cancel_reason=?, closed_at=?, updated_at=? WHERE id=?",
                 (reason, now, now, app["id"]))
    conn.execute("UPDATE signature_requests SET status='cancelled' WHERE application_id=? AND status='pending'",
                 (app["id"],))
    app = set_status(conn, app["id"], "CANCELLED", actor, f"Заявка отменена: {reason}")
    core.insert_audit(conn, actor, "application.cancel", "application", app["id"], app["id"], app["tenant_id"],
                      details={"reason": reason})
    if actor["role"] == "customer":
        notify_role(conn, "team_lead", "Заявка отменена заказчиком",
                    f"Заявка {app['public_number']}: {reason}", "application", app["id"], app["tenant_id"])
    else:
        core.notify(conn, app["customer_user_id"], "Заявка отменена оператором",
                    f"Заявка {app['public_number']}: {reason}", "application", app["id"])
    core.enqueue_event(conn, app, "application.cancelled", {"reason": reason})
    conn.commit()


# ---------------------------------------------------------------------------
# Chat & signing queue
# ---------------------------------------------------------------------------

def post_chat_message(conn, app: dict, user: dict, text: str, file=None) -> int:
    app = core.get_app(conn, app["id"])
    if app["status"] in core.TERMINAL:
        raise ValueError("Заявка закрыта — чат доступен только для чтения")
    text = (text or "").strip()
    filename = mime = None
    content = None
    if file:
        filename, mime, content = file
        if not content:
            content = None
            filename = mime = None
        elif len(content) > 20 * 1024 * 1024:
            raise ValueError("Вложение больше 20 МБ")
    if not text and content is None:
        raise ValueError("Введите сообщение или приложите файл")
    msg_type = "text"
    if content is not None:
        mime = (mime or "application/octet-stream").split(";")[0].strip().lower()
        if mime.startswith("image/"):
            msg_type = "image"
        elif mime.startswith("video/"):
            msg_type = "video"
        else:
            msg_type = "file"
    now = _now()
    cur = conn.execute(
        """INSERT INTO messages(application_id, author_user_id, author_role, message_type, body, file_name,
           file_mime, file_content, file_sha256, file_size, visibility, created_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
        (app["id"], user["id"], user["role"], msg_type, text or None, filename, mime, content,
         core.sha256_bytes(content) if content is not None else None, len(content) if content is not None else None,
         "participants", now),
    )
    mid = cur.lastrowid
    conn.execute("UPDATE applications SET updated_at=? WHERE id=?", (now, app["id"]))
    if content is not None:
        core.insert_audit(conn, user, "chat.attachment.upload", "message", mid, app["id"], app["tenant_id"],
                          details={"file": filename, "sha256": core.sha256_bytes(content)})
    conn.commit()
    return mid


def signing_queue(conn, user: dict) -> list[dict]:
    reqs = core.rows(
        conn,
        """SELECT sr.*, d.title document_title, dv.version_no, dv.sha256, dv.file_name
           FROM signature_requests sr
           LEFT JOIN documents d ON d.id=sr.document_id
           LEFT JOIN document_versions dv ON dv.id=sr.document_version_id
           WHERE sr.signer_user_id=? AND sr.status='pending' ORDER BY sr.order_no, sr.created_at""",
        (user["id"],),
    )
    out = []
    now = core.now_utc()
    for r in reqs:
        app = core.get_app(conn, r["application_id"])
        if not app:
            continue
        r["app"] = app
        expired = bool(r["expires_at"] and r["expires_at"] < now)
        r["unlocked"] = core.request_unlocked(conn, r) and not expired
        r["expired"] = expired
        out.append(r)
    return out


# ---------------------------------------------------------------------------
# Support tickets and access grants
# ---------------------------------------------------------------------------

def create_ticket(conn, user: dict, data: dict) -> int:
    subject = (data.get("subject") or "").strip()
    description = (data.get("description") or "").strip()
    if len(subject) < 3:
        raise ValueError("Укажите тему обращения (не менее 3 символов)")
    if len(description) < 5:
        raise ValueError("Опишите вопрос подробнее")
    application_id = None
    if data.get("application_id"):
        try:
            application_id = int(data["application_id"])
        except (TypeError, ValueError):
            application_id = None
        app = core.get_app(conn, application_id) if application_id else None
        if not app or not core.can_view_app(conn, user, app):
            raise ValueError("Выбранная заявка недоступна")
    number = core.next_number(conn, "ticket")
    now = _now()
    cur = conn.execute(
        """INSERT INTO tickets(public_number, created_by_user_id, linked_user_id, application_id, subject,
           category, priority, status, created_at, updated_at, sla_first_response_at, sla_resolve_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
        (number, user["id"], user["id"], application_id, subject, data.get("category") or "other",
         data.get("priority") or "normal", "new", now, now, _plus(hours=4), _plus(hours=24)),
    )
    tid = cur.lastrowid
    conn.execute(
        "INSERT INTO ticket_messages(ticket_id, author_user_id, body, visibility, created_at) VALUES (?,?,?,?,?)",
        (tid, user["id"], description, "participants", now),
    )
    conn.execute(
        """INSERT INTO ticket_events(ticket_id, actor_user_id, event_type, from_val, to_val, comment, created_at)
           VALUES (?,?,?,?,?,?,?)""",
        (tid, user["id"], "created", None, "new", "Тикет создан", now),
    )
    core.insert_audit(conn, user, "support.ticket.create", "ticket", tid, application_id,
                      app["tenant_id"] if application_id else None, details={"number": number})
    notify_role(conn, "support", f"Новый тикет {number}", subject, "ticket", tid)
    conn.commit()
    return tid


def post_ticket_message(conn, ticket: dict, user: dict, body: str, internal: bool = False, file=None) -> int:
    ticket = core.row(conn, "SELECT * FROM tickets WHERE id=?", (ticket["id"],))
    if not ticket:
        raise ValueError("Тикет не найден")
    is_staff = user["role"] in {"support", "operator_admin"}
    if not is_staff and ticket["created_by_user_id"] != user["id"]:
        raise PermissionError("Нет доступа к тикету")
    if ticket["status"] == "closed":
        raise ValueError("Тикет закрыт — откройте его повторно или создайте новый")
    if internal and not is_staff:
        raise PermissionError("Внутренние заметки доступны только поддержке")
    body = (body or "").strip()
    filename = mime = None
    content = None
    if file:
        filename, mime, content = file
        if not content:
            content = None
            filename = mime = None
        elif len(content) > 20 * 1024 * 1024:
            raise ValueError("Вложение больше 20 МБ")
    if not body and content is None:
        raise ValueError("Введите сообщение или приложите файл")
    now = _now()
    cur = conn.execute(
        """INSERT INTO ticket_messages(ticket_id, author_user_id, body, visibility, file_name, file_mime,
           file_content, file_sha256, file_size, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)""",
        (ticket["id"], user["id"], body, "internal_support" if internal else "participants", filename, mime,
         content, core.sha256_bytes(content) if content is not None else None,
         len(content) if content is not None else None, now),
    )
    mid = cur.lastrowid
    new_status = ticket["status"]
    assignee = ticket["assignee_user_id"]
    if not internal:
        if is_staff and ticket["status"] in {"new", "reopened"}:
            new_status = "in_progress"
            if user["role"] == "support":
                assignee = user["id"]
        elif not is_staff and ticket["status"] == "waiting_user":
            new_status = "in_progress"
    conn.execute("UPDATE tickets SET status=?, assignee_user_id=?, updated_at=? WHERE id=?",
                 (new_status, assignee, now, ticket["id"]))
    core.insert_audit(conn, user, "support.ticket.note" if internal else "support.ticket.message", "ticket",
                      ticket["id"], ticket["application_id"], None, details={"internal": internal,
                                                                              "has_file": content is not None})
    if not internal:
        if is_staff:
            core.notify(conn, ticket["created_by_user_id"], f"Ответ по тикету {ticket['public_number']}",
                        "Техподдержка ответила вам", "ticket", ticket["id"])
        else:
            if ticket["assignee_user_id"]:
                core.notify(conn, ticket["assignee_user_id"], f"Новое сообщение в тикете {ticket['public_number']}",
                            ticket["subject"], "ticket", ticket["id"])
            else:
                notify_role(conn, "support", f"Новое сообщение в тикете {ticket['public_number']}",
                            ticket["subject"], "ticket", ticket["id"])
    conn.commit()
    return mid


def set_ticket_status(conn, ticket: dict, user: dict, new_status: str) -> None:
    if user["role"] not in {"support", "operator_admin"}:
        raise PermissionError("Менять статус тикета может только поддержка")
    allowed = {"new", "in_progress", "waiting_user", "resolved", "closed", "reopened"}
    if new_status not in allowed:
        raise ValueError("Недопустимый статус тикета")
    ticket = core.row(conn, "SELECT * FROM tickets WHERE id=?", (ticket["id"],))
    now = _now()
    resolved_at = ticket["resolved_at"]
    closed_at = ticket["closed_at"]
    assignee = ticket["assignee_user_id"]
    if new_status == "in_progress" and not assignee and user["role"] == "support":
        assignee = user["id"]
    if new_status in {"resolved", "closed"}:
        resolved_at = resolved_at or now
    if new_status == "closed":
        closed_at = now
    if new_status in {"reopened", "in_progress"}:
        closed_at = None
    conn.execute(
        """UPDATE tickets SET status=?, assignee_user_id=?, resolved_at=?, closed_at=?, updated_at=? WHERE id=?""",
        (new_status, assignee, resolved_at, closed_at, now, ticket["id"]),
    )
    conn.execute(
        """INSERT INTO ticket_events(ticket_id, actor_user_id, event_type, from_val, to_val, comment, created_at)
           VALUES (?,?,?,?,?,?,?)""",
        (ticket["id"], user["id"], "status_change", ticket["status"], new_status, "", now),
    )
    core.insert_audit(conn, user, "support.ticket.status", "ticket", ticket["id"], ticket["application_id"], None,
                      details={"from": ticket["status"], "to": new_status})
    if new_status in {"resolved", "waiting_user", "closed"}:
        core.notify(conn, ticket["created_by_user_id"], f"Статус тикета {ticket['public_number']} изменён",
                    {"resolved": "Тикет решён. Проверьте ответ и оцените работу поддержки.",
                     "waiting_user": "Техподдержка ожидает ваш ответ.",
                     "closed": "Тикет закрыт."}.get(new_status, new_status), "ticket", ticket["id"])
    conn.commit()


def request_grant(conn, ticket: dict, user: dict, reason: str, hours: int) -> int:
    if user["role"] != "support":
        raise PermissionError("Запросить доступ может только сотрудник техподдержки")
    ticket = core.row(conn, "SELECT * FROM tickets WHERE id=?", (ticket["id"],))
    if not ticket:
        raise ValueError("Тикет не найден")
    if not ticket["application_id"]:
        raise ValueError("К тикету не привязана заявка — доступ запрашивать не нужно")
    reason = (reason or "").strip()
    if len(reason) < 5:
        raise ValueError("Укажите причину запроса доступа (не менее 5 символов)")
    if hours not in (24, 72, 168):
        hours = 72
    existing = core.row(
        conn,
        """SELECT * FROM access_grants WHERE ticket_id=? AND support_user_id=? AND status IN ('pending','active')
           AND (status='pending' OR valid_until > ?) ORDER BY id DESC LIMIT 1""",
        (ticket["id"], user["id"], core.now_utc()),
    )
    if existing:
        raise ValueError("По этому тикету уже есть активный или ожидающий запрос доступа")
    now = _now()
    cur = conn.execute(
        """INSERT INTO access_grants(ticket_id, support_user_id, requested_by_user_id, scope, application_id,
           reason, requested_hours, status, created_at) VALUES (?,?,?,?,?,?,?,?,?)""",
        (ticket["id"], user["id"], user["id"], "application", ticket["application_id"], reason, hours, "pending", now),
    )
    gid = cur.lastrowid
    conn.execute(
        """INSERT INTO ticket_events(ticket_id, actor_user_id, event_type, from_val, to_val, comment, created_at)
           VALUES (?,?,?,?,?,?,?)""",
        (ticket["id"], user["id"], "grant_requested", None, "pending", reason, now),
    )
    core.insert_audit(conn, user, "support.grant.request", "access_grant", gid, ticket["application_id"], None,
                      details={"hours": hours, "reason": reason})
    core.notify(conn, ticket["created_by_user_id"], "Запрос доступа техподдержки",
                f"Тикет {ticket['public_number']}: поддержка запрашивает доступ к заявке на {hours} ч. Причина: {reason}",
                "ticket", ticket["id"])
    conn.commit()
    return gid


def decide_grant(conn, grant: dict, user: dict, decision: str) -> None:
    grant = core.row(conn, "SELECT * FROM access_grants WHERE id=?", (grant["id"],))
    if not grant:
        raise ValueError("Запрос доступа не найден")
    ticket = core.row(conn, "SELECT * FROM tickets WHERE id=?", (grant["ticket_id"],))
    if not ticket:
        raise ValueError("Тикет не найден")
    if user["role"] != "operator_admin" and ticket["created_by_user_id"] != user["id"]:
        raise PermissionError("Решение по доступу принимает владелец данных или администратор оператора")
    if grant["status"] != "pending":
        raise ValueError("Запрос уже рассмотрен")
    if decision not in {"approve", "decline"}:
        raise ValueError("Неизвестное решение")
    now = _now()
    if decision == "approve":
        hours = int(grant.get("requested_hours") or 72)
        valid_until = _plus(hours=hours)
        conn.execute(
            "UPDATE access_grants SET status='active', granted_by_user_id=?, valid_until=?, decided_at=? WHERE id=?",
            (user["id"], valid_until, now, grant["id"]),
        )
        core.notify(conn, grant["support_user_id"], "Доступ предоставлен",
                    f"Тикет {ticket['public_number']}: доступ к заявке активен до {valid_until}", "ticket", ticket["id"])
        msg = f"Доступ к заявке предоставлен на {hours} ч"
        ev_to = "active"
        code = "support.grant.approve"
    else:
        conn.execute("UPDATE access_grants SET status='rejected', granted_by_user_id=?, decided_at=? WHERE id=?",
                     (user["id"], now, grant["id"]))
        core.notify(conn, grant["support_user_id"], "Доступ отклонён",
                    f"Тикет {ticket['public_number']}: пользователь отклонил запрос доступа", "ticket", ticket["id"])
        msg = "Доступ отклонён"
        ev_to = "rejected"
        code = "support.grant.reject"
    conn.execute(
        """INSERT INTO ticket_events(ticket_id, actor_user_id, event_type, from_val, to_val, comment, created_at)
           VALUES (?,?,?,?,?,?,?)""",
        (ticket["id"], user["id"], "grant_decided", "pending", ev_to, msg, now),
    )
    core.insert_audit(conn, user, code, "access_grant", grant["id"], grant["application_id"], None,
                      details={"ticket": ticket["public_number"]})
    conn.commit()


def revoke_grant(conn, grant: dict, user: dict) -> None:
    grant = core.row(conn, "SELECT * FROM access_grants WHERE id=?", (grant["id"],))
    if not grant:
        raise ValueError("Грант не найден")
    ticket = core.row(conn, "SELECT * FROM tickets WHERE id=?", (grant["ticket_id"],))
    if not ticket:
        raise ValueError("Тикет не найден")
    allowed = user["role"] == "operator_admin" or user["id"] in {grant["support_user_id"], ticket["created_by_user_id"]}
    if not allowed:
        raise PermissionError("Нет прав на отзыв доступа")
    if grant["status"] not in {"pending", "active"}:
        raise ValueError("Грант уже неактивен")
    now = _now()
    conn.execute("UPDATE access_grants SET status='revoked', revoked_at=?, decided_at=COALESCE(decided_at, ?) WHERE id=?",
                 (now, now, grant["id"]))
    conn.execute(
        """INSERT INTO ticket_events(ticket_id, actor_user_id, event_type, from_val, to_val, comment, created_at)
           VALUES (?,?,?,?,?,?,?)""",
        (ticket["id"], user["id"], "grant_revoked", grant["status"], "revoked", "", now),
    )
    core.insert_audit(conn, user, "support.grant.revoke", "access_grant", grant["id"], grant["application_id"], None)
    recipient = grant["support_user_id"] if user["id"] != grant["support_user_id"] else ticket["created_by_user_id"]
    core.notify(conn, recipient, "Доступ поддержки отозван",
                f"Тикет {ticket['public_number']}", "ticket", ticket["id"])
    conn.commit()


# ---------------------------------------------------------------------------
# Integration
# ---------------------------------------------------------------------------

def retry_event(conn, event: dict, user: dict) -> None:
    if user["role"] != "operator_admin":
        raise PermissionError("Повторная отправка доступна администратору оператора")
    event = core.row(conn, "SELECT * FROM outbox_events WHERE id=?", (event["id"],))
    if not event:
        raise ValueError("Событие не найдено")
    now = _now()
    conn.execute(
        "UPDATE outbox_events SET status='sent', attempts=attempts+1, last_error=NULL, sent_at=? WHERE id=?",
        (now, event["id"]),
    )
    conn.execute(
        "UPDATE integration_errors SET resolved_at=?, resolved_by=?, resolution_note=? WHERE outbox_event_id=? AND resolved_at IS NULL",
        (now, user["id"], "Повторная отправка выполнена вручную", event["id"]),
    )
    core.insert_audit(conn, user, "integration.retry", "outbox_event", event["id"], event["application_id"], None,
                      details={"event_type": event["event_type"]})
    conn.commit()


def resolve_error(conn, err: dict, user: dict, note: str = "") -> None:
    if user["role"] != "operator_admin":
        raise PermissionError("Доступно администратору оператора")
    now = _now()
    conn.execute(
        "UPDATE integration_errors SET resolved_at=?, resolved_by=?, resolution_note=? WHERE id=? AND resolved_at IS NULL",
        (now, user["id"], (note or "Урегулировано вручную").strip(), err["id"]),
    )
    core.insert_audit(conn, user, "integration.error.resolve", "integration_error", err["id"], err.get("application_id"), None)
    conn.commit()


def check_ncanode(conn, user: dict) -> dict:
    """Проверить доступность NCANode по /actuator/health и зафиксировать результат в аудите."""
    h = ncanode.health()
    core.insert_audit(conn, user, "integration.ncanode.check", "ncanode", None, None, None,
                      outcome="success" if h["available"] else "failure",
                      details={"url": h["url"], "available": h["available"], "status": h.get("status"),
                               "latency_ms": h.get("latency_ms"), "error": h.get("error")})
    return h
