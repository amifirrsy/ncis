# 03. API, ЭЦП и документы

## 1. Соглашения API

- **Стиль:** REST/JSON, base path `/api/v1`, OpenAPI 3.1 как источник истины для контрактов; WebSocket/SSE — для чата и уведомлений.
- **Аутентификация:** сессия BFF в cookie `__Host-ncis_sid` (`HttpOnly`, `Secure`, `SameSite=Lax`, `Path=/`), отдельные host-only cookie для контуров `customer`, `executor`, `staff`. Для state-changing запросов — CSRF-заголовок `X-CSRF-Token` (double-submit) + проверка `Origin`. Bearer-токены для внешних интеграций не используются; госшлюз — mTLS + подпись сообщений.
- **Контекст доступа:** `portal`, `active_scope`, `user_id` определяются сервером из сессии. Заголовки `X-Tenant-Id`/`X-Customer-Id` не являются источником прав; их подмена игнорируется. Смена области — только через `/auth/context/switch` с проверкой роли (и step-up MFA при переходе в привилегированный контур).
- **Идемпотентность:** `Idempotency-Key` обязателен для `POST` создания заявки, подачи, генерации документов, создания запросов на подпись, подписания, отправки сообщений (дополнительно `client_msg_id`), создания тикетов. Повтор с тем же ключом и телом возвращает исходный результат; с другим телом — `409 IDEMPOTENCY_CONFLICT`. Ключи хранятся 24 ч (минимум).
- **Оптимистическая блокировка:** изменяемые ресурсы (`applications`, `contracts`, `acts`, `support_tickets`) содержат `row_version`; `PATCH`/действия требуют `If-Match: "<row_version>"` или поле `row_version`. Конфликт — `412 PRECONDITION_FAILED` с актуальной версией в теле.
- **Форматы:** даты `YYYY-MM-DD`, моменты времени ISO 8601 UTC (`2026-12-18T09:30:00Z`), клиент отображает в `Asia/Almaty`; деньги `{amount: "1250000.00", currency: "KZT"}`, строки; ИИН/БИН — 12 цифр, в ответах маскируются, кроме случаев, когда пользователь — владелец данных и запросил полные реквизиты (аудит просмотра).
- **Локализация:** `Accept-Language: ru` или `kk` (fallback `ru`); ошибки содержат `code` (машиночитаемый) + локализованные `title`/`detail`. Справочники возвращают `name_ru`/`name_kk`; клиент выбирает по locale.
- **Пагинация:** курсорная: `?limit=50&cursor=...` → `{items: [...], next_cursor: "..."}`; для аудита — дополнительно `total` запрещён (дорого), счётчики — отдельным endpoint/агрегатом.
- **Ошибки:** `application/problem+json` (RFC 9457): `type`, `title`, `status`, `detail`, `instance`, `code`, `request_id`, `errors: [{field, code, message}]`.
- **Загрузка файлов:** двухфазная (см. разд. 4): `POST /uploads` → presigned PUT в S3 → `POST /uploads/{upload_id}/complete`.
- **Лимиты:** rate limit по пользователю/IP/ключу (auth — 10/мин, подпись — 20/мин, загрузка — 30/мин, сообщения — 60/мин); `429 RATE_LIMITED` + `Retry-After`.
- **Версионирование API:** `/api/v1`; обратно несовместимые изменения — `/api/v2` с периодом параллельной поддержки.

## 2. Каталог ключевых эндпоинтов

Сокращения ролей: `C` — заказчик, `E` — сотрудник тенанта (по правам роли), `TL` — руководитель группы, `TA` — админ тенанта, `S` — подписант, `OP` — админ оператора, `AUD` — аудитор, `SUP` — техподдержка. «Scoped» — доступ только к объектам своей области (tenant/customer/участие/грант), иначе `404`.

### 2.1. Аутентификация, ЭЦП, сессии, MFA

| Метод | Путь | Назначение | Доступ |
|---|---|---|---|
| POST | `/auth/ecp/challenges` | Выдать одноразовый nonce и signing intent для входа/привязки сертификата | Public / auth |
| POST | `/auth/ecp/login` | Проверить CMS-подпись, войти; вернуть сессию, `mfa_token` или `registration_token` | Public |
| POST | `/auth/registrations/customer` | Завершить регистрацию заказчика (ФЛ/ЮЛ) по `registration_token` | Public (токен) |
| POST | `/auth/mfa/verify` | Подтвердить второй фактор по `mfa_token` | Public (токен) |
| GET | `/auth/me` | Профиль, активный контекст, роли, права, признаки MFA, CSRF-токен | Auth |
| POST | `/auth/logout` | Завершить сессию, отозвать refresh | Auth |
| POST | `/auth/refresh` | Ротация сессии | Auth (refresh cookie) |
| GET | `/auth/sessions` | Список активных сессий | Auth |
| DELETE | `/auth/sessions/{id}` | Отозвать сессию | Auth (свои) |
| POST | `/auth/context/switch` | Переключить контекст/область (с step-up при необходимости) | Auth |
| POST | `/auth/step-up` | Повторное подтверждение MFA для чувствительных операций | Auth |
| GET/POST | `/me/certificates` | Список / привязка нового сертификата ЭЦП | Auth |
| GET/POST | `/auth/mfa/factors` | Список / начать подключение TOTP или WebAuthn | Auth |
| POST | `/auth/mfa/factors/{id}/verify` | Подтвердить фактор (enrollment) | Auth |
| DELETE | `/auth/mfa/factors/{id}` | Отключить фактор (нельзя отключить последний обязательный) | Auth + step-up |
| GET | `/me/consents`; POST `/me/consents` | Согласия на обработку ПДн | Auth |
| GET/POST | `/verify` (и `POST /cms/verify` — внутренний вызов NCANode) | Ручная проверка CMS-подписи через NCANode; аудит `signature.verify` (демо-эндпоинт, см. разд. 6.4) | Auth |

### 2.2. Профили, заказчики, исполнители

| Метод | Путь | Назначение | Доступ |
|---|---|---|---|
| GET/PATCH | `/me/profile` | ФИО, контакты, язык | Auth |
| GET/PUT | `/me/customer-profile` | Профиль ФЛ (ИИН, реквизиты, контакты) | C |
| GET/POST | `/me/customer-orgs` | Список / создание организации-заказчика (ЮЛ) | C |
| GET/PATCH | `/customer-orgs/{org_id}` | Реквизиты, адреса, банковские данные | C (owner), OP |
| GET/POST | `/customer-orgs/{org_id}/members` | Представители организации, приглашения | C (owner) |
| DELETE | `/customer-orgs/{org_id}/members/{user_id}` | Отозвать представителя | C (owner) |
| POST | `/onboarding/executor-requests` | Заявка на подключение экспертной организации | Auth (ФЛ/ЮЛ) |
| GET | `/executor/org` | Профиль тенанта | E (scoped) |
| PATCH | `/executor/org` | Реквизиты, описание, специализации, логотип | TA |
| GET/POST | `/executor/employees` | Сотрудники и приглашения | TA |
| PATCH/DELETE | `/executor/employees/{id}` | Изменение статуса/увольнение (с отзывом ролей и сессий) | TA |
| GET/POST | `/executor/experts` | Реестр экспертов | TA, TL |
| GET/PATCH | `/executor/experts/{id}` | Карточка эксперта | TA, TL |
| GET/POST | `/executor/experts/{id}/attestations` | Аттестаты эксперта | TA |
| PATCH | `/executor/experts/{id}/attestations/{att_id}` | Статус/срок/скан | TA |
| GET/POST | `/executor/experts/{id}/competencies` | Компетенции | TA |
| GET | `/customer/org/deal-history`; `/executor/deal-history` | История сделок (проекция) | C / E (scoped) |
| GET | `/executors` | Публичный каталог активных исполнителей (для выбора) | C, Public (ограниченно) |

### 2.3. Заявки, поиск, комплектность, команда, замечания

