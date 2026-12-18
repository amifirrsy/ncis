"""Demo data for the NCIS-KVE stand."""
from __future__ import annotations

import base64
import hashlib
import html

import core
import flows

PNG_1PX = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def _e(v) -> str:
    return html.escape(str(v or ""), quote=True)


def _doc(title: str, body: str) -> bytes:
    return (
        "<!doctype html><html lang=\"ru\"><head><meta charset=\"utf-8\">"
        f"<title>{_e(title)}</title><style>"
        "body{font-family:Georgia,'Times New Roman',serif;background:#eef1f5;margin:0;color:#1f2937}"
        ".page{max-width:720px;margin:24px auto;background:#fff;padding:48px 56px;"
        "box-shadow:0 2px 12px rgba(15,23,42,.12)}"
        "h1{font-size:20px;text-align:center;margin:0 0 18px}p{line-height:1.55;font-size:14px}"
        "table{width:100%;border-collapse:collapse;font-size:13px;margin:12px 0}"
        "td,th{border:1px solid #cbd5e1;padding:7px 9px;text-align:left}"
        ".note{margin-top:28px;font-size:11.5px;color:#6b7280;border-top:1px dashed #cbd5e1;padding-top:10px}"
        "</style></head><body><div class=\"page\">"
        f"<h1>{_e(title)}</h1>{body}"
        "<p class=\"note\">Демо-документ для стенда НЦИС-КВЭ. Не является юридическим документом.</p>"
        "</div></body></html>"
    ).encode("utf-8")


def req_body(key: str, app: dict) -> str:
    title = _e(app["title"])
    if key == "application":
        return (
            f"<p>Заказчик просит провести комплексную вневедомственную экспертизу проектной документации "
            f"по объекту: <b>{title}</b>, расположенному по адресу: {_e(app.get('object_address') or '—')}.</p>"
            "<p>Заявка подана в электронном виде через НЦИС-КВЭ. Приложения: проектная документация, "
            "пояснительная записка, отчёт об инженерных изысканиях, правоустанавливающие документы.</p>"
            "<table><tr><th>Заказчик</th><td>ТОО «Астана-Стройпроект»</td></tr>"
            "<tr><th>Вид экспертизы</th><td>Комплексная вневедомственная экспертиза</td></tr></table>"
        )
    if key == "ownership":
        return (
            f"<p>Правоустанавливающие документы на объект <b>{title}</b>:</p>"
            "<table><tr><th>Документ</th><th>Реквизиты</th></tr>"
            "<tr><td>Договор аренды земельного участка</td><td>№ 3-114 от 12.03.2025, срок 5 лет</td></tr>"
            "<tr><td>Технический паспорт объекта</td><td>№ 2025-ТП-0412</td></tr>"
            "<tr><td>Архитектурно-планировочное задание</td><td>№ APZ-2025-118</td></tr></table>"
            "<p>Копии заверены электронной цифровой подписью заявителя в установленном порядке.</p>"
        )
    if key == "project":
        return (
            f"<p>Проектная документация по объекту <b>{title}</b>. Состав комплекта:</p>"
            "<table><tr><th>Раздел</th><th>Обозначение</th><th>Листов</th></tr>"
            "<tr><td>Архитектурные решения (АР)</td><td>АР-01.2026</td><td>48</td></tr>"
            "<tr><td>Конструктивные решения (КР)</td><td>КР-02.2026</td><td>64</td></tr>"
            "<tr><td>Инженерные сети</td><td>ИС-03.2026</td><td>36</td></tr>"
            "<tr><td>Пожарная безопасность</td><td>ПБ-04.2026</td><td>18</td></tr></table>"
            "<p>В комплект входят пояснительные записки, схемы, чертежи и ведомости.</p>"
        )
    if key == "explanation":
        return (
            f"<p>Пояснительная записка к проектной документации по объекту <b>{title}</b>.</p>"
            "<p>Общие сведения об объекте, районе строительства, принятых архитектурных и конструктивных "
            "решениях, инженерном оборудовании, соответствии требованиям технических регламентов.</p>"
            "<p>Площадь застройки: 1 840 м². Этажность: 9. Степень огнестойкости: II. Класс конструктивной "
            "пожарной опасности: С1. Ответственные конструкции: монолитный железобетонный каркас.</p>"
        )
    if key == "survey":
        return (
            f"<p>Отчёт об инженерно-геологических изысканиях по объекту <b>{title}</b>.</p>"
            "<table><tr><th>Изыскание</th><th>Заключение</th></tr>"
            "<tr><td>Геологические</td><td>ИГЭ-1 суглинки, ИГЭ-2 песок средней крупности; грунтовые воды 3,2 м</td></tr>"
            "<tr><td>Геодезические</td><td>Топографический план М 1:500</td></tr>"
            "<tr><td>Экологические</td><td>Фоновые концентрации в пределах нормы</td></tr></table>"
            "<p>Отчёт утверждён главным инженером проекта и представлен в электронном виде.</p>"
        )
    return (
        f"<p>Дополнительные материалы по объекту <b>{title}</b>:</p>"
        "<p>Письма согласования, технические условия, расчёты и иные материалы, приложенные заказчиком.</p>"
    )