| Метод | Путь | Назначение | Доступ |
|---|---|---|---|
| POST | `/applications` | Создать черновик; присвоить `public_number` | C, OP |
| GET | `/applications` | Список с фильтрами (см. ниже) | Auth (scoped) |
| GET | `/applications/by-number/{number}` | **Быстрый поиск заявки по индивидуальному номеру** | Auth (scoped), `404` если вне области |
| GET | `/search/quick?q=` | Групповой быстрый поиск: заявки по номеру, тикеты (для staff), пользователи (для OP/SUP) | Auth (scoped) |
| GET | `/applications/{id}` | Карточка заявки: статус, стороны, суммы, сроки, подстатусы, доступные действия | Auth (scoped) |
| PATCH | `/applications/{id}` | Изменить черновик / заявку в доработке | C (владелец), OP |
| POST | `/applications/{id}/submit` | Подать заявку; зафиксировать снимок требований | C |
| POST | `/applications/{id}/cancel` | Отменить заявку с причиной | C, OP |
| POST | `/applications/{id}/assign-executor` | Переназначить исполнителя до приёмки (с причиной) | OP |
| GET | `/applications/{id}/checklist` | Чек-лист: требования × фактические документы × статусы | Auth (scoped) |
| GET | `/applications/{id}/timeline` | Бизнес-таймлайн (статусы, подписи, документы, ключевые события) | Auth (scoped) |
| GET | `/applications/{id}/participants` | Участники и их роли | Auth (scoped) |
| GET/POST | `/applications/{id}/completeness-checks` | История / новая проверка комплектности (`accepted`/`needs_rework`/`rejected`) | E: TL, TA |
| POST | `/applications/{id}/team` | Сформировать команду (руководитель, эксперты, подписант) | TL, TA |
| GET | `/applications/{id}/team` | Команда, компетенции, предупреждения об аттестатах | E (scoped) |
| PATCH | `/applications/{id}/team` | Изменить состав до/во время работы (с причиной) | TL, TA |
| POST | `/applications/{id}/complete` | Завершить работы: проверить замечания/заключение, создать АВР, перейти в `ACT_SIGNING` | TL |
| GET/POST | `/applications/{id}/remarks` | Список / создание замечания | E (команда) |
| GET/PATCH | `/remarks/{id}` | Карточка / редактирование открытого замечания (до ответа) | E (автор/TL) |
| POST | `/remarks/{id}/responses` | Ответ заказчика (комментарий + новая версия документа) | C, E (уточнение) |
| POST | `/remarks/{id}/decision` | Решение эксперта по ответу (`accepted`/`rejected`) | E (автор/TL) |
| GET/POST | `/applications/{id}/reviews` | Текущий/новый цикл заключения | E (команда) |
| POST | `/reviews/{id}/generate-conclusion` | Сгенерировать PDF заключения по шаблону и создать запросы на подпись | TL, E |
| GET | `/reviews/{id}` | Статус заключения и подписей | E (scoped) |

**Фильтры `GET /applications`:**

`q` (поиск по номеру/названию/объекту/участникам), `number`, `status` (можно несколько), `date_from`, `date_to`, `date_field` (`created_at`, `submitted_at`, `closed_at`, `deadline_at`), `tenant_id` (только OP; для тенанта игнорируется/фиксируется), `customer_org_id`, `participant_user_id`, `expert_user_id`, `expertise_type_id`, `region_code`, `doc_type` (код типа документа), `has_docs` (`true/false`), `overdue` (`true/false`), `sort` (`updated_at`, `created_at`, `deadline_at`, `-updated_at`), `cursor`, `limit`. Неизвестный фильтр → `400 VALIDATION_ERROR`; попытка выйти за область → пустой результат либо `403` на конкретный объект.

### 2.4. Документы, версии, загрузка

| Метод | Путь | Назначение | Доступ |
|---|---|---|---|
| POST | `/uploads` | Инициировать загрузку: `{purpose, file_name, mime_type, size_bytes, sha256, context}` → `{upload_id, put_url, headers, expires_at}` | Auth (по purpose) |
| POST | `/uploads/{upload_id}/complete` | Завершить загрузку: сервер проверяет объект, запускает антивирус, создаёт артефакт | Auth (владелец upload) |
| GET | `/uploads/{upload_id}` | Статус загрузки/сканирования | Auth (владелец) |
| POST | `/applications/{id}/documents` | Прикрепить загруженный файл как документ заявки: `{upload_id, doc_type_id, requirement_id?, title, stage}` | C (DRAFT/REWORK), E (work) |
| GET | `/applications/{id}/documents` | Документы заявки с версиями, подписями и статусами | Auth (scoped) |
| GET | `/documents/{id}` | Карточка документа, текущая версия, история | Auth (scoped) |
| GET | `/documents/{id}/versions` | Все версии (обратный хронологический порядок) | Auth (scoped) |
| POST | `/documents/{id}/versions` | Новая версия из загруженного `upload_id` (причина/комментарий) | C/E по этапу |
| GET | `/document-versions/{id}` | Метаданные версии: SHA-256, размер, MIME, скан, подписи | Auth (scoped) |
| GET | `/document-versions/{id}/download-url` | Presigned URL на скачивание (только `clean`, TTL 60–300 с) | Auth (scoped), аудит скачивания |
| GET | `/document-versions/{id}/verify` | Отчёт проверки подписей версии (для UI/скачивания) | Auth (scoped) |
| POST | `/documents/{id}/archive` | Пометить документ архивным (не удаляет версии) | E (TA/TL), OP |

### 2.5. Договоры, приложения, АВР, подпись

| Метод | Путь | Назначение | Доступ |
|---|---|---|---|
| GET | `/applications/{id}/contracts` | Договоры и приложения по заявке | Auth (scoped) |
| POST | `/applications/{id}/contracts` | Сформировать комплект договора (если ещё не создан) | TL, TA |
| GET | `/contracts/{id}` | Карточка договора: сумма, сроки, комплект документов, подписи | Auth (scoped) |
| POST | `/contracts/{id}/regenerate` | Перегенерировать комплект (новая версия) с причиной; отменить старые pending-запросы | TL, TA |
| POST | `/contracts/{id}/terminate` | Прекратить договор (только с заявкой в `CANCELLED`) | OP |
| GET | `/applications/{id}/acts` | АВР по заявке | Auth (scoped) |
| POST | `/applications/{id}/acts` | Сформировать АВР (альтернатива `/complete`) | TL |
| GET | `/acts/{id}` | Карточка АВР | Auth (scoped) |
| POST | `/acts/{id}/regenerate` | Перегенерировать АВР (после отказа/исправлений) | TL, TA |
| POST | `/acts/{id}/withdraw` | Отозвать АВР до подписания, вернуть заявку в работу | TL |
| GET | `/signature-requests` | Очередь подписи: `status`, `party`, `application_id`, `assigned_to_me` | Auth (scoped) |
| GET | `/signature-requests/{id}` | Карточка запроса: документ, версия, SHA-256, роль, порядок, статус | Auth (scoped) |
| POST | `/signature-requests/{id}/challenge` | Получить signing intent для ЭЦП (nonce, SHA-256, срок) | Назначенный подписант |
| POST | `/signature-requests/{id}/sign` | Отправить CMS-подпись; сервер проверяет и фиксирует | Назначенный подписант |
| POST | `/signature-requests/{id}/decline` | Отказ от подписания с обязательной причиной | Назначенный подписант |
| GET | `/templates` | Доступные шаблоны (платформенные + тенанта) | TA, OP |
| POST | `/admin/templates` | Загрузить шаблон, валидировать плейсхолдеры | OP (платформенные), TA (тенантские) |
| POST | `/admin/templates/{id}/activate` | Активировать версию шаблона | OP / TA |

### 2.6. Чаты и вложения

| Метод | Путь | Назначение | Доступ |
|---|---|---|---|
| GET | `/applications/{id}/chat` | Получить/создать тред сделки | Участники заявки |
| GET | `/threads/{thread_id}/messages?before=&limit=50` | История сообщений (курсор) | Члены треда |
| POST | `/threads/{thread_id}/messages` | Отправить сообщение: `client_msg_id`, тип, текст, `attachment_ids`, `reply_to` | Члены треда с `can_write` |
| PATCH | `/messages/{message_id}` | Редактировать собственное текстовое сообщение (окно 15 мин) | Автор |
| DELETE | `/messages/{message_id}` | Мягко удалить собственное сообщение | Автор |
| POST | `/threads/{thread_id}/read` | Отметить прочитанным до сообщения | Члены треда |
| GET | `/threads/{thread_id}/attachments/{attachment_id}/url` | Presigned URL вложения (после проверки) | Члены треда |
| GET | `/ws` (WebSocket) / `GET /threads/{id}/events` (SSE) | События: новые сообщения, статусы, уведомления | Auth |

### 2.7. Техподдержка

| Метод | Путь | Назначение | Доступ |
|---|---|---|---|
| POST | `/support/tickets` | Создать тикет (тема, категория, приоритет, описание, заявка/пользователь, вложения) | Auth |
| GET | `/support/tickets` | Список тикетов: `status`, `priority`, `assignee`, `q`, `my` | Auth (свои) / SUP (все) |
| GET | `/support/tickets/{id}` | Тикет: описание, статус, SLA, linked-объекты, чат, события | Владелец/участник, SUP |
| PATCH | `/support/tickets/{id}` | Назначить исполнителя, сменить приоритет/статус (с проверкой допустимых переходов) | SUP; владелец — закрыть/reopen |
| POST | `/support/tickets/{id}/messages` | Сообщение в чате тикета; `visibility=internal_support` только для SUP | Участники / SUP |
| POST | `/support/tickets/{id}/rate` | Оценка после решения | Автор тикета |
| GET | `/support/tickets/{id}/events` | Журнал событий тикета | Владелец (без internal), SUP |
| POST | `/support/tickets/{id}/access-grants` | Запросить временный доступ к данным пользователя/заявки | SUP |
| GET | `/support/access-grants` | Список запросов/активных грантов | Владелец данных, SUP, OP |
| POST | `/support/access-grants/{id}/approve` | Подтвердить грант (срок, область) | Владелец данных / OP (break-glass) |
| POST | `/support/access-grants/{id}/revoke` | Отозвать грант досрочно | Владелец, SUP, OP |

### 2.8. Аудит, администрирование, интеграция, уведомления

| Метод | Путь | Назначение | Доступ |
|---|---|---|---|
| GET | `/audit/events` | Поиск по журналу аудита (период, действия, субъект, объект, заявка, исход) | AUD, OP |
| GET | `/audit/events/{id}` | Карточка события (redacted payload) | AUD, OP |
| GET | `/audit/verify?from=&to=` | Проверка целостности хеш-цепочки за период | AUD, OP |
| POST/GET | `/audit/exports` | Создать / список выгрузок | AUD, OP |
| GET | `/audit/exports/{id}/download-url` | Скачать выгрузку (TTL, аудит) | AUD, OP |
| GET/POST | `/admin/tenants`; PATCH `/admin/tenants/{id}` | Реестр тенантов; онбординг, статус, приостановка | OP |
| POST | `/admin/tenants/{id}/approve` | Активировать тенанта после модерации | OP |
| GET/POST/PATCH | `/admin/number-masks` | Маски номеров | OP |
| GET/POST/PATCH | `/admin/document-requirement-sets` | Наборы требований и их версии | OP, TA (тенантские) |
| GET/POST/PATCH | `/admin/expertise-types`, `/admin/regions`, `/admin/document-types` | Справочники | OP |
| GET/POST | `/admin/users/{id}/roles` | Выдача/отзыв ролей с областью и сроком | OP (платформа), TA (тенант) |
| POST/GET | `/admin/integration/messages/{id}/retry`; `/admin/integration/outbox` | Ручной повтор / очередь | OP |
| GET | `/admin/integration/errors`; `/admin/integration/receipts`; `/admin/integration/exchange-log` | Журнал ошибок, квитанции, журнал обмена | OP, AUD (read-only) |
| GET | `/admin/feature-flags`; PATCH `/admin/feature-flags/{code}` | Фича-флаги (GIF, eGov Mobile, лимиты) | OP |
| GET | `/me/notifications`; POST `/me/notifications/{id}/read` | Уведомления | Auth |
| GET | `/health/live`, `/health/ready`; `/metrics` (внутр. сеть) | Пробы и метрики | Инфраструктура |

## 3. Аутентификация и регистрация через ЭЦП

### 3.1. Провайдеры и криптографический контур

- **Провайдеры подписи:** `ncalayer` (локальный WebSocket-мост на рабочем месте) и `egov_mobile` (QR/deeplink, подпись на смартфоне). За каждым — адаптер `EcpProvider`; добавление нового провайдера не меняет API.
- **Форматы:** отсоединённая CMS/PKCS#7 (`.sig`/base64), алгоритмы и цепочки — по требованиям НУЦ РК и используемого СКЗИ. Серверный криптомодуль работает в изолированном контейнере/сервисе с сертифицированным криптопровайдером и не имеет доступа к закрытым ключам пользователей.
- **Signing intent (SI)** — каноническая строка, которую подписывает клиент. Она связывает одноразовый nonce, назначение, объект, хеш документа и срок:

```
# Вход / привязка сертификата
NCIS-KVE-AUTH-V1
<challenge_id>
<nonce>
<portal>
<expires_at>

# Подписание документа
NCIS-KVE-SIGN-V1
<challenge_id>
<document_version_id>
<sha256 документной версии>
<signature_request_id>
<expires_at>
```

  Клиент подписывает SI как есть (или его хеш — по правилам провайдера); сервер проверяет CMS над SI и сверяет `signature_request_id`, версию, SHA-256, срок и nonce. Подписать «произвольный хеш», выданный вне системы, нельзя.
- **Nonce:** 32 случайных байта (CSPRNG), в БД — только `SHA-256(nonce)`; TTL 5 минут; одноразовое использование; привязка к сессии (для sign — к пользователю и запросу); IP используется как риск-сигнал, без жёсткой блокировки мобильных сетей. Повторное использование → `401 CHALLENGE_ALREADY_USED`.
- **Часы и метки времени:** допускается расхождение часов клиента ±5 минут; время подписи фиксируется по данным CMS/TSA и серверному времени получения; для долгосрочной проверки запрашивается TSP-токен (RFC 3161) у доверенного источника. Если TSP недоступен, подпись принимается с `timestamp_at=NULL` и серверным `verified_at`; политика может требовать TSA строго.

### 3.2. Сценарий входа

```mermaid
sequenceDiagram
  autonumber
  participant U as Браузер (SPA)
  participant E as NCALayer / eGov Mobile
  participant API as BFF / IAM
  participant DB as ncis_iam
  participant CR as Crypto-сервис (СКЗИ + OCSP/CRL)

  U->>API: POST /auth/ecp/challenges {purpose: login, portal}
  API->>DB: Сохранить auth_challenges (nonce_hash, SI, TTL, portal)
  API-->>U: challenge_id, signing_intent, expires_at, способы подписи
  U->>E: Подписать signing_intent
  E-->>U: CMS-подпись + сертификат
  U->>API: POST /auth/ecp/login {challenge_id, provider, signature}
  API->>CR: Проверить CMS(SI), цепочку, срок, OCSP/CRL, полномочия ключа
  CR-->>API: результат проверки, данные сертификата, штамп времени
  API->>DB: Атомарно погасить challenge, найти/создать user и сертификат
  alt Новый пользователь
    API-->>U: registration_token (TTL 15 мин)
    U->>API: POST /auth/registrations/customer {registration_token, профиль, согласия}
    API-->>U: Сессия заказчика (cookie + CSRF)
  else Требуется MFA (привилегированная роль / staff)
    API-->>U: mfa_token (TTL 5 мин), список факторов
    U->>API: POST /auth/mfa/verify {mfa_token, TOTP/WebAuthn}
    API-->>U: Сессия staff/executor (cookie + CSRF, mfa_verified_at)
  else Обычный вход заказчика
    API-->>U: Сессия (cookie + CSRF, активный контекст)
  end
```

**Проверки на сервере (обязательны все):**

1. `challenge_id` существует, не истёк, не использован, `purpose` и `portal` совпадают; SI побайтно совпадает с сохранённым.
2. CMS корректна, подпись валидна над SI, сертификат входит в цепочку доверенных корней НУЦ РК; проверены `keyUsage`/`extendedKeyUsage` и ограничения политик.
3. Сертификат действителен на момент подписи (не просрочен, не отозван); OCSP — основной канал, CRL — резерв; при `unknown` и строгой политике — отказ `CERT_STATUS_UNKNOWN` с возможностью повтора.
4. Для входа: отпечаток сертификата SHA-256 привязан к активному пользователю; для нового сертификата существующего пользователя — только через подтверждённый вход/step-up и привязку в профиле (защита от подмены сертификата).
5. Для сотрудника платформы: активная роль `support`/`auditor`/`operator_admin` + активный `staff_profiles`; вход в staff-портал без таких ролей запрещён.
6. `mfa_required` вычисляется по всем активным ролям пользователя, а не по выбранному порталу; для привилегированных ролей MFA обязательна всегда, без «запомнить устройство» дольше 12 ч.
7. Погашение challenge и создание сессии — атомарно; неуспешные попытки — в аудит (`auth.login_failed`) с причиной без утечки деталей клиенту.