def seed_if_empty() -> bool:
    conn = core.connect()
    try:
        if core.scalar(conn, "SELECT COUNT(*) FROM users"):
            return False
        _seed(conn)
        return True
    finally:
        conn.close()


def _seed(conn) -> None:
    now = core.now_utc()

    # --- tenants & customer orgs ---
    conn.execute(
        """INSERT INTO tenants(id, name, bin, city, status, specialization, signer_name, phone, email, created_at)
           VALUES (1, 'ТОО «Эксперт-КВЭ»', '123456789012', 'г. Алматы', 'active',
                   'Комплексная вневедомственная экспертиза', 'Серик Ахметов', '+7 (727) 250-11-22',
                   'info@expert-kve.kz', ?)""",
        (now,),
    )
    conn.execute(
        """INSERT INTO tenants(id, name, bin, city, status, specialization, signer_name, phone, email, created_at)
           VALUES (2, 'ТОО «СтройЭкспертиза»', '987654321098', 'г. Астана', 'active',
                   'Экспертиза строительных проектов', 'Тимур Ким', '+7 (717) 270-33-44',
                   'info@stroyexp.kz', ?)""",
        (now,),
    )
    conn.execute(
        """INSERT INTO customer_orgs(id, name, bin, address, director, phone, email)
           VALUES (1, 'ТОО «Астана-Стройпроект»', '987654321098', 'г. Астана, ул. Достык, 5, офис 410',
                   'Асель Нурланова', '+7 (717) 255-66-77', 'office@astana-sp.kz')"""
    )

    def add_user(username, full_name, role, portal, party=None, tenant_id=None, customer_org_id=None,
                 position=None, phone=None):
        email = f"{username}@demo.kz"
        serial = hashlib.sha1(username.encode()).hexdigest()[:16].upper()
        cur = conn.execute(
            """INSERT INTO users(username, full_name, role, portal, party, tenant_id, customer_org_id, position,
               email, phone, cert_serial, cert_issuer, cert_valid_to, is_demo)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,1)""",
            (username, full_name, role, portal, party, tenant_id, customer_org_id, position, email, phone,
             serial, "НУЦ РК", "2027-06-30"),
        )
        return core.get_user(conn, cur.lastrowid)

    customer = add_user("customer", "Асель Нурланова", "customer", "customer", "customer", None, 1,
                        "Главный инженер проекта", "+7 (701) 111-22-33")
    customer2 = add_user("customer2", "Дамир Смагулов", "customer", "customer", "customer", None, 1,
                         "Руководитель проектов", "+7 (701) 111-22-44")
    lead1 = add_user("lead1", "Ерлан Сапаров", "team_lead", "executor", "executor", 1, None,
                     "Руководитель экспертной группы")
    expert1 = add_user("expert1", "Данияр Оспанов", "expert", "executor", "executor", 1, None,
                       "Эксперт по конструктивным решениям")
    expert2 = add_user("expert2", "Мадина Бекова", "expert", "executor", "executor", 1, None,
                       "Эксперт по архитектурным решениям")
    signer1 = add_user("signer1", "Серик Ахметов", "signer", "executor", "executor", 1, None,
                       "Подписант организации")
    add_user("admin1", "Айгуль Жумабаева", "tenant_admin", "executor", "executor", 1, None,
             "Администратор экспертной организации")
    lead2 = add_user("lead2", "Нурлан Абишев", "team_lead", "executor", "executor", 2, None,
                     "Руководитель экспертной группы")
    add_user("expert3", "Алия Сеитова", "expert", "executor", "executor", 2, None, "Эксперт-архитектор")
    signer2 = add_user("signer2", "Тимур Ким", "signer", "executor", "executor", 2, None,
                       "Подписант организации")
    add_user("admin2", "Салтанат Ибраева", "tenant_admin", "executor", "executor", 2, None,
             "Администратор экспертной организации")
    add_user("operator", "Асель Каримова", "operator_admin", "staff", "staff", None, None,
             "Администратор оператора")
    support = add_user("support", "Олжас Муканов", "support", "staff", "staff", None, None,
                       "Специалист техподдержки")
    auditor = add_user("auditor", "Айдар Сулейменов", "auditor", "staff", "staff", None, None,
                       "Аудитор безопасности")
    conn.commit()

    # --- helpers ---
    def upload_required(app, user, include_additional=True):
        for req in core.REQUIREMENTS:
            if not req["required"]:
                continue
            body = req_body(req["key"], app)
            content = _doc(req["title"], body)
            flows.upload_document(conn, app, user, req["key"], f"{req['key']}.html", "text/html", content)
        if include_additional:
            content = _doc("Дополнительные материалы", req_body("additional", app))
            flows.upload_document(conn, app, customer, "additional", "dopolnitelnye-materialy.html",
                                  "text/html", content)

    def new_app(user, tenant_id, title, object_name, address, expertise, region, amount, description):
        return flows.create_application(conn, user, {
            "tenant_id": tenant_id, "title": title, "object_name": object_name,
            "object_address": address, "expertise_type": expertise, "region_code": region,
            "amount": amount, "description": description,
        })

    def sign_all(conn_app, reqs_filter=None):
        for r in core.get_requests(conn, conn_app["id"]):
            if r["status"] != "pending":
                continue
            if reqs_filter and not reqs_filter(r):
                continue
            signer_user = core.get_user(conn, r["signer_user_id"])
            if signer_user:
                flows.sign_request(conn, signer_user, r)

    # --- 1. SUBMITTED: awaiting completeness review ---
    app1 = new_app(
        customer, 1, "Жилой комплекс «Нұрлы Тау», блок Б",
        "ЖК «Нұрлы Тау», блок Б (9 этажей, 180 квартир)",
        "г. Астана, район Есиль, ул. Кабанбай батыра, 42", "construct", "AST", "4850000",
        "Комплексная экспертиза конструктивных и архитектурных решений жилого комплекса.",
    )
    upload_required(app1, customer)
    flows.submit_application(conn, app1, customer)

    # --- 2. CONTRACT_SIGNING: waiting for customer signature (order 1) ---
    app2 = new_app(
        customer, 1, "Реконструкция бизнес-центра «Алма-Плаза»",
        "БЦ «Алма-Плаза», реконструкция с надстройкой 3 этажей",
        "г. Алматы, Алмалинский район, пр. Абылай хана, 115", "arch", "ALM", "6200000",
        "Реконструкция существующего бизнес-центра с изменением объёмно-планировочных решений.",
    )
    upload_required(app2, customer)
    flows.submit_application(conn, app2, customer)
    flows.completeness_decision(conn, app2, lead1, "accept", "")

    # --- 3. IN_PROGRESS: remarks open/answered/closed + chat ---
    app3 = new_app(
        customer, 1, "Школа на 1200 мест, г. Шымкент",
        "Средняя общеобразовательная школа на 1200 мест",
        "г. Шымкент, Енбекшинский район, мкр. Нурсат, участок 14", "construct", "SHY", "7800000",
        "Строительство школы с бассейном и спортивным блоком. Экспертиза КР и АР.",
    )
    upload_required(app3, customer)
    flows.submit_application(conn, app3, customer)
    flows.completeness_decision(conn, app3, lead1, "accept", "")
    sign_all(app3)
    app3 = core.get_app(conn, app3["id"])
    docs3 = core.get_documents(conn, app3["id"])
    project_doc = next((d for d in docs3 if d["requirement_key"] == "project"), None)
    project_doc_id = project_doc["id"] if project_doc else None
    r1 = flows.add_remark(conn, app3, expert1, {
        "title": "Ширина лестничных маршей менее нормативной",
        "description": "На листе 12 (АР) ширина маршей основного входа указана 1,05 м при требуемой не менее 1,2 м.",
        "severity": "high", "section_ref": "АР, лист 12", "due_days": 7, "document_id": project_doc_id,
    })
    r2 = flows.add_remark(conn, app3, expert1, {
        "title": "Не представлены расчёты на прогрессирующее обрушение",
        "description": "В разделе КР отсутствуют расчёты на устойчивость здания при локальном разрушении.",
        "severity": "critical", "section_ref": "КР, раздел 4", "due_days": 10, "document_id": project_doc_id,
    })
    r3 = flows.add_remark(conn, app3, expert2, {
        "title": "Уточнить класс бетона в ведомости",
        "description": "В ведомости конструкций указан класс бетона B20 и B25 для однотипных колонн.",
        "severity": "normal", "section_ref": "КР, ведомость КЖ-1", "due_days": 5, "document_id": project_doc_id,
    })
    remark2 = core.row(conn, "SELECT * FROM remarks WHERE id=?", (r2,))
    flows.respond_remark(
        conn, app3, customer, remark2,
        "Расчёты на прогрессирующее обрушение добавлены в версию 2 документа (листы 65–72).",
        file=("raschet-progressiruyushchee-obrushenie.html", "text/html",
              _doc("Расчёт на прогрессирующее обрушение",
                   "<p>Проверочный расчёт выполнен для сценариев локального разрушения колонн и перекрытий. "
                   "Коэффициент использования несущей способности — 0,87.</p>")),
    )
    remark3 = core.row(conn, "SELECT * FROM remarks WHERE id=?", (r3,))
    flows.respond_remark(conn, app3, customer, remark3,
                         "Принято: класс бетона приведён к B25 для всех колонн, ведомость КЖ-1 исправлена.")
    remark3 = core.row(conn, "SELECT * FROM remarks WHERE id=?", (r3,))
    flows.decide_remark(conn, app3, expert2, remark3, "accept", "")
    flows.post_chat_message(conn, app3, customer, "Добрый день! Направили обновлённый комплект по замечаниям.")
    flows.post_chat_message(conn, app3, expert1, "Здравствуйте, Асель! Приняли, посмотрим расчёты в течение рабочего дня.")
    flows.post_chat_message(conn, app3, customer, "Уточнение по расчётам — схема из пояснительной записки.",
                            file=("shema.png", "image/png", PNG_1PX))
    flows.post_chat_message(conn, app3, expert1, "Спасибо! Замечание по расчётам примем после проверки версии 2.")

    # --- 4. ACT_SIGNING: act waiting for executor signer (order 1) ---
    app4 = new_app(
        customer, 1, "Инженерные сети ЖК «Сарыарқа»",
        "ЖК «Сарыарқа», наружные сети водоснабжения и канализации",
        "г. Қарағанды, район Казыбек би, ул. Муканова, 7", "eng", "KAR", "5400000",
        "Экспертиза разделов водоснабжения, канализации и теплоснабжения.",
    )
    upload_required(app4, customer)
    flows.submit_application(conn, app4, customer)
    flows.completeness_decision(conn, app4, lead1, "accept", "")
    sign_all(app4, lambda r: r["package_type"] == "contract")
    app4 = core.get_app(conn, app4["id"])
    flows.generate_conclusion(conn, app4, lead1)
    sign_all(app4, lambda r: r["package_type"] == "conclusion")
    app4 = core.get_app(conn, app4["id"])
    flows.complete_work(conn, app4, lead1)

    # --- 5. DRAFT (customer2) ---
    app5 = new_app(
        customer2, 1, "Складской комплекс класса А, г. Астана",
        "Складской комплекс класса А, 2 очереди строительства",
        "г. Астана, промзона, ул. Алаш, 1/3", "construct", "AST", "3200000",
        "Черновик заявки: ожидаются проектная документация и отчёт по изысканиям.",
    )
    for key in ("application", "ownership"):
        req = core.REQ_BY_KEY[key]
        flows.upload_document(conn, app5, customer2, key, f"{key}.html", "text/html",
                              _doc(req["title"], req_body(key, app5)))

    # --- 6. CLOSED (tenant 2, fully signed) ---
    app6 = new_app(
        customer, 2, "Административное здание, г. Астана",
        "Административное здание с подземной автостоянкой",
        "г. Астана, район Алматы, ул. Жубанова, 20", "arch", "AST", "4100000",
        "Комплексная экспертиза архитектурных решений здания.",
    )
    upload_required(app6, customer)
    flows.submit_application(conn, app6, customer)
    flows.completeness_decision(conn, app6, lead2, "accept", "")
    sign_all(app6, lambda r: r["package_type"] == "contract")
    app6 = core.get_app(conn, app6["id"])
    flows.generate_conclusion(conn, app6, lead2)
    sign_all(app6, lambda r: r["package_type"] == "conclusion")
    app6 = core.get_app(conn, app6["id"])
    flows.complete_work(conn, app6, lead2)
    sign_all(app6, lambda r: r["package_type"] == "act")

    # --- 7. COMPLETENESS_REWORK ---
    app7 = new_app(
        customer, 1, "Многофункциональный центр «Астана Хаб», корпус 2",
        "МФЦ «Астана Хаб», корпус 2, переменная этажность 7–12 этажей",
        "г. Астана, район Есиль, пр. Мәңгілік Ел, 55/8", "arch", "AST", "6700000",
        "Экспертиза архитектурно-планировочных решений и фасадов.",
    )
    upload_required(app7, customer)
    flows.submit_application(conn, app7, customer)
    flows.completeness_decision(
        conn, app7, lead1, "rework",
        "Уточните фактический адрес объекта и приложите актуальную редакцию отчёта об инженерных изысканиях.",
    )

    # --- backdate some timestamps for a realistic look ---
    def set_times(app_id, created=None, updated=None, submitted=None, accepted=None, closed=None):
        fields, values = [], []
        for col, val in (("created_at", created), ("updated_at", updated), ("submitted_at", submitted),
                         ("accepted_at", accepted), ("closed_at", closed)):
            if val:
                fields.append(f"{col}=?")
                values.append(val)
        if fields:
            values.append(app_id)
            conn.execute(f"UPDATE applications SET {', '.join(fields)} WHERE id=?", values)

    set_times(app1["id"], core.iso_local(2026, 12, 16, 10, 15), core.iso_local(2026, 12, 17, 11, 30),
              core.iso_local(2026, 12, 17, 11, 30))
    set_times(app2["id"], core.iso_local(2026, 12, 15, 9, 40), core.iso_local(2026, 12, 17, 16, 5),
              core.iso_local(2026, 12, 16, 12, 10), core.iso_local(2026, 12, 17, 16, 5))
    set_times(app3["id"], core.iso_local(2026, 12, 1, 9, 0), core.iso_local(2026, 12, 17, 14, 22),
              core.iso_local(2026, 12, 2, 10, 30), core.iso_local(2026, 12, 3, 15, 0))
    set_times(app4["id"], core.iso_local(2026, 11, 20, 11, 0), core.iso_local(2026, 12, 16, 18, 40),
              core.iso_local(2026, 11, 21, 9, 20), core.iso_local(2026, 11, 22, 12, 0))
    set_times(app5["id"], core.iso_local(2026, 12, 18, 9, 10), core.iso_local(2026, 12, 18, 9, 25))
    set_times(app6["id"], core.iso_local(2026, 11, 5, 10, 0), core.iso_local(2026, 12, 10, 17, 15),
              core.iso_local(2026, 11, 5, 14, 0), core.iso_local(2026, 11, 6, 11, 0), core.iso_local(2026, 12, 10, 17, 15))
    set_times(app7["id"], core.iso_local(2026, 12, 14, 13, 0), core.iso_local(2026, 12, 17, 10, 5),
              core.iso_local(2026, 12, 16, 15, 45))

    # --- support tickets ---
    t1 = flows.create_ticket(conn, customer, {
        "subject": "Не отображается новая версия проектной документации",
        "category": "documents", "priority": "normal",
        "description": "После загрузки версии 2 проектной документации в карточке заявки в просмотрщике "
                       "по-прежнему открывается версия 1. Прошу помочь разобраться.",
        "application_id": app3["id"],
    })
    t1_row = core.row(conn, "SELECT * FROM tickets WHERE id=?", (t1,))
    flows.post_ticket_message(conn, t1_row, support,
                              "Здравствуйте! Подскажите, пожалуйста, номер версии и время загрузки — проверим кэш просмотрщика.")
    flows.post_ticket_message(conn, t1_row, support,
                              "Внутренняя заметка: похоже на проблему инвалидации кэша CDN. Заведена задача DEV-2418.",
                              internal=True)

    t2 = flows.create_ticket(conn, customer, {
        "subject": "Ошибка таймаута при подписании договора через NCALayer",
        "category": "auth_ecp", "priority": "high",
        "description": "При подписании договора по заявке на этапе выбора сертификата NCALayer выдаёт «Превышено время ожидания». "
                       "Повторная попытка не помогает.",
        "application_id": app2["id"],
    })
    t2_row = core.row(conn, "SELECT * FROM tickets WHERE id=?", (t2,))
    # Active grant for ticket 1 (approved by customer) -> support sees app3 context
    g1 = flows.request_grant(conn, t1_row, support, "Нужно проверить версии документа в карточке заявки", 72)
    g1_row = core.row(conn, "SELECT * FROM access_grants WHERE id=?", (g1,))
    flows.decide_grant(conn, g1_row, customer, "approve")
    # Pending grant for ticket 2 (customer can approve in UI)
    g2 = flows.request_grant(conn, t2_row, support, "Нужно проверить статус договора и параметры запроса на подпись", 24)

    # --- integration: failed/pending outbox demo ---
    app2_row = core.get_app(conn, app2["id"])
    app4_row = core.get_app(conn, app4["id"])
    event_id = hashlib.sha256(b"demo-sync-app4").hexdigest()[:32]
    cur = conn.execute(
        """INSERT INTO outbox_events(event_id, event_type, application_id, public_number, payload, status,
           attempts, last_error, created_at) VALUES (?,?,?,?,?,?,?,?,?)""",
        (event_id, "application.status.sync", app4_row["id"], app4_row["public_number"],
         '{"status":"ACT_SIGNING","target":"egov.gateway.kz"}', "pending", 0, None,
         core.iso_local(2026, 12, 16, 18, 41)),
    )
    ev_pending = cur.lastrowid
    event_id2 = hashlib.sha256(b"demo-sync-app6").hexdigest()[:32]
    cur2 = conn.execute(
        """INSERT INTO outbox_events(event_id, event_type, application_id, public_number, payload, status,
           attempts, last_error, created_at) VALUES (?,?,?,?,?,?,?,?,?)""",
        (event_id2, "application.status.sync", app6["id"], app6["public_number"],
         '{"status":"CLOSED","target":"egov.gateway.kz"}', "failed", 3,
         "HTTP 503 Service Unavailable (egov.gateway.kz)", core.iso_local(2026, 12, 10, 17, 16)),
    )
    ev_failed = cur2.lastrowid
    conn.execute(
        """INSERT INTO integration_errors(direction, outbox_event_id, application_id, error_code, error_text,
           retryable, attempt_no, created_at) VALUES (?,?,?,?,?,?,?,?)""",
        ("out", ev_failed, app6["id"], "GATEWAY_503", "HTTP 503 Service Unavailable (egov.gateway.kz)", 1, 3,
         core.iso_local(2026, 12, 10, 17, 16)),
    )
    conn.commit()
    core.insert_audit(conn, None, "integration.delivery.failed", "outbox_event", ev_failed, app6["id"], None,
                      outcome="failure", details={"error": "GATEWAY_503", "attempts": 3})
    core.insert_audit(conn, None, "demo.seed", "system", 1, None, None,
                      details={"applications": 7, "tickets": 2})
    conn.commit()