### 3.3. Регистрация заказчика и исполнителя

- **Заказчик-физлицо:** вход по ЭЦП ФЛ → `registration_token` → `POST /auth/registrations/customer` (`profile_type=individual`, ФИО, ИИН, контакты, язык, согласия) → `customer_profiles.status='active'`, роль `customer` (базовая). ИИН сверяется с сертификатом; при расхождении — `422 IIN_MISMATCH`.
- **Заказчик-ЮЛ:** представитель входит по ЭЦП (ЮЛ или ФЛ с доверенностью). Если сертификат содержит БИН организации — создаётся `customer_orgs` и членство `owner` после проверки БИН; если сертификат личный — загружается доверенность/решение, членство `signer`/`representative` активируется после подтверждения владельцем организации или оператором. Приглашённые представители получают доступ после входа по ЭЦП и принятия приглашения.
- **Экспертная организация:** представитель входит по ЭЦП, включает MFA (TOTP/WebAuthn), подаёт `POST /onboarding/executor-requests` (реквизиты, БИН, специализации, лицензии, эксперты, аттестаты). Оператор проверяет документы и активирует тенанта (`POST /admin/tenants/{id}/approve`); создаётся `executor_orgs.status='active'`, первому представителю выдаётся `tenant_admin` с областью `tenant_id`. Привилегированные роли никогда не выдаются автоматически.
- **Техподдержка/аудитор/оператор:** учётные записи создаёт `operator_admin` (или HR-процесс) с временным доступом; первый вход — ЭЦП + принудительное подключение MFA; до подключения MFA доступ только к экрану настройки MFA.
- **Восстановление доступа:** утеря ЭЦП/смена сертификата — вход по новому сертификату с подтверждением через старую сессию/step-up MFA или обращением в поддержку с видео-идентификацией; смена сертификата — только через `POST /me/certificates` с подписью нового сертификата и подтверждением действующим фактором. Все случаи — в аудит.

### 3.4. Сессии и активный контекст

- Сессия создаётся для конкретного портала и активной области (`scope_type`, `scope_id`). Один пользователь может иметь несколько ролей, но каждая сессия ограничена выбранной областью; переключение области — `POST /auth/context/switch` с проверкой активной роли и step-up MFA для входа в привилегированный контур.
- Cookie разделены по хостам: `customer.*`, `executor.*`, `staff.*` (отдельные поддомены и host-only cookie). CORS не используется (same-origin BFF); CSP строгая, без `unsafe-inline` для скриптов.
- Idle timeout: 30 мин для заказчика/эксперта, 15 мин для staff; абсолютный срок — 12 ч; refresh-токен ротируется при каждом использовании, при обнаружении повторного использования — отзыв всей цепочки сессий и алерт.
- Смена роли/блокировка/увольнение/отзыв гранта → немедленный отзыв затронутых сессий через событие.

## 4. Загрузка файлов, версии и контрольные суммы

### 4.1. Двухфазная загрузка

```mermaid
sequenceDiagram
  autonumber
  participant C as Клиент
  participant API as API
  participant S3 as S3/MinIO (карантин)
  participant SC as Scanner-воркер
  participant DB as ncis_docs / ncis_collab

  C->>API: POST /uploads {purpose, file_name, mime, size, sha256, context}
  API->>API: Проверить права, лимиты, белый список MIME
  API-->>C: upload_id, presigned PUT URL (TTL 15 мин), headers
  C->>S3: PUT файл (Content-Length, Content-Type, checksum)
  C->>API: POST /uploads/{upload_id}/complete {sha256}
  API->>S3: HEAD/GET метаданные, сверить размер и SHA-256
  API->>DB: upload-запись (pending scan), задача сканирования
  API-->>C: 202 {status: scanning}
  SC->>S3: Скачать в песочницу, проверить антивирусом, определить MIME по magic bytes
  alt clean
    SC->>S3: Переместить/скопировать в рабочий префикс (Object Lock)
    SC->>DB: file_scans = clean, upload готов
  else infected / failed
    SC->>S3: Карантин (без выдачи), file_scans = infected/failed
    SC->>DB: upload.status = rejected, аудит
  end
  C->>API: POST /applications/{id}/documents {upload_id, doc_type_id, ...}
  API->>DB: documents + document_versions (v1)
  API-->>C: 201 {document_id, version_id, sha256}
```

**Правила:**

- Presigned URL выдаётся только на `PUT` конкретного ключа с ограничением размера/типа; ключ включает область (`tenant/{tenant_id}/...`, `customer/{customer_id}/...`, `quarantine/{upload_id}/...`). Листинг бакетов запрещён.
- Сервер **всегда** пересчитывает SHA-256 полученного объекта и сравнивает с заявленным; несовпадение → `422 CHECKSUM_MISMATCH`, объект удаляется из карантина. Контрольная сумма также сохраняется в аудите и в подписи (через SI).
- MIME определяется по сигнатуре файла (magic bytes), а не по расширению или заголовку клиента. Белый список: PDF, DOCX, XLSX, PNG, JPEG, MP4 (H.264/AAC), WebM, GIF (только как изображение); для чата — изображения, видео, документы и GIF. SVG, HTML, JS, исполняемые файлы, архивы с исполняемым содержимым, макросы (DOCM/XLSM) блокируются.
- Для изображений и видео: перекодирование/извлечение превью в изолированной песочнице (ffmpeg/ImageMagick с ограничениями CPU/RAM/времени), удаление EXIF/GPS, проверка «decompression bomb»; оригинал при этом можно не хранить для чата (хранится безопасная производная) — решение фиксируется в политике по типу.
- Антивирус: ClamAV + обновляемые сигнатуры; периодически — повторное сканирование архивных файлов; заражённый файл никогда не выдаётся и не участвует в комплектности.
- Квоты: на файл, на заявку, на пользователя/час; превышение → `413`/`429`.

### 4.2. Версии и жизненный цикл документа

- Первая загрузка создаёт `documents` (логический документ) и `document_versions` с `version_no=1`. Повторная загрузка в тот же документ (`POST /documents/{id}/versions`) создаёт версию `N+1`; `documents.current_version_id` переводится на неё; предыдущая версия остаётся доступной.
- Версия неизменяема: запрещены `UPDATE`/`DELETE`; файл в S3 получает Object Lock после признания `clean` (для подписанных — compliance-режим).
- Если документ уже подписан, новая версия **не удаляет** старые подписи, но делает их недействительными для новой версии: UI показывает «подпись относится к версии N», а для актуальной версии создаются новые запросы на подпись в рамках процедуры (перегенерация/повторное согласование). Для документов, входящих в комплект договора/АВР, новая версия инициируется только через перегенерацию или повторное подписание пакета.
- Чек-лист комплектности (`GET /applications/{id}/checklist`) сопоставляет каждое требование снимка набора с актуальной версией документа. Для обязательного требования актуальная версия должна быть `clean`; наличие подписи требуется, только если это задано условием требования (`condition.signature_required`).
- Удаление документа недоступно. Ошибочно загруженный документ можно заменить новой версией или архивировать логический документ (если он не входит в подписанный комплект); история сохраняется.

## 5. Автоматизация документооборота: договоры, приложения, АВР, заключения

### 5.1. Шаблоны и подстановка

- Шаблон — файл DOCX, загруженный через админ-контур и привязанный к `templates` (`code`, `tenant_id`, `version`, `locale`, `doc_kind`). Активная версия выбирается по приоритету: шаблон тенанта → платформенный; язык — `locale` заявки/пользователя (для документов — `ru` или `kk`, выбор фиксируется в документе; оба юридически значимых текста утверждаются заранее).
- Плейсхолдеры имеют белый список в `templates.placeholders_schema`; неизвестный плейсхолдер в шаблоне → шаблон не активируется (`422 TEMPLATE_INVALID`). Подстановка — только значений из доверенного контекста, без исполнения формул/макросов; экранирование для DOCX (защита от инъекций в XML).
- **Результат генерации — PDF** (DOCX-шаблон рендерится в изолированном LibreOffice-контейнере с отключённой сетью и макросами). PDF — основной и единственный подписываемый формат 1-й очереди; редактируемая DOCX-копия не является юридически значимой и не выдаётся как документ сделки (при необходимости — отдельный необязательный документ `other`).
- Канонический снимок данных (`data_snapshot`) сохраняется в защищённом хранилище (или как `generation_params.snapshot_ref`), его SHA-256 пишется в `document_versions.data_snapshot_hash`. Это позволяет доказать, какие именно данные подставлены в подписанный документ, даже если заявка/профиль позже изменились.

**Основные источники подстановки:**

| Группа | Примеры полей |
|---|---|
| Заявка | `public_number`, `title`, `object_name`, `object_address`, `region`, `expertise_type`, `planned_amount`, `deadline_at`, `submitted_at` |
| Заказчик | наименование/ФИО, БИН/ИИН (маскированно или полностью — по шаблону), адрес, банк, IBAN, БИК, КБе, представитель, основание полномочий |
| Исполнитель | наименование, БИН, адрес, банк, IBAN, БИК, КБе, номер/дата аттестата/лицензии, руководитель, подписант |
| Договор | `number`, `contract_date`, `amount`, `amount_in_words` (прописью RU/KK), `vat_rate`, `starts_at`, `ends_at`, перечень приложений |
| АВР | `number`, `act_date`, `period_from`, `period_to`, `amount`, ссылка на договор и заключение |
| Заключение | состав экспертов, выводы, регистрационные данные, дата, реквизиты исправительных версий |

Прописью суммы и даты формируются сервером по правилам RU/KK (словари числительных, корректные падежи); результаты обязательно проходят юридическую приёмку на эталонных примерах.

### 5.2. Комплект договора

Триггер — переход `SUBMITTED → CONTRACT_SIGNING` (или `POST /applications/{id}/contracts`):

1. Проверяются активные шаблоны: `contract` и все требуемые `contract_appendix` для языка документа; иначе — `409 TEMPLATE_NOT_CONFIGURED` (переход не выполняется, заявка остаётся в `SUBMITTED`).
2. Присваивается номер договора по маске `contract` (scope/tenant — как настроено); создаётся `contracts` (`draft`).
3. Для каждого документа комплекта: собирается контекст → снимок → генерируется PDF → `document_versions` (`source=generated`, `template_id`, `template_version`, `data_snapshot_hash`) → `documents` (`source_ref_type=contract`, `source_ref_id=contract.id`, `doc_type_id` из шаблона).
4. Формируются `signature_requests` для всех документов комплекта: заказчик — этап `order_no=1`, подписант исполнителя — этап `order_no=2` (заблокирован до завершения этапа 1). `contracts.status='on_customer_signing'`.
5. `contracts.current_document_id` указывает на основной договор; приложения доступны в `documents` по `source_ref_id`. Все документы комплекта должны быть подписаны обязательными сторонами.

### 5.3. АВР и заключение

- **Заключение экспертизы** генерируется из шаблона `expert_conclusion` по `POST /reviews/{id}/generate-conclusion` (после согласования замечаний). Создаются запросы на подпись эксперту(ам)/руководителю группы/подписанту тенанта согласно настройкам шаблона. После всех обязательных подписей `expert_reviews.status='signed'` — это предусловие `POST /applications/{id}/complete`.
- **АВР** создаётся при `POST /applications/{id}/complete` (переход `IN_PROGRESS → ACT_SIGNING`): проверяются закрытые замечания, подписанное заключение, активный договор; генерируется PDF АВР (`templates.code='avr'`), присваивается номер по маске `act` (если по заявке уже есть `declined`/`superseded` АВР — он перегенерируется как новая версия с сохранением номера, иначе создаётся новый), создаются запросы на подпись: подписант исполнителя — этап `order_no=1`, заказчик — этап `order_no=2` (заблокирован до завершения этапа 1). `acts.status='on_executor_signing'`.
- После подписания обеими сторонами всех документов АВР: `acts.status='signed'`, `act_signed_at`, `closed_at`, заявка → `CLOSED`, проекции истории сделок обновляются, чат переводится в `read_only`.

### 5.4. Перегенерация и отказы

- `POST /contracts/{id}/regenerate` (TL/TA): причина обязательна; активные pending-запросы отменяются; для каждого документа комплекта создаётся новая версия PDF (новый снимок данных); все подписи сбрасываются; новые запросы формируются с order 1 заново; `contracts.status='on_customer_signing'`. Старые версии/подписи остаются в истории.
- Отказ от подписания (`decline`) переводит запрос в `declined`, а для комплекта: договор — `declined` (заявка остаётся в `CONTRACT_SIGNING`), АВР — `declined`, заявка возвращается в `IN_PROGRESS`. Причина отказа обязательна и видна второй стороне в таймлайне и чате (системное сообщение).
- Если стороны изменили условия (сумма, сроки, состав приложений), изменения вносятся в заявку/договор в допустимом статусе, после чего выполняется перегенерация. Подписанный договор не редактируется; изменение его условий в 1-й очереди — через прекращение и новую заявку либо через доп. соглашение (задел, вне 1-й очереди).
- Все генерации и перегенерации идемпотентны по `Idempotency-Key`; повторный вызов с тем же ключом возвращает тот же результат. Параллельная генерация блокируется блокировкой строки заявки/договора.

## 6. Подписание документов через ЭЦП

### 6.1. Кто и в каком порядке подписывает

| Пакет | Этап 1 (order_no=1) | Этап 2 (order_no=2) | Итог |
|---|---|---|---|
| Договор + приложения | Заказчик: владелец/член организации с `member_role ∈ {owner, signer}` и действующей доверенностью; для физлица — владелец | Подписант исполнителя: пользователь с ролью `signer` в области тенанта (или явно указанный `signer_user_id`) | Все документы этапа 1 → `contract.status=on_executor_signing`; все этапы → `signed`, заявка `IN_PROGRESS` |
| АВР | Подписант исполнителя | Заказчик (те же правила) | Все этапы → `acts.status=signed`, заявка `CLOSED` |
| Заключение экспертизы | Эксперт(ы) / руководитель группы (по настройке шаблона) | Подписант тенанта (если требуется) | `expert_reviews.status=signed`; открывает доступ к `POST /applications/{id}/complete` |

- `order_no` — номер **этапа**, а не отдельного документа: внутри этапа документы пакета можно подписывать в любом порядке. Запрос следующего этапа нельзя даже Challenge-нуть, пока не подписаны все запросы предыдущего этапа (`423 SIGNING_ORDER_BLOCKED`).
- Если `signer_user_id` не задан, запрос адресован кругу лиц (роль + организация). Подписывает первый уполномоченный; после успеха запрос закрыт для остальных (`409 SIGNATURE_REQUEST_COMPLETED`), остальные видят «подписано другим лицом».
- Подписант обязан иметь активный сертификат, привязанный к учётной записи, и активную роль/членство в организации. Для тенанта отсутствие активного подписанта — блокирующая проверка на этапе приёмки/завершения работ (UI показывает, кого назначить).

### 6.2. Сценарий подписания

```mermaid
sequenceDiagram
  autonumber
  participant S as Подписант (SPA)
  participant EC as NCALayer / eGov Mobile
  participant API as API / Docs
  participant CR as Crypto-сервис
  participant S3 as S3 (WORM)
  participant DB as ncis_docs / ncis_core

  S->>API: GET /signature-requests?assigned_to_me=true&status=pending
  API-->>S: Очередь с этапами, документами, SHA-256 и сроком
  S->>API: POST /signature-requests/{id}/challenge
  API->>DB: Проверки: pending, этап открыт, версия актуальна, скан clean, полномочия, step-up MFA
  API->>DB: auth_challenges (purpose=sign, SI, nonce_hash, TTL 5 мин, user_id, request_id)
  API-->>S: challenge_id, signing_intent, signing_intent_sha256, expires_at
  S->>EC: Подписать signing_intent
  EC-->>S: CMS-подпись
  S->>API: POST /signature-requests/{id}/sign {challenge_id, provider, signature}
  API->>CR: Проверка CMS над SI, цепочки, срока, OCSP/CRL, полномочий ключа, TSA
  CR-->>API: Валидно / ошибка (код, причина)
  alt Валидно
    API->>S3: Сохранить .sig и TSP-токен (Object Lock)
    API->>DB: Транзакция: signatures, request=signed, заявка/пакет, history, outbox (аудит, портал)
    API->>DB: Если этап завершён — открыть следующий, если пакет завершён — переход статуса
    API-->>S: 200 {signature_id, request_status: signed, package_status}
  else Ошибка проверки
    API->>DB: challenge=failed, аудит document.sign_denied (причина)
    API-->>S: 422 {code: CERT_REVOKED | HASH_MISMATCH | ...}
  end
```

**Пошаговые проверки `POST /signature-requests/{id}/challenge`:**

1. Запрос существует, `status=pending`, не истёк; пользователь — уполномоченный подписант (явно указан либо имеет требуемую роль/членство в `signer_org_id`).
2. `order_no` — минимальный среди незавершённых этапов пакета; все запросы предыдущих этапов `signed`.
3. Документная версия — актуальная для документа и пакета (`documents.current_version_id = request.document_version_id`), скан `clean`; договор/АВР не в статусе `declined/superseded/terminated`.
4. Сессия имеет `mfa_verified_at` не старше 15 минут (иначе `403 STEP_UP_REQUIRED`); для заказчика-физлица MFA не обязательна, но при наличии — учитывается.
5. Создаётся `auth_challenges` c `purpose='sign'`, SI, `nonce_hash`, TTL; возвращаются `signing_intent` (base64), `signing_intent_sha256`, `document_version_id`, `sha256`, `expires_at`, `providers`.

**Проверки `POST /signature-requests/{id}/sign`:**

- Challenge принадлежит пользователю/запросу, не истёк, не использован; SI и его хеш совпадают; запрос всё ещё `pending`.
- CMS валидна над SI; сертификат: доверенная цепочка, срок действия на момент подписи, `keyUsage` допускает подписание, отзыв проверен (OCSP/CRL), `org_bin` соответствует организации-подписанту (для ЮЛ), сертификат привязан к `signer_user_id` в `ncis_iam.user_certificates` и не отозван в системе.
- Хеш версии из SI совпадает с `document_versions.sha256`; версия всё ещё актуальна; пакет не изменён (блокировка строки заявки/договора/акта).
- Транзакция: `INSERT signatures` (уникальность по `signature_request_id`), `signature_requests.status='signed'`, пересчёт этапа/пакета, `application_status_history`, обновление статусов, `outbox` для аудита и госшлюза. При гонке двух подписантов один получает `409 SIGNATURE_REQUEST_COMPLETED`.
- Идемпотентность: повтор того же успешного запроса с тем же `Idempotency-Key` возвращает `200` и существующий `signature_id`; иной повтор — `409`.
- Ошибка проверки: challenge помечается `failed` (новая попытка — новый challenge), в аудит пишется `document.sign_denied` с кодом причины; клиенту — `422` с безопасным описанием. Внутренние детали OCSP/цепочек не раскрываются.

**Отказ `POST /signature-requests/{id}/decline`:**

- Тело: `{reason}` (5–1000 символов). Доступно для `pending`-запроса уполномоченным подписантом этапа (этап должен быть открыт).
- Все остальные `pending`-запросы пакета переводятся в `cancelled`; для договора — `contracts.status='declined'`, заявка остаётся в `CONTRACT_SIGNING`; для АВР — `acts.status='declined'`, заявка возвращается в `IN_PROGRESS`; для заключения — `expert_reviews.status='superseded'`, цикл возвращается в работу. Причина и системное сообщение — в таймлайн и чат; уведомления сторонам; аудит.

### 6.3. Что хранится и что видит пользователь

- В S3 WORM: исходный PDF версии, файл CMS-подписи (`.sig`), TSP-токен, при наличии — цепочка сертификатов. В БД: метаданные, хеши, результат проверки, `signed_at`, `ocsp_status`.
- Подписанный PDF **не изменяется** (никаких встроенных штампов, ломающих хеш). Для пользователя формируется отдельный отчёт о подписях (`GET /document-versions/{id}/verify`): кто, когда, каким сертификатом, статус проверки, хеш; отчёт можно скачать отдельным PDF. Визуальная отметка о подписи в предпросмотре — только слой UI.
- Повторная проверка подписи доступна в любой момент; результат проверки — в аудит. Долгосрочное хранение обеспечивается TSP-токеном и архивом сертификатов/CRL/OCSP-ответов (в пределах retention).

### 6.4. Проверка CMS через NCANode

NCANode ([github.com/ncanode-kz/NCANode](https://github.com/ncanode-kz/NCANode)) — открытый REST-сервис на Java для работы с ЭЦП РК: CMS/PKCS#7, CAdES, X.509, OCSP/CRL, TSP. В архитектуре он занимает место crypto-сервиса проверки: разворачивается в контуре оператора, наружу не публикуется, вызывается только бэкендом по внутреннему URL.

**Настройки адаптера** (переменные окружения; демо-стенд — `app/ncanode.py`):

| Переменная | По умолчанию | Смысл |
|---|---|---|
| `NCANODE_URL` | `http://127.0.0.1:14579` | Базовый URL API |
| `NCANODE_TIMEOUT` | `15` | Таймаут API, сек (health-check — 2 с) |
| `NCANODE_DEMO_KEY` | `app/demo_keys/demo_signer.p12` | Тестовый PKCS#12-ключ (только демо-стенд) |
| `NCANODE_DEMO_KEY_PASSWORD` | `ncis-kve-demo` | Пароль тестового ключа |
| `NCANODE_DEMO_KEY_ALIAS` | `ncis-kve-demo` | Alias ключа |

**Вызовы NCANode:**

| Вызов | Назначение | Когда используется |
|---|---|---|
| `GET /actuator/health` | Доступность сервиса и компонентов (`ca`, `crl`, `ssl`, `ping`) | `/healthz`, `/integration`, страницы подписания и `/verify` |
| `POST /cms/verify` | Проверка CMS: подпись, цепочка до доверенного УЦ, срок, отзыв, TSP | Каждая серверная проверка подписи; ручная проверка на `/verify` |
| `POST /cms/sign` | Формирование CMS из PKCS#12-ключа (base64) с параметрами `detached`, `cadesLevel`, `withTsp` | **Только демо-стенд**: способ подписания «NCANode» |
| `POST /cms/extract` | Извлечение данных/сертификатов из CMS | Резерв для отчётов и диагностики (в демо-UI не используется) |

Формат запроса `/cms/verify`: `{"cms": "<base64>", "data": "<base64, опционально для detached>", "revocationCheck": ["OCSP" | "CRL"]}`. Ответ: `{"status":200,"message":"OK","valid":true,"signers":[{"status":"VALID|INVALID|INDETERMINATE","subIndication":"...","message":"...","adesLevel":"B","bestSignatureTime":"...","tsp":{...},"certificates":[{"serialNumber":"...","subject":{...},"issuer":{...},"notBefore":"...","notAfter":"...","keyUsage":"SIGN","revocations":[{"by":"OCSP|CRL","revoked":false,"revocationTime":null,"reason":"..."}],"signAlg":"...","valid":true}]}]}`. При ошибке разбора CMS NCANode отвечает `HTTP 400` с `{"status":400,"message":"..."}` — адаптер преобразует это в безопасное сообщение пользователю (без 500-й ошибки).

**Проверки на стороне НЦИС-КВЭ при получении CMS** (промышленный сценарий `POST /signature-requests/{id}/sign`):

1. CMS валидна над signing intent (для attached — встроенные данные совпадают с intent; для detached — передан `data`), `valid=true`, статус подписанта `VALID`.
2. Сертификат: цепочка до доверенного корня (НУЦ РК; в демо — тестовый корень стенда), срок действия на момент подписи (`bestSignatureTime`), `keyUsage` допускает подписание (`SIGN`/`nonRepudiation`), отзыв проверен (OCSP и/или CRL согласно политике; `revoked=true` → отказ).
3. TSP-метка проверяется, если требуется политикой (`adesLevel` CAdES-T/LT/LTA); для базовой подписи `adesLevel=B` отсутствие TSP допустимо.
4. Серийный номер сертификата сверяется с привязанным к `signer_user_id` сертификатом (`ncis_iam.user_certificates`), полномочия и `org_bin` — по правилам разд. 6.2.
5. Результат нормализуется и сохраняется в `signatures.verification_details` (JSON: `provider`, `url`, `valid`, `signer_status`, `ades_level`, `cert_serial`, `cert_subject`, `cert_issuer`, `cert_not_before`, `cert_not_after`, `revocation_check`), событие `signature.apply` в аудит дополняется сводкой `ncanode`. При отказе проверки подпись не сохраняется, запрос остаётся `pending`, в аудит пишется отказ.

**Публичные/служебные эндпоинты демо-стенда, связанные с NCANode:**

| Метод | Путь | Назначение | Доступ |
|---|---|---|---|
| GET | `/verify` | Страница проверки CMS; `?sig=<id>` подставляет CMS и intent своей подписи (или любую подпись для админа оператора) | Auth |
| POST | `/verify` | Проверка CMS: поля `cms`, `data`, `data_b64`, `ocsp`, `crl`; результат — `valid`, подписанты, сертификаты, отзыв, TSP, JSON | Auth |
| GET | `/integration` | Карточка «ЭЦП-сервис NCANode»: health, компоненты, URL, демо-ключ | `operator_admin` |
| POST | `/integration/ncanode/check` | Проверить соединение с NCANode, записать `integration.ncanode.check` в аудит | `operator_admin` |
| GET | `/ncanode/demo-ca.crt` | Тестовый корневой сертификат стенда (публичный, без ключа) для доверия NCANode | Public |

**Подписание способом «NCANode» в демо-стенде** (`sign_request` при `method="ncanode"`): signing intent `NCIS-KVE-SIGN-V1|<request_id>|<sha256 версии>|<user_id>|<nonce>` кодируется в UTF-8, `POST /cms/sign` с тестовым ключом (`detached=false`, `cadesLevel="B"`, `withTsp=false`) возвращает CMS base64; затем CMS проверяется `POST /cms/verify` без OCSP/CRL (тестовый корень стенда не входит в PKI НУЦ РК: по OCSP статус неизвестен, по CRL — не отозван). В `signatures`: `signature_value` = CMS base64, `cert_serial` = серийный номер из ответа проверки, `verification_status='valid'`, `verification_details` = нормализованный отчёт + `demo_key: true`, `intent`. При недоступности NCANode или ошибке проверки — `NcanodeError` → пользователю показывается сообщение, заявка и запрос на подпись не изменяются. Способы `ncalayer` и `egov_mobile` в демо по-прежнему используют серверную имитацию (`core.demo_sign`, SHA-256) и не зависят от NCANode; неизвестный метод приводится к `ncalayer`.

**Аудит:** `signature.verify` (успех/неуспех ручной проверки: `valid`, `status`, `sub_indication`, `cert_serial`, `signers`, `revocation_check`, либо `error`), `integration.ncanode.check` (`url`, `available`, `status`, `latency_ms`, `error`), сводка `ncanode` в `signature.apply`.

**Эксплуатация:** `./run_ncanode.sh` запускает NCANode 3.5.1 (при отсутствии jar скачивает его в `.ncanode/`), кэширует тестовый корень в `.ncanode/cache/ca/<SHA1(DEMO_CA_URL)>.cer` и добавляет `http://127.0.0.1:8787/ncanode/demo-ca.crt` к стандартным УЦ. В промышленном контуре: стандартные УЦ НУЦ РК, собственный доверенный корень оператора, включённые OCSP/CRL, при необходимости TSP; ключи пользователей на сервер не передаются.

## 7. Сквозной жизненный цикл сделки

```mermaid
stateDiagram-v2
  [*] --> DRAFT: POST /applications (номер по маске)
  DRAFT --> SUBMITTED: submit (чек-лист, снимок требований)
  SUBMITTED --> COMPLETENESS_REWORK: needs_rework
  COMPLETENESS_REWORK --> SUBMITTED: исправлено и подано
  SUBMITTED --> COMPLETENESS_REJECTED: rejected (терминальный)
  SUBMITTED --> CONTRACT_SIGNING: accepted (генерация договора+приложений)
  CONTRACT_SIGNING --> IN_PROGRESS: все подписи пакета договора
  IN_PROGRESS --> ACT_SIGNING: complete (замечания closed, заключение signed, генерация АВР)
  ACT_SIGNING --> IN_PROGRESS: отказ/отзыв АВР
  ACT_SIGNING --> CLOSED: все подписи АВР
  DRAFT --> CANCELLED: отмена
  SUBMITTED --> CANCELLED: отмена
  COMPLETENESS_REWORK --> CANCELLED: отмена
  CONTRACT_SIGNING --> CANCELLED: отмена/прекращение
  CLOSED --> [*]
  COMPLETENESS_REJECTED --> [*]
  CANCELLED --> [*]
```

**Роли и артефакты по этапам:**

| Этап | Заказчик | Исполнитель | Система |
|---|---|---|---|
| Черновик | Заполняет карточку, выбирает исполнителя, типа экспертизы, загружает документы | — | Присваивает номер, ведёт чек-лист |
| Подача | `POST /submit`; видит заявку в статусе «Проверка комплектности» | Видит входящую заявку в очереди | Снимок требований, уведомление, событие в outbox |
| Проверка комплектности | При `needs_rework` исправляет и подаёт заново | TL/TA изучает чек-лист и документы, выносит решение | Фиксирует `completeness_checks`, меняет статус |
| Договор | Подписывает пакет (этап 1) или отказывается | Подписант подписывает пакет (этап 2) после заказчика | Генерирует PDF, создаёт запросы, проверяет ЭЦП, открывает этапы |
| В работе | Отвечает на замечания, загружает новые версии, общается в чате | TL формирует команду; эксперты создают замечания, принимают ответы; готовят заключение | Проверяет компетенции/аттестаты, версионирует файлы, уведомляет |
| Завершение | Получает АВР, подписывает (этап 2) или отказывается | TL завершает работы, подписант подписывает АВР (этап 1) | Генерирует АВР, проверяет подписи, закрывает дело |
| Закрытие | Скачивает комплект, видит историю; чат read-only | То же; сделка в истории | Обновляет проекции, отправляет события в госшлюз, архивирует |

**Пример последовательности вызовов для заказчика:**

1. `POST /applications` → `{id, public_number: "КВЭ-2026-000123", status: "DRAFT"}`.
2. `POST /uploads` → PUT в S3 → `POST /uploads/{id}/complete` → `POST /applications/{id}/documents` (по каждому документу).
3. `POST /applications/{id}/submit` (Idempotency-Key) → `SUBMITTED`.
4. При возврате: `GET /applications/{id}/checklist`, `POST /documents/{id}/versions`, `POST /applications/{id}/submit`.
5. `GET /signature-requests?assigned_to_me=true&status=pending` → `POST /signature-requests/{id}/challenge` → ЭЦП → `POST /signature-requests/{id}/sign` (для каждого документа пакета).
6. В работе: `GET /applications/{id}/remarks?status=open` → `POST /remarks/{id}/responses` + новая версия документа.
7. `GET /signature-requests?...` → подписание АВР.
8. `GET /applications/{id}` → `CLOSED`; скачивание комплекта.

## 8. Чаты и техподдержка: сценарии

### 8.1. Чат сделки

- Тред создаётся автоматически при переходе в `IN_PROGRESS` (или при первом сообщении после приёма комплектности — по настройке). Участники: заказчик (владелец/представители с доступом к заявке), команда исполнителя (TL, эксперты, подписант — по мере включения), системные сообщения. Техподдержка **не** является участником чата сделки; она может попасть в контекст только через тикет и грант.
- Отправка: клиент генерирует `client_msg_id` (UUID v4); при обрыве сети повтор с тем же id не создаёт дубль. Сервер проверяет членство, `can_write`, статус треда (`active`), `attachment_ids` (принадлежат треду, `clean`), лимиты; возвращает сообщение с серверным временем и `seq`.
- Вложения: `POST /uploads` (`purpose=chat`, `context={thread_id}`) → `POST /uploads/{id}/complete` → `attachment_id`; `POST /threads/{id}/messages` с `attachment_ids`. Типы: `text`, `image`, `video`, `file`, `gif`. GIF — только из локальной библиотеки (или фича-флаг `gif_enabled=false`); внешние URL не встраиваются.
- Реалтайм: WebSocket-события `message.created`, `message.updated`, `message.deleted`, `thread.read`, `typing` (опционально), `notification.created`; при разрыве — догрузка по `before`/`after`. Права на событие проверяются на сервере при подписке (не полагаться на фильтрацию на клиенте).
- После `CLOSED`/`CANCELLED` тред — `read_only`; новые сообщения запрещены (`409 THREAD_READ_ONLY`). Модерация: жалоба на сообщение → тикет категории «other»/«abuse» (задел); в 1-й очереди — удаление своих сообщений и просмотр истории в аудите.

### 8.2. Тикет и грант доступа техподдержки

```mermaid
sequenceDiagram
  autonumber
  participant U as Пользователь
  participant SUP as Техподдержка (L1/L2)
  participant API as API / Collab
  participant CORE as Core / Docs

  U->>API: POST /support/tickets {subject, category, описание, application_id?, uploads}
  API-->>U: ticket {public_number, status: new}, чат поддержки создан
  SUP->>API: PATCH /support/tickets/{id} {assignee, status: in_progress}
  SUP->>API: POST /support/tickets/{id}/access-grants {scope: application_documents, application_id, reason, valid_until}
  API-->>U: Уведомление «Поддержка запрашивает доступ…» (in-app/email)
  U->>API: POST /support/access-grants/{id}/approve (подтверждение + MFA/step-up)
  API->>CORE: Создать/активировать participant (party=support, access_expires_at)
  API-->>SUP: Грант активен до valid_until
  SUP->>CORE: Просмотр заявки/документов в пределах scope (каждое чтение — в аудит)
  SUP->>API: Сообщение пользователю (visibility=participants) / внутренняя заметка (internal_support)
  U->>API: Ответ, вложения, PATCH /support/tickets/{id} {status: resolved}
  U->>API: POST /support/tickets/{id}/rate {score}
  API->>CORE: По истечении срока/закрытии — деактивировать participant
```

**Правила:**

- Тикет классифицируется (`category`), имеет приоритет и SLA. Статусы: `new → in_progress → waiting_user ↔ in_progress → resolved → closed`; `reopened` из `resolved/closed` в течение 14 дней (настраиваемо). Переходы — только через `PATCH /support/tickets/{id}` с проверкой допустимости; каждый переход — `ticket_events`.
- Сообщения тикета хранятся в `messages` с `thread_type='support'`; `visibility=internal_support` доступны только сотрудникам поддержки и не выдаются API пользователю (даже при прямом запросе по id — `404`).
- Грант доступа: запрашивает сотрудник поддержки, подтверждает владелец данных (или оператор в break-glass-режиме с двойным подтверждением); срок по умолчанию 72 ч, максимум 7 суток; область минимальная. Грант создаёт проекцию участия в ядре; по истечении срока фоновый воркер деактивирует доступ. Все чтения и выгрузки в рамках гранта — в аудите с пометкой `support_grant_id`.
- Техподдержка не может подписывать документы, менять статусы заявок, редактировать документы или роли. Диагностические действия (повторная отправка уведомления, запрос статуса интеграции) — только через безопасные административные эндпоинты с аудитом.
- Вложения поддержки проходят тот же конвейер загрузки и антивируса; ограничения по типам и размерам — как в чате.

## 9. Интеграция с госшлюзом и коды ошибок

### 9.1. События и сообщения

Исходящие события формируются в outbox в транзакции бизнес-операции:

| `event_type` | Когда | Ключевые данные |
|---|---|---|
| `application.submitted` | Подача заявки | номер, тип экспертизы, исполнитель (БИН), заказчик, дата подачи, чек-лист (коды документов) |
| `application.status_changed` | Любой переход статуса | from/to, причина, дата, артефакты (номера договора/АВР) |
| `contract.signed` | Подписан пакет договора | номер, дата, сумма, подписанты (хеши подписей) |
| `document.signed` | Каждая валидная подпись (опционально, по настройке) | тип документа, версия, SHA-256, подписант (роль), время |
| `act.signed` | Подписан пакет АВР | номер, дата, сумма |
| `application.closed` | Закрытие дела | итог, дата, сроки этапов |
| `application.cancelled` | Отмена/прекращение | причина, инициатор, основание |

Конверт сообщения (пример):

```json
{
  "event_id": "c3b0f5d2-9d0a-4a9e-9f4b-6f1f2f7a9b11",
  "event_type": "application.status_changed",
  "occurred_at": "2026-12-18T09:30:00Z",
  "idempotency_key": "application:c3b0...:status:7",
  "application_number": "КВЭ-2026-000123",
  "data": {
    "from_status": "CONTRACT_SIGNING",
    "to_status": "IN_PROGRESS",
    "reason": "contract_signed",
    "contract_number": "ДГ-2026-000045"
  }
}
```

- Внешние реквизиты, форматы и обязательные поля согласуются на интеграционном этапе; адаптер (`PortalAdapter`) отвечает за маппинг, подпись сообщения, mTLS и разбор квитанций. Доступ к `outbox_messages.payload` — только у сервисной роли и OP (просмотр метаданных); ПДн минимизируются.
- Входящие статусы/квитанции обрабатываются идемпотентно; неизвестные статусы и ошибки не меняют заявку, а попадают в `integration_errors` и на дашборд OP. Ручной повтор сообщения — `POST /admin/integration/messages/{id}/retry` с аудитом и ограничением частоты.

### 9.2. Основные коды ошибок

| HTTP | `code` | Когда |
|---|---|---|
| 400 | `VALIDATION_ERROR` | Неверные поля/формат/неизвестный фильтр |
| 401 | `UNAUTHENTICATED`, `CHALLENGE_EXPIRED`, `CHALLENGE_ALREADY_USED` | Нет/просрочена сессия, недействительный challenge |
| 403 | `FORBIDDEN`, `STEP_UP_REQUIRED`, `MFA_REQUIRED`, `TENANT_MISMATCH` | Нет прав/области, требуется повторный MFA |
| 404 | `NOT_FOUND` | Объект отсутствует **или вне области доступа** (не раскрываем существование) |
| 409 | `STATE_CONFLICT`, `SIGNATURE_REQUEST_COMPLETED`, `UPLOAD_SCANNING`, `IDEMPOTENCY_CONFLICT`, `TEMPLATE_NOT_CONFIGURED` | Конфликт состояния/бизнес-правила |
| 412 | `PRECONDITION_FAILED` | `If-Match`/`row_version` устарел |
| 413 | `FILE_TOO_LARGE` | Превышен лимит файла/квоты |
| 415 | `UNSUPPORTED_MEDIA_TYPE` | MIME вне белого списка |
| 422 | `BUSINESS_RULE_VIOLATION`, `CHECKSUM_MISMATCH`, `CERT_REVOKED`, `CERT_EXPIRED`, `CHAIN_INVALID`, `SIGNATURE_INVALID`, `HASH_MISMATCH`, `IIN_MISMATCH`, `ATTESTATION_EXPIRED` | Нарушены бизнес-правила/проверка ЭЦП/данных |
| 423 | `SIGNING_ORDER_BLOCKED` | Попытка подписать этап, пока не завершён предыдущий |
| 429 | `RATE_LIMITED` | Превышен лимит запросов |
| 503 | `ECP_PROVIDER_UNAVAILABLE`, `STORAGE_UNAVAILABLE` | Временная недоступность внешнего/инфраструктурного компонента |

### 9.3. Требования к контракту для разработчиков

- Каждый endpoint имеет OpenAPI-схему, примеры, коды ошибок, требования к ролям/областям и `Idempotency-Key`; контрактные тесты — в CI.
- Для всех списков и карточек — проверка области на уровне репозитория + RLS; тесты BOLA/IDOR обязательны для каждого нового endpoint.
- Аудит-события и outbox-события пишутся в одной транзакции с бизнес-изменением; расхождение невозможно.
- Внешние вызовы (ЭЦП, OCSP, TSA, S3, шлюзы) — с таймаутами, ретраями (только идемпотентные операции), circuit breaker и деградацией с понятным пользователю сообщением.


