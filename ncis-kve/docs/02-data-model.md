# 02. Модель данных

## 1. Принципы и границы баз данных

1. **Логические БД = границы владения.** Каждый модуль пишет только в свою БД; межмодульные ссылки — логические (UUID), без физических FK и без cross-database JOIN. Ссылочная целостность между БД обеспечивается сервисным слоем, событиями и периодическими сверками (reconciliation).
2. **Физическое разделение для чувствительных контуров.** `ncis_iam`, `ncis_customer`, `ncis_executor`, `ncis_core`, `ncis_docs`, `ncis_collab`, `ncis_integration`, `ncis_audit` — отдельные базы PostgreSQL с отдельными ролями и паролями. Для пилота допустимо размещение на одном кластере PostgreSQL, но с разными БД и ролями; для промы — выделение IAM, Audit и Docs на отдельные инстансы.
3. **Идентификаторы:** бизнес-ключи — `uuid` (`gen_random_uuid()`), публичные номера — человекочитаемые (`public_number`), журналы — `bigserial`. Время — `timestamptz` (UTC в БД, отображение в `Asia/Almaty`).
4. **Деньги:** `numeric(18,2)`, валюта `char(3)` (`KZT`). **ПДн:** IIN/BIN-физлица, телефоны, e-mail, адреса — шифрование на уровне приложения/KMS или TDE + маскирование в интерфейсах, логах и аудите; для поиска используются хеши/токены.
5. **Миграции:** только через Flyway/Liquibase, без ручных правок пром-БД; изменения схемы проходят ревью ИБ и обратимый план.
6. **Мягкое удаление** запрещено для юридически значимых сущностей (версии, подписи, заявки, аудит, сообщения чата). Для черновиков допустимо `status=CANCELLED`/`ARCHIVED`; физическое удаление — только по регламенту Retention.

### 1.1. Карта баз данных

| БД | Владелец-модуль | Основные сущности | Ключ изоляции |
|---|---|---|---|
| `ncis_iam` | IAM | Пользователи, сертификаты, сессии, MFA, роли, согласия, staff-профили | `user_id`; `user_roles.scope_id` |
| `ncis_customer` | Заказчики | Профили ФЛ, организации ЮЛ, участники, история сделок | `customer_user_id`, `customer_org_id` |
| `ncis_executor` | Исполнители | Тенанты, специализации, сотрудники, эксперты, аттестаты, компетенции, история сделок | `tenant_id` |
| `ncis_core` | Заявки и экспертиза | Справочники, шаблоны, маски, требования, заявки, команды, замечания, договоры, АВР | `tenant_id`, `customer_org_id`/`customer_user_id`, участие |
| `ncis_docs` | Документы и подписи | Документы, версии, сканы, запросы на подпись, подписи | `tenant_id`, владелец, участие в заявке |
| `ncis_collab` | Чаты и поддержка | Треды, сообщения, вложения, тикеты, гранты, уведомления | `tenant_id`, членство, тикет/грант |
| `ncis_integration` | Интеграция | Outbox, inbox, квитанции, ошибки, журнал обмена | `tenant_id`/`application_id` |
| `ncis_audit` | Аудит | Append-only журнал, якоря, выгрузки | Роль аудитора/оператора; фильтры по области |

## 2. ER-диаграммы

### 2.1. IAM, заказчики, исполнители

```mermaid
erDiagram
  USERS ||--o{ USER_CERTIFICATES : has
  USERS ||--o{ AUTH_SESSIONS : opens
  USERS ||--o{ MFA_FACTORS : enrolls
  USERS ||--o{ USER_ROLES : granted
  ROLES ||--o{ USER_ROLES : assigned
  ROLES ||--o{ ROLE_PERMISSIONS : includes
  PERMISSIONS ||--o{ ROLE_PERMISSIONS : in
  USERS ||--o| STAFF_PROFILES : staff_profile
  USERS ||--o{ CONSENTS : gives
  USERS ||--o| CUSTOMER_PROFILES : profile
  CUSTOMER_ORGS ||--o{ CUSTOMER_PROFILES : employs
  CUSTOMER_ORGS ||--o{ CUSTOMER_ORG_MEMBERS : members
  USERS ||--o{ CUSTOMER_ORG_MEMBERS : member
  EXECUTOR_ORGS ||--o{ EXECUTOR_EMPLOYEES : employs
  USERS ||--o{ EXECUTOR_EMPLOYEES : works
  EXECUTOR_ORGS ||--o{ EXPERTS : has
  EXPERTS ||--o{ EXPERT_ATTESTATIONS : attested
  EXPERTS ||--o{ EXPERT_COMPETENCIES : competent
  EXECUTOR_ORGS ||--o{ EXECUTOR_SPECIALIZATIONS : specializes
  EXECUTOR_ORGS ||--o{ EXECUTOR_DEAL_HISTORY : history
  CUSTOMER_ORGS ||--o{ CUSTOMER_DEAL_HISTORY : history
```

> `USERS`, `USER_CERTIFICATES`, `AUTH_SESSIONS`, `MFA_FACTORS`, `USER_ROLES`, `ROLES`, `PERMISSIONS`, `ROLE_PERMISSIONS`, `STAFF_PROFILES`, `CONSENTS` — в `ncis_iam`; `CUSTOMER_*` — в `ncis_customer`; `EXECUTOR_*`, `EXPERTS`, `EXPERT_*` — в `ncis_executor`. Связи между БД логические (по UUID). `CUSTOMER_ORG_MEMBERS.user_id`, `EXECUTOR_EMPLOYEES.user_id`, `EXPERTS.user_id` ссылаются на `ncis_iam.users.id`.

### 2.2. Заявки, экспертиза, документы

```mermaid
erDiagram
  EXPERTISE_TYPES ||--o{ APPLICATIONS : classifies
  DOCUMENT_REQUIREMENT_SETS ||--o{ DOCUMENT_REQUIREMENTS : contains
  DOCUMENT_REQUIREMENT_SETS ||--o{ APPLICATIONS : snapshot
  DOCUMENT_TYPES ||--o{ DOCUMENT_REQUIREMENTS : required_as
  NUMBER_MASKS ||--o{ NUMBER_SEQUENCES : generates
  TEMPLATES ||--o{ CONTRACTS : contract_template
  TEMPLATES ||--o{ ACTS : act_template
  APPLICATIONS ||--o{ APPLICATION_ASSIGNMENTS : assigned_history
  APPLICATIONS ||--o{ APPLICATION_PARTICIPANTS : participants
  APPLICATIONS ||--o{ APPLICATION_STATUS_HISTORY : timeline
  APPLICATIONS ||--o{ COMPLETENESS_CHECKS : checks
  APPLICATIONS ||--o{ CONTRACTS : has
  APPLICATIONS ||--o{ ACTS : has
  APPLICATIONS ||--o| EXPERT_TEAMS : team
  EXPERT_TEAMS ||--o{ EXPERT_TEAM_MEMBERS : includes
  EXPERT_TEAMS ||--o{ EXPERT_REVIEWS : produces
  EXPERT_REVIEWS ||--o{ REMARKS : raises
  REMARKS ||--o{ REMARK_RESPONSES : answered
  APPLICATIONS ||--o{ DOCUMENTS : contains
  DOCUMENTS ||--o{ DOCUMENT_VERSIONS : versions
  DOCUMENT_VERSIONS ||--o{ FILE_SCANS : scanned
  DOCUMENT_VERSIONS ||--o{ SIGNATURE_REQUESTS : requires
  SIGNATURE_REQUESTS ||--o| SIGNATURES : signed_by
```

> `APPLICATIONS`…`REMARK_RESPONSES`, справочники, шаблоны, маски — в `ncis_core`; `DOCUMENTS`…`SIGNATURES` — в `ncis_docs`. `DOCUMENTS.source_ref_type/source_ref_id` логически указывают на `contract`, `act`, `expert_review`.

### 2.3. Коммуникации, интеграция, аудит

```mermaid
erDiagram
  CHAT_THREADS ||--o{ CHAT_MEMBERS : includes
  CHAT_THREADS ||--o{ MESSAGES : contains
  MESSAGES ||--o{ MESSAGE_ATTACHMENTS : attaches
  SUPPORT_TICKETS ||--o{ TICKET_EVENTS : log
  SUPPORT_TICKETS ||--o| CHAT_THREADS : support_chat
  SUPPORT_TICKETS ||--o{ SUPPORT_ACCESS_GRANTS : grants
  OUTBOX_MESSAGES ||--o{ PORTAL_RECEIPTS : receives
  INBOX_MESSAGES ||--o{ PORTAL_RECEIPTS : receives
  OUTBOX_MESSAGES ||--o{ INTEGRATION_ERRORS : errors
  INBOX_MESSAGES ||--o{ INTEGRATION_ERRORS : errors
  AUDIT_LOG ||--o{ AUDIT_ANCHORS : anchored_by
```

> `CHAT_*`, `MESSAGES`, `MESSAGE_ATTACHMENTS`, `SUPPORT_*`, `TICKET_EVENTS`, `NOTIFICATIONS` — в `ncis_collab`. `OUTBOX_MESSAGES`… — в `ncis_integration`. `AUDIT_*` — в `ncis_audit`. `APPLICATIONS` в `ncis_collab`/`ncis_integration` — логические ссылки.

## 3. Словарь таблиц: IAM, заказчики, исполнители

Обозначения: `PK` — первичный ключ, `FK` — внешний ключ (в пределах БД), `UK` — уникальность, `NN` — NOT NULL. Все таблицы содержат `created_at timestamptz NN default now()`, если не указано иное.

### 3.1. `ncis_iam`

**users** — единая учётная запись физического лица (вход по ЭЦП).

| Поле | Тип | Ограничения / смысл |
|---|---|---|
| id | uuid | PK |
| email | citext | UK (NULL допустим), контакт для уведомлений |
| phone | varchar(20) | UK (NULL допустим), маскируется в UI/логах |
| full_name_ru / full_name_kk | varchar(300) | ФИО для документов и интерфейса |
| locale | char(2) | `ru` / `kk`, default `ru` |
| status | varchar(16) | `pending`, `active`, `blocked`, `deactivated` |
| mfa_required | boolean | Вычисляется по ролям; для привилегированных — всегда `true` |
| last_login_at | timestamptz | |
| updated_at | timestamptz | |

Индексы: `lower(email)`, `phone` (при необходимости — хеш для точного поиска).

**user_certificates** — привязанные сертификаты ЭЦП (без закрытых ключей).

| Поле | Тип | Ограничения / смысл |
|---|---|---|
| id | uuid | PK |
| user_id | uuid | FK → users, NN, on delete restrict |
| provider | varchar(24) | `ncalayer`, `egov_mobile`, `other` |
| cert_serial | varchar(128) | NN |
| cert_fingerprint_sha256 | char(64) | UK, NN |
| subject_dn | text | NN |
| iin_bin | char(12) | ИИН/БИН владельца сертификата; индекс |
| org_bin | char(12) | БИН организации для сертификата ЮЛ, NULL для ФЛ |
| owner_type | varchar(16) | `individual` / `legal_entity` |
| full_name | varchar(300) | Из сертификата |
| valid_from / valid_to | timestamptz | NN |
| key_usage | text | Назначение ключа из сертификата |
| revocation_status | varchar(16) | `unknown`, `valid`, `revoked`, `expired` |
| last_checked_at | timestamptz | |
| is_primary | boolean | Не более одного primary на пользователя (partial unique) |

**auth_challenges** — одноразовые nonce для входа/регистрации/подписи/step-up.

| Поле | Тип | Ограничения / смысл |
|---|---|---|
| id | uuid | PK |
| purpose | varchar(24) | `login`, `register`, `link_cert`, `sign`, `mfa_stepup` |
| user_id | uuid | FK → users, NULL для регистрации |
| portal | varchar(16) | `customer`, `executor`, `staff` |
| nonce_hash | char(64) | UK, NN (хранится только хеш) |
| context | jsonb | Хеш подписываемого payload/документа, registration draft id, redirect |
| ip | inet | |
| expires_at | timestamptz | NN, TTL 2–5 мин |
| consumed_at | timestamptz | NULL; одноразовое использование |
| status | varchar(16) | `pending`, `consumed`, `expired`, `failed` |

**auth_sessions** — сессии (хранится только хеш refresh-токена).

| Поле | Тип | Ограничения / смысл |
|---|---|---|
| id | uuid | PK |
| user_id | uuid | FK → users, NN |
| portal | varchar(16) | `customer`, `executor`, `staff` |
| active_scope_type | varchar(24) | `platform`, `tenant`, `customer_org`, `support`, `audit` |
| active_scope_id | uuid | NULL для platform |
| mfa_verified_at | timestamptz | NULL, если MFA не требовалась/не пройдена |
| refresh_token_hash | char(64) | UK, NN |
| ip / user_agent | inet / text | |
| created_at / last_seen_at / expires_at / revoked_at | timestamptz | |
| revoke_reason | varchar(64) | `logout`, `role_changed`, `blocked`, `admin_revoke`, `expired` |

**mfa_factors** — факторы MFA.

| Поле | Тип | Смысл |
|---|---|---|
| id | uuid | PK |
| user_id | uuid | FK → users |
| factor_type | varchar(16) | `totp`, `webauthn`, `email_otp` |
| label | varchar(100) | Название устройства/приложения |
| secret_encrypted | bytea | Только для TOTP; шифрование KMS, запрет выгрузки |
| public_key | jsonb | Для WebAuthn (credential id, public key, counter, transports) |
| status | varchar(16) | `pending`, `active`, `disabled` |
| confirmed_at / last_used_at | timestamptz | |

UK: один активный TOTP на пользователя; WebAuthn — несколько.

**roles / permissions / role_permissions**

- `roles(code PK, name_ru, name_kk, scope_type, is_privileged, description)` — `scope_type ∈ {platform, tenant, customer_org, support, audit}`.
- `permissions(code PK, name_ru, description)`.
- `role_permissions(role_code FK, permission_code FK, PK(role_code, permission_code))`.

**user_roles** — выдачи ролей с областью действия.

| Поле | Тип | Ограничения / смысл |
|---|---|---|
| id | uuid | PK |
| user_id | uuid | FK → users, NN |
| role_code | varchar(32) | FK → roles, NN |
| scope_type | varchar(24) | Должен совпадать с `roles.scope_type` (проверка сервисом + trigger) |
| scope_id | uuid | NULL только для `platform`; иначе `tenant_id`, `customer_org_id` или `support`/`audit` |
| granted_by_user_id | uuid | Кто выдал |
| valid_from / valid_to | timestamptz | Срок действия |
| status | varchar(16) | `active`, `revoked`, `expired` |
| revoked_at / revoke_reason | timestamptz / varchar(200) | |

Partial unique: `(user_id, role_code, scope_type, coalesce(scope_id,'00000000-0000-0000-0000-000000000000')) WHERE status='active'`. Базовый доступ заказчика-физлица определяется наличием активного `customer_profiles`; роль `customer` может не требовать явной записи в `user_roles`.

**staff_profiles** — профиль сотрудника платформы (оператор, поддержка, аудитор).

| Поле | Тип | Смысл |
|---|---|---|
| user_id | uuid | PK, FK → users |
| department | varchar(100) | Например, «Техподдержка», «Аудит» |
| job_title | varchar(100) | |
| support_tier | varchar(8) | `l1`, `l2`, `l3`, NULL для не-поддержки |
| status | varchar(16) | `active`, `suspended` |
| created_at | timestamptz | |

**consents** — согласия субъекта.

| Поле | Тип | Смысл |
|---|---|---|
| id | uuid | PK |
| user_id | uuid | FK → users |
| consent_type | varchar(32) | `pd_processing`, `support_access`, `notifications` |
| document_version | varchar(32) | Версия текста согласия |
| granted_at / revoked_at | timestamptz | |
| ip / user_agent | inet / text | Доказательство волеизъявления |

### 3.2. `ncis_customer`

**customer_orgs** — организации-заказчики (ЮЛ).

| Поле | Тип | Ограничения / смысл |
|---|---|---|
| id | uuid | PK |
| bin | char(12) | UK, NN, контрольная сумма БИН проверяется сервисом |
| name_ru / name_kk | varchar(500) | NN |
| legal_address / actual_address | text | |
| bank_details | jsonb | `{bank_name, bik, iban, kbe}`; шифруется/маскируется в выдаче |
| contact_email / contact_phone | citext / varchar(20) | |
| status | varchar(16) | `draft`, `active`, `blocked` |
| created_by_user_id | uuid | Логическая ссылка на IAM |
| created_at / updated_at | timestamptz | |

**customer_profiles** — профиль заказчика-физлица или представителя ЮЛ.

| Поле | Тип | Ограничения / смысл |
|---|---|---|
| id | uuid | PK |
| user_id | uuid | UK, NN (логическая ссылка на `ncis_iam.users.id`) |
| profile_type | varchar(16) | `individual`, `representative` |
| customer_org_id | uuid | FK → customer_orgs, NULL для физлица |
| iin_encrypted | bytea | ИИН, шифрование KMS |
| iin_hash | char(64) | UK (для дедупликации/поиска), NN |
| iin_masked | varchar(14) | Например, `9505******12` |
| full_name_ru / full_name_kk | varchar(300) | |
| email / phone | citext / varchar(20) | |
| locale | char(2) | `ru` / `kk` |
| status | varchar(16) | `draft`, `active`, `blocked` |
| created_at / updated_at | timestamptz | |

**customer_org_members** — представители организации-заказчика.

| Поле | Тип | Смысл |
|---|---|---|
| customer_org_id | uuid | PK-часть, FK → customer_orgs |
| user_id | uuid | PK-часть, логическая ссылка на IAM |
| member_role | varchar(16) | `owner`, `signer`, `representative` |
| authority_document_id | uuid | Логическая ссылка на доверенность в `ncis_docs` (для `signer`) |
| status | varchar(16) | `invited`, `active`, `revoked` |
| invited_by_user_id | uuid | |
| joined_at | timestamptz | |

**customer_deal_history** — проекция истории сделок заказчика (обновляется событиями ядра; не источник истины).

| Поле | Тип | Смысл |
|---|---|---|
| id | uuid | PK |
| customer_org_id / customer_user_id | uuid | Владелец записи |
| application_id | uuid | UK, логическая ссылка на `ncis_core.applications.id` |
| public_number | varchar(40) | Номер заявки |
| tenant_id | uuid | Исполнитель |
| executor_name | varchar(500) | Денормализованное имя |
| expertise_type_code | varchar(32) | |
| status | varchar(32) | Статус заявки на момент проекции |
| contract_amount / currency | numeric(18,2) / char(3) | |
| outcome | varchar(24) | `closed`, `cancelled`, `rejected` |
| closed_at / updated_at | timestamptz | |

Индексы: `(customer_org_id, updated_at desc)`, `(customer_user_id, updated_at desc)`, `upper(public_number)`.

### 3.3. `ncis_executor`

**executor_orgs** — тенант, экспертная организация.

| Поле | Тип | Ограничения / смысл |
|---|---|---|
| id | uuid | PK (= `tenant_id`) |
| bin | char(12) | UK, NN |
| name_ru / name_kk / short_name | varchar(500) | NN |
| org_type | varchar(24) | `expert_organization`, `sro`, `chamber`, `other` |
| registration_no | varchar(64) | |
| legal_address / actual_address | text | |
| bank_details | jsonb | `{bank_name, bik, iban, kbe}` |
| contact_email / contact_phone | citext / varchar(20) | |
| public_description_ru / _kk | text | Для каталога исполнителей |
| logo_document_id | uuid | Логическая ссылка на `ncis_docs.documents.id` |
| status | varchar(16) | `onboarding`, `moderation`, `active`, `suspended`, `archived` |
| onboarding_completed_at | timestamptz | |
| created_at / updated_at | timestamptz | |

**executor_specializations**

| Поле | Тип | Смысл |
|---|---|---|
| tenant_id | uuid | FK → executor_orgs |
| expertise_type_id | uuid | Логическая ссылка на `ncis_core.expertise_types.id` |
| is_primary | boolean | |
| PK | `(tenant_id, expertise_type_id)` | |

**executor_employees** — сотрудники тенанта.

| Поле | Тип | Смысл |
|---|---|---|
| id | uuid | PK |
| tenant_id | uuid | FK → executor_orgs, NN |
| user_id | uuid | Логическая ссылка на IAM, NN |
| position | varchar(150) | |
| status | varchar(16) | `invited`, `active`, `suspended`, `dismissed` |
| hired_at | date | |
| created_at / updated_at | timestamptz | |

UK `(tenant_id, user_id)`; индекс `(user_id)`.

**experts** — эксперт тенанта (может быть связан с сотрудником или приглашённым экспертом).

| Поле | Тип | Смысл |
|---|---|---|
| id | uuid | PK |
| tenant_id | uuid | FK → executor_orgs, NN |
| employee_id | uuid | FK → executor_employees, NULL |
| user_id | uuid | Логическая ссылка на IAM, NN |
| full_name_ru / full_name_kk | varchar(300) | |
| iin_encrypted / iin_hash / iin_masked | bytea / char(64) / varchar(14) | Как у заказчика |
| status | varchar(16) | `candidate`, `active`, `suspended`, `inactive` |
| experience_since | date | |
| created_at / updated_at | timestamptz | |

UK `(tenant_id, user_id)`; индекс `(tenant_id, status)`.

**expert_attestations** — аттестаты экспертов.

| Поле | Тип | Смысл |
|---|---|---|
| id | uuid | PK |
| tenant_id | uuid | FK → executor_orgs, NN |
| expert_id | uuid | FK → experts, NN |
| attestation_no | varchar(64) | NN |
| expertise_type_id | uuid | Логическая ссылка на `ncis_core.expertise_types.id` |
| issued_by | varchar(300) | Кем выдан |
| issued_at / valid_from / valid_to | date | NN |
| status | varchar(16) | `valid`, `expired`, `revoked`, `pending` |
| document_id | uuid | Логическая ссылка на скан в `ncis_docs` |
| created_at / updated_at | timestamptz | |

Индексы: `(expert_id, valid_to)`, `(tenant_id, expertise_type_id, status)`.

**expert_competencies** — подтверждённые компетенции.

| Поле | Тип | Смысл |
|---|---|---|
| expert_id | uuid | PK-часть, FK → experts |
| expertise_type_id | uuid | PK-часть |
| attestation_id | uuid | FK → expert_attestations |
| level | varchar(16) | `basic`, `standard`, `lead` |
| PK | `(expert_id, expertise_type_id)` | |

Правило сервиса: назначение эксперта в команду допускается только при активном `experts.status='active'` и действующем аттестате с `valid_to >= plan_finish_date` (или явное предупреждение руководителю с обоснованием).

**executor_deal_history** — проекция истории сделок тенанта.

| Поле | Тип | Смысл |
|---|---|---|
| id | uuid | PK |
| tenant_id | uuid | FK → executor_orgs |
| application_id | uuid | UK, логическая ссылка на ядро |
| public_number | varchar(40) | |
| customer_name | varchar(500) | Денормализованное имя заказчика |
| expertise_type_code | varchar(32) | |
| status | varchar(32) | |
| contract_amount / currency | numeric(18,2) / char(3) | |
| started_at / closed_at | timestamptz | |
| outcome | varchar(24) | `closed`, `cancelled`, `rejected` |
| team_lead_expert_id | uuid | |
| updated_at | timestamptz | |

Индексы: `(tenant_id, updated_at desc)`, `(tenant_id, status)`.

## 4. Словарь таблиц: ядро и документы

### 4.1. `ncis_core` — справочники и конфигурация

**expertise_types** — виды (объекты) экспертизы.

| Поле | Тип | Смысл |
|---|---|---|
| id | uuid | PK |
| code | varchar(32) | UK, NN (например, `ARCH`, `CONSTR`, `ENG_NET`) |
| name_ru / name_kk | varchar(300) | NN |
| parent_id | uuid | FK → expertise_types, NULL |
| is_active | boolean | |
| sort_order | smallint | |

**regions** — регионы РК.

| Поле | Тип | Смысл |
|---|---|---|
| code | varchar(8) | PK (например, `AST`, `ALM`, `SHY`) |
| name_ru / name_kk | varchar(150) | NN |
| is_active | boolean | |

**document_types** — типы документов (справочник; конкретный перечень форм уточняется заказчиком).

| Поле | Тип | Смысл |
|---|---|---|
| id | uuid | PK |
| code | varchar(48) | UK, NN (например, `APP_ZAYAVLENIE`, `PROJECT_DOC`, `CONTRACT`, `AVR`, `EXPERT_CONCLUSION`) |
| name_ru / name_kk | varchar(300) | NN |
| category | varchar(24) | `application`, `contract`, `act`, `expert`, `other` |
| allowed_mime | text[] | Белый список MIME |
| max_size_mb | smallint | Лимит |
| is_generated | boolean | Генерируется системой |
| retention_years | smallint | Срок хранения |
| is_active | boolean | |

**document_requirement_sets** — версионируемый набор требований к комплектности.

| Поле | Тип | Смысл |
|---|---|---|
| id | uuid | PK |
| code | varchar(48) | NN |
| expertise_type_id | uuid | FK → expertise_types |
| tenant_id | uuid | NULL = базовый набор платформы; иначе доп. требования тенанта |
| version | integer | NN |
| status | varchar(16) | `draft`, `active`, `archived` |
| effective_from / effective_to | date | Период действия |
| created_by_user_id | uuid | |
| created_at | timestamptz | |

UK: `UNIQUE NULLS NOT DISTINCT (code, expertise_type_id, tenant_id, version)` (PostgreSQL 15+). Активный набор выбирается на дату подачи; приоритет — набор тенанта, затем базовый.

**document_requirements**

| Поле | Тип | Смысл |
|---|---|---|
| id | uuid | PK |
| set_id | uuid | FK → document_requirement_sets, on delete cascade |
| document_type_id | uuid | FK → document_types |
| stage | varchar(16) | `submission`, `contract`, `work`, `act` |
| is_mandatory | boolean | Обязательный/дополнительный |
| condition | jsonb | Условия применимости (например, `{"expertise_type":"..."}`), проверяются сервисом |
| label_ru / label_kk | varchar(300) | Подпись в чек-листе |
| sort_order | smallint | |

**number_masks** — маски индивидуальных номеров.

| Поле | Тип | Смысл |
|---|---|---|
| id | uuid | PK |
| code | varchar(32) | UK: `application`, `contract`, `act`, `support` |
| mask | varchar(128) | Например, `КВЭ-{YYYY}-{SEQ:6}`; токены `{YYYY}`, `{YY}`, `{MM}`, `{REGION}`, `{SEQ:N}` |
| scope | varchar(12) | `global`, `tenant` |
| reset_policy | varchar(12) | `never`, `yearly`, `monthly` |
| is_active | boolean | |
| description | varchar(300) | |

**number_sequences** — атомарные счётчики.

| Поле | Тип | Смысл |
|---|---|---|
| mask_id | uuid | FK → number_masks, PK-часть |
| period_key | varchar(8) | `YYYY`, `YYYYMM` или `GLOBAL` |
| scope_key | varchar(64) | `''` для global или `tenant_id` |
| last_value | bigint | NN |
| PK | `(mask_id, period_key, scope_key)` | |

Выдача номера: `INSERT ... ON CONFLICT DO UPDATE SET last_value = number_sequences.last_value + 1 RETURNING last_value` в транзакции создания сущности; при откате транзакции номер не расходуется. Номера не переиспользуются; уникальность `public_number` — на уровне приложения (по его БД) + unique index.

**templates** — версионируемые шаблоны документов.

| Поле | Тип | Смысл |
|---|---|---|
| id | uuid | PK |
| code | varchar(48) | `contract`, `contract_appendix`, `avr`, `expert_conclusion` |
| tenant_id | uuid | NULL = платформенный шаблон; иначе шаблон тенанта |
| version | integer | NN |
| locale | char(2) | `ru` / `kk` |
| status | varchar(16) | `draft`, `active`, `archived` |
| source_document_id | uuid | Логическая ссылка на файл шаблона (DOCX) в `ncis_docs` |
| placeholders_schema | jsonb | Белый список плейсхолдеров и их типы |
| effective_from / effective_to | date | |
| created_by_user_id | uuid | |

UK: `UNIQUE NULLS NOT DISTINCT (code, tenant_id, version, locale)`.

**status_transitions** — справочник допустимых переходов (для админ-UI, документации и валидации; бизнес-правила дополнительно проверяются в workflow-движке).

| Поле | Тип | Смысл |
|---|---|---|
| from_status / to_status | varchar(32) | PK-пара |
| allowed_roles | text[] | Коды ролей |
| requires_comment | boolean | |
| requires_documents | text[] | Коды типов документов, обязательных к наличию |
| is_active | boolean | |

### 4.2. `ncis_core` — заявки и экспертиза

**applications** — заявка/дело.

| Поле | Тип | Ограничения / смысл |
|---|---|---|
| id | uuid | PK |
| public_number | varchar(40) | NN; уникальный индекс по `upper(public_number)`; присваивается при создании, неизменяем |
| tenant_id | uuid | NN; логическая ссылка на `ncis_executor.executor_orgs.id`; индекс |
| customer_user_id | uuid | NN; создатель (логическая ссылка на IAM) |
| customer_org_id | uuid | NULL для физлица; логическая ссылка на `ncis_customer.customer_orgs.id` |
| expertise_type_id | uuid | FK → expertise_types, NN |
| requirement_set_id | uuid | FK → document_requirement_sets; NULL в `DRAFT`, фиксируется при подаче (`submit`) как снимок действующего набора |
| region_code | varchar(8) | FK → regions, NULL |
| title | varchar(255) | NN, краткое наименование объекта/работ |
| object_name | varchar(500) | NN |
| object_address | text | |
| description | text | |
| status | varchar(32) | NN; см. разд. 5 |
| source | varchar(16) | `customer`, `operator` |
| priority | smallint | 1–5, default 3 |
| planned_amount / currency | numeric(18,2) / char(3) | Предварительная сумма, `KZT` |
| deadline_at | timestamptz | Плановый срок |
| submitted_at / accepted_at / contract_signed_at / work_started_at / work_completed_at / act_signed_at / closed_at | timestamptz | Вехи процесса |
| status_changed_at | timestamptz | NN |
| row_version | integer | Оптимистическая блокировка, default 0 |
| created_at / updated_at | timestamptz | NN |

Индексы и поиск:
- `uq_applications_public_number` — `UNIQUE (upper(public_number))`;
- `ix_applications_tenant_status` — `(tenant_id, status, updated_at DESC)`;
- `ix_applications_customer_org` — `(customer_org_id, status, updated_at DESC)`;
- `ix_applications_customer_user` — `(customer_user_id, status, updated_at DESC)`;
- `ix_applications_type_created` — `(expertise_type_id, created_at DESC)`;
- `ix_applications_deadline` — `(tenant_id, deadline_at) WHERE status IN ('IN_PROGRESS','ACT_SIGNING')`;
- `ix_applications_number_trgm` — GIN `public_number gin_trgm_ops` для префиксного/нечёткого поиска;
- `ix_applications_fts` — GIN `to_tsvector('russian', title || ' ' || object_name || ' ' || coalesce(object_address,''))` (плюс отдельный словарь/конфиг для казахского при необходимости).

**application_assignments** — история назначения исполнителя.

| Поле | Тип | Смысл |
|---|---|---|
| id | uuid | PK |
| application_id | uuid | FK → applications, on delete restrict |
| tenant_id | uuid | Логическая ссылка на исполнителя |
| method | varchar(24) | `customer_choice`, `operator_routing`, `reassignment` |
| assigned_by_user_id | uuid | |
| reason | varchar(500) | Для переназначения |
| status | varchar(12) | `active`, `ended` |
| assigned_at / ended_at | timestamptz | |

Partial unique: один активный tenant на заявку.

**application_participants** — участники заявки для ABAC, поиска и чата.

| Поле | Тип | Смысл |
|---|---|---|
| id | uuid | PK |
| application_id | uuid | FK → applications, on delete cascade |
| user_id | uuid | Логическая ссылка на IAM |
| party | varchar(12) | `customer`, `executor`, `operator`, `support` |
| role_code | varchar(32) | `customer`, `customer_signer`, `team_lead`, `expert`, `signer`, `support_agent` |
| access_source | varchar(24) | `owner`, `org_member`, `team_member`, `support_grant`, `operator` |
| access_expires_at | timestamptz | Для временного доступа поддержки/оператора |
| added_at / removed_at | timestamptz | |

Partial unique по активной записи `(application_id, user_id, party, role_code) WHERE removed_at IS NULL`; индексы по `user_id` и `application_id`.

**application_status_history** — неизменяемая история статусов (бизнес-таймлайн).

| Поле | Тип | Смысл |
|---|---|---|
| id | bigserial | PK |
| application_id | uuid | FK → applications, NN |
| from_status / to_status | varchar(32) | |
| sub_status | varchar(48) | Детализация (например, `CONTRACT_ON_CUSTOMER_SIGNING`) |
| actor_user_id | uuid | NULL для системных переходов |
| actor_role | varchar(32) | |
| comment | text | Обязателен для возвратов/отказов/отмены |
| metadata | jsonb | `contract_id`, `act_id`, `document_version_id` и т. п. |
| created_at | timestamptz | NN |

Триггер: `BEFORE UPDATE OR DELETE` → исключение; только INSERT/SELECT.

**completeness_checks** — результаты проверки комплектности.

| Поле | Тип | Смысл |
|---|---|---|
| id | uuid | PK |
| application_id | uuid | FK → applications |
| attempt_no | integer | NN, UK `(application_id, attempt_no)` |
| result | varchar(16) | `accepted`, `needs_rework`, `rejected` |
| checklist_snapshot | jsonb | Снимок требований и документов (requirement_id, doc_type, mandatory, version_id, статус) |
| comment | text | Обязателен при `needs_rework`/`rejected` |
| checked_by_user_id | uuid | |
| checked_at | timestamptz | NN |

**contracts** — договоры.

| Поле | Тип | Смысл |
|---|---|---|
| id | uuid | PK |
| application_id | uuid | FK → applications, NN |
| tenant_id | uuid | Денормализация для RLS/поиска, NN |
| customer_org_id / customer_user_id | uuid | Заказчик |
| template_id | uuid | FK → templates |
| template_version | integer | |
| number | varchar(40) | Номер договора (маска `contract`), UK |
| current_document_id | uuid | Логическая ссылка на `ncis_docs.documents.id` (текущая версия) |
| status | varchar(32) | `draft`, `on_customer_signing`, `on_executor_signing`, `signed`, `declined`, `superseded`, `terminated` |
| amount / currency / vat_rate | numeric(18,2) / char(3) / numeric(5,2) | |
| starts_at / ends_at | date | Сроки |
| signed_at | timestamptz | Момент подписания обеими сторонами |
| row_version | integer | |
| created_at / updated_at | timestamptz | |

Partial unique: `(application_id) WHERE status NOT IN ('superseded','terminated','declined')`; индекс `(tenant_id, status)`. История версий и подписей — в `ncis_docs`.

**acts** — акты выполненных работ (АВР).

| Поле | Тип | Смысл |
|---|---|---|
| id | uuid | PK |
| application_id | uuid | FK → applications, NN |
| contract_id | uuid | FK → contracts, NN |
| tenant_id | uuid | NN |
| template_id / template_version | uuid / integer | |
| number | varchar(40) | Номер АВР, UK |
| current_document_id | uuid | Логическая ссылка на `ncis_docs.documents.id` |
| status | varchar(32) | `draft`, `on_executor_signing`, `on_customer_signing`, `signed`, `declined`, `superseded` |
| period_from / period_to | date | Период работ |
| amount / currency | numeric(18,2) / char(3) | |
| signed_at | timestamptz | |
| row_version | integer | |
| created_at / updated_at | timestamptz | |

Partial unique: `(application_id) WHERE status NOT IN ('superseded','declined')`.

**expert_teams**

| Поле | Тип | Смысл |
|---|---|---|
| id | uuid | PK |
| application_id | uuid | UK, FK → applications |
| tenant_id | uuid | NN |
| leader_expert_id | uuid | Логическая ссылка на `ncis_executor.experts.id` |
| status | varchar(16) | `forming`, `active`, `disbanded` |
| formed_by_user_id | uuid | |
| formed_at / disbanded_at | timestamptz | |

**expert_team_members**

| Поле | Тип | Смысл |
|---|---|---|
| team_id | uuid | FK → expert_teams |
| expert_id | uuid | Логическая ссылка на эксперта |
| tenant_id | uuid | NN |
| member_role | varchar(16) | `leader`, `expert`, `signer` |
| assigned_by_user_id | uuid | |
| assigned_at | timestamptz | |
| removed_at | timestamptz | NULL = активен |
| removed_reason | varchar(300) | |

Partial unique: `(team_id, expert_id) WHERE removed_at IS NULL`. Сервис проверяет, что все эксперты принадлежат тому же `tenant_id`, активны, имеют аттестат/компетенцию по типу экспертизы заявки.

**expert_reviews** — цикл подготовки заключения.

| Поле | Тип | Смысл |
|---|---|---|
| id | uuid | PK |
| application_id | uuid | FK → applications, NN |
| team_id | uuid | FK → expert_teams, NN |
| status | varchar(16) | `draft`, `in_review`, `on_signing`, `signed`, `superseded` |
| conclusion_document_id | uuid | Логическая ссылка на документ заключения |
| submitted_at / signed_at | timestamptz | |
| created_at / updated_at | timestamptz | |

Partial unique: одна активная запись `(application_id)` со статусом не `superseded` (при необходимости нескольких заключений — ослабить до `(application_id, round_no)`).

**remarks** — замечания экспертов.

| Поле | Тип | Смысл |
|---|---|---|
| id | uuid | PK |
| application_id | uuid | FK → applications, NN |
| review_id | uuid | FK → expert_reviews, NN |
| author_expert_id | uuid | Логическая ссылка на эксперта |
| section_ref / page_ref | varchar(100) | Раздел/лист/страница документа |
| severity | varchar(12) | `info`, `minor`, `major`, `critical` |
| title | varchar(300) | NN |
| description | text | NN |
| status | varchar(16) | `open`, `answered`, `closed` |
| due_at | timestamptz | Срок ответа заказчика |
| closed_at | timestamptz | |
| created_at / updated_at | timestamptz | |

Индексы: `(application_id, status)`, `(review_id)`, `(due_at) WHERE status <> 'closed'`.

**remark_responses** — ответы на замечания (неизменяемы).

| Поле | Тип | Смысл |
|---|---|---|
| id | uuid | PK |
| remark_id | uuid | FK → remarks, on delete restrict |
| author_user_id | uuid | |
| party | varchar(12) | `customer`, `expert` |
| comment | text | |
| document_version_id | uuid | Логическая ссылка на новую версию документа в `ncis_docs` |
| decision | varchar(12) | Для эксперта: `accepted`, `rejected`, `info` |
| created_at | timestamptz | NN |

Триггер: запрет UPDATE/DELETE. Логика: ответ заказчика переводит замечание в `answered`; эксперт принимает (`closed`) или отклоняет (`open`, с новым ответом).

### 4.3. `ncis_docs` — документы, версии, подписи

**documents** — логический документ (контейнер версий).

| Поле | Тип | Смысл |
|---|---|---|
| id | uuid | PK |
| application_id | uuid | Логическая ссылка на заявку; NULL для документов профиля/шаблонов |
| tenant_id | uuid | NULL для платформенных/заказчиковых документов |
| customer_org_id / customer_user_id | uuid | Владелец со стороны заказчика |
| doc_type_id | uuid | Логическая ссылка на `ncis_core.document_types.id` |
| requirement_id | uuid | Логическая ссылка на требование чек-листа |
| stage | varchar(16) | `submission`, `contract`, `work`, `act`, `chat`, `profile`, `template`, `other` |
| owner_party | varchar(12) | `customer`, `executor`, `expert`, `platform` |
| title | varchar(500) | Отображаемое имя |
| is_generated | boolean | Создан системой из шаблона |
| source_ref_type / source_ref_id | varchar(32) / uuid | `contract`, `act`, `expert_review` |
| source_template_id / template_version | uuid / integer | Для сгенерированных |
| status | varchar(16) | `active`, `superseded`, `archived` |
| current_version_id | uuid | Логическая ссылка на `document_versions.id` (последняя) |
| created_by_user_id | uuid | |
| created_at / updated_at | timestamptz | |

CHECK: хотя бы один из `application_id`, `tenant_id`, `customer_org_id`, `customer_user_id` заполнен. Индексы: `(application_id, doc_type_id, stage)`, `(tenant_id, status)`, `(source_ref_type, source_ref_id)`.

**document_versions** — неизменяемые версии файлов.

| Поле | Тип | Смысл |
|---|---|---|
| id | uuid | PK |
| document_id | uuid | FK → documents, NN, on delete restrict |
| version_no | integer | NN, UK `(document_id, version_no)` |
| storage_key | text | UK, NN; ключ объекта в S3 |
| file_name | varchar(500) | Исходное/итоговое имя |
| mime_type | varchar(127) | Определяется по содержимому (magic bytes), не только по расширению |
| size_bytes | bigint | NN, > 0 |
| sha256 | char(64) | NN; контрольная сумма исходного файла |
| uploaded_by_user_id | uuid | NULL для системной генерации |
| upload_source | varchar(16) | `web`, `chat`, `generated`, `integration`, `template` |
| template_id / template_version | uuid / integer | Для сгенерированных |
| data_snapshot_hash | char(64) | Хеш канонического снимка данных подстановки |
| generation_params | jsonb | Язык, формат, версия движка |
| created_at | timestamptz | NN |

Триггер: `BEFORE UPDATE OR DELETE` → исключение. Дубликат файла в рамках одного документа запрещён сервисом (проверка `(document_id, sha256)`); same file can be attached to different documents with separate versions. Индексы: `(document_id, version_no DESC)`, `(sha256)`.

**file_scans** — результаты антивирусной проверки (append-only).

| Поле | Тип | Смысл |
|---|---|---|
| id | uuid | PK |
| document_version_id | uuid | FK → document_versions |
| scanner | varchar(32) | `clamav` |
| scanner_version | varchar(64) | |
| status | varchar(12) | `clean`, `infected`, `failed` |
| threat_name | varchar(200) | |
| details | jsonb | |
| scanned_at | timestamptz | NN |

Актуальный статус версии — последний `file_scans` по `scanned_at`. Скачивание разрешено только при `clean`. Заражённые файлы карантинятся (отдельный префикс, без выдачи).

**signature_requests** — задания на подпись.

| Поле | Тип | Смысл |
|---|---|---|
| id | uuid | PK |
| document_version_id | uuid | FK → document_versions, NN |
| application_id | uuid | Денормализация для запросов/RLS |
| required_party | varchar(12) | `customer`, `executor` |
| required_role | varchar(32) | `customer`, `customer_signer`, `executor_signer`, `expert`, `team_lead` |
| signer_user_id | uuid | Конкретный подписант (назначается при создании/принятии очереди) |
| signer_org_id | uuid | `customer_org_id` или `tenant_id` |
| order_no | smallint | Очередность (1, 2, ...) |
| status | varchar(16) | `pending`, `signed`, `declined`, `cancelled`, `expired` |
| decline_reason | text | Обязателен при `declined` |
| expires_at | timestamptz | |
| completed_at | timestamptz | |
| created_by_user_id | uuid | |
| created_at / updated_at | timestamptz | |

Partial unique: `(document_version_id, required_party, required_role) WHERE status IN ('pending','signed')`; индекс `(application_id, status)`, `(signer_user_id, status)`.

**signatures** — валидные подписи ЭЦП.

| Поле | Тип | Смысл |
|---|---|---|
| id | uuid | PK |
| signature_request_id | uuid | UK, FK → signature_requests |
| document_version_id | uuid | FK → document_versions, NN |
| signer_user_id | uuid | Логическая ссылка на IAM |
| signer_role | varchar(32) | Роль на момент подписания |
| certificate_id | uuid | Логическая ссылка на `ncis_iam.user_certificates.id` |
| certificate_serial / certificate_fingerprint_sha256 | varchar(128) / char(64) | Снимок идентификаторов сертификата |
| signing_method | varchar(24) | `ncalayer`, `egov_mobile`; `ncanode` — только демо-стенд (CMS тестовым ключом + проверка `/cms/verify`) |
| signature_format | varchar(16) | `cms` (CMS/PKCS#7, отсоединённая) |
| signature_artifact_key | text | Ключ объекта с файлом подписи в S3 |
| signature_sha256 / signed_hash_sha256 | char(64) | Хеш артефакта и подписанный хеш версии |
| signed_at | timestamptz | Время подписи (из штампа/подписи, сверенное с серверным) |
| verified_at | timestamptz | Время серверной проверки |
| verification_status | varchar(16) | `valid` (в `signatures` попадают только валидные) |
| verification_details | jsonb | Отчёт проверки CMS (NCANode): `valid`, статус подписанта, `ades_level`, сертификат (subject/issuer/serial), отзыв, TSP, время проверки; в демо-стенде — также подписанный `intent` для повторной проверки. Заполняется для `signing_method='ncanode'` |
| ocsp_status | varchar(16) | `good`, `revoked`, `unknown` |
| ocsp_checked_at | timestamptz | |
| timestamp_token_key | text | Ключ объекта с TSP-токеном (метка времени) |
| timestamp_at | timestamptz | |
| ip / user_agent | inet / text | |
| created_at | timestamptz | NN |

CHECK: `signature_request_id` уникален; `signed_hash_sha256` должен совпадать с `document_versions.sha256` (проверка сервисом и триггером-валидатором). Неуспешные попытки в таблицу не пишутся — только в аудит.

## 5. Словарь таблиц: чаты, поддержка, интеграция, аудит

### 5.1. `ncis_collab`

**chat_threads**

| Поле | Тип | Смысл |
|---|---|---|
| id | uuid | PK |
| thread_type | varchar(16) | `application`, `support` |
| application_id | uuid | Логическая ссылка на заявку; для чата сделки |
| ticket_id | uuid | FK → support_tickets (для чата поддержки) |
| tenant_id | uuid | Тенант заявки (для RLS/поиска) |
| customer_org_id | uuid | Для RLS/фильтра |
| status | varchar(12) | `active`, `read_only`, `closed` |
| created_at / closed_at | timestamptz | |

CHECK: ровно одно из `application_id` / `ticket_id` заполнено. Partial unique: один активный application-тред на заявку; один support-тред на тикет.

**chat_members**

| Поле | Тип | Смысл |
|---|---|---|
| thread_id | uuid | FK → chat_threads, PK-часть |
| user_id | uuid | PK-часть, логическая ссылка на IAM |
| member_role | varchar(16) | `customer`, `executor`, `support`, `system` |
| can_write | boolean | |
| joined_at / left_at | timestamptz | |
| last_read_at | timestamptz | Для счётчиков непрочитанного |

**messages**

| Поле | Тип | Смысл |
|---|---|---|
| id | uuid | PK |
| thread_id | uuid | FK → chat_threads, NN |
| sender_user_id | uuid | NULL для системных сообщений |
| sender_role | varchar(16) | `customer`, `executor`, `support`, `system` |
| message_type | varchar(12) | `text`, `image`, `video`, `file`, `gif`, `system` |
| body | text | Текст (в т.ч. подпись к медиа); для `system` — ключ шаблона; рендер на клиенте |
| visibility | varchar(20) | `participants` (видят все участники треда) / `internal_support` (только поддержка) |
| reply_to_message_id | uuid | FK → messages, NULL |
| client_msg_id | uuid | Идемпотентность отправки; UK `(thread_id, client_msg_id)` |
| created_at / edited_at / deleted_at | timestamptz | Мягкое удаление — только автор или поддержка, с записью в аудит; тело сохраняется для аудита/модерации |

Индекс: `(thread_id, created_at DESC)`; `(thread_id, id)` для курсорной пагинации. Контент проходит санитизацию; HTML не исполняется.

**message_attachments**

| Поле | Тип | Смысл |
|---|---|---|
| id | uuid | PK |
| message_id | uuid | FK → messages, on delete restrict |
| kind | varchar(12) | `photo`, `video`, `file`, `gif` |
| storage_key | text | UK, NN; префикс `tenant/...` или `customer/...` |
| file_name | varchar(500) | |
| mime_type | varchar(127) | По magic bytes; белый список для медиа |
| size_bytes | bigint | |
| sha256 | char(64) | NN |
| width / height | integer | Для изображений/видео |
| duration_ms | integer | Для видео/GIF |
| scan_status | varchar(12) | `pending`, `clean`, `infected`, `failed` |
| created_at | timestamptz | NN |

Выдача вложения — только при `clean` и после проверки членства в треде; presigned URL TTL ≤ 5 мин. Исполняемые файлы, HTML/SVG/JS и архивы с исполняемым содержимым блокируются на этапе загрузки (белый список MIME).

**support_tickets**

| Поле | Тип | Смысл |
|---|---|---|
| id | uuid | PK |
| public_number | varchar(32) | UK, NN, по маске `SUP-{YYYY}-{SEQ:6}` |
| created_by_user_id | uuid | Логическая ссылка на IAM |
| linked_user_id | uuid | Пользователь, с проблемой которого связан тикет (может отличаться от автора) |
| application_id | uuid | Логическая ссылка на заявку, NULL |
| tenant_id | uuid | Логическая ссылка на тенанта, NULL |
| subject | varchar(300) | NN |
| category | varchar(24) | `auth_ecp`, `documents`, `access`, `application`, `integration`, `other` |
| priority | varchar(12) | `low`, `normal`, `high`, `critical` |
| status | varchar(16) | `new`, `in_progress`, `waiting_user`, `resolved`, `closed`, `reopened` |
| assignee_user_id | uuid | Сотрудник поддержки (логическая ссылка на IAM) |
| first_response_at / resolved_at / closed_at | timestamptz | |
| sla_first_response_at / sla_resolve_at | timestamptz | Расчётные дедлайны SLA |
| satisfaction_score | smallint | 1–5, только после `resolved`/`closed` |
| created_at / updated_at | timestamptz | NN |

Индексы: `(status, priority, sla_resolve_at)`, `(assignee_user_id, status)`, `(created_by_user_id, created_at DESC)`, `(application_id)`.

**ticket_events** — неизменяемый журнал тикета.

| Поле | Тип | Смысл |
|---|---|---|
| id | bigserial | PK |
| ticket_id | uuid | FK → support_tickets |
| actor_user_id | uuid | NULL для системы |
| event_type | varchar(32) | `created`, `assigned`, `status_changed`, `priority_changed`, `linked`, `access_requested`, `access_granted`, `access_revoked`, `sla_breached`, `rated`, `reopened` |
| from_value / to_value | varchar(128) | |
| comment | text | |
| created_at | timestamptz | NN |

**support_access_grants** — временный доступ поддержки к данным пользователя/заявки.

| Поле | Тип | Смысл |
|---|---|---|
| id | uuid | PK |
| ticket_id | uuid | FK → support_tickets, NN |
| support_user_id | uuid | Кому запрошен/выдан доступ |
| requested_by_user_id | uuid | Сотрудник поддержки, инициировавший запрос |
| granted_by_user_id | uuid | Кто подтвердил (владелец данных или OP в break-glass); NULL до подтверждения |
| scope | varchar(24) | `profile`, `application_meta`, `application_documents` |
| application_id | uuid | Обязателен для application_* scope |
| reason | text | NN |
| status | varchar(12) | `pending`, `active`, `rejected`, `revoked`, `expired` |
| valid_until | timestamptz | NN, по умолчанию +72 ч, максимум 7 суток |
| revoked_at | timestamptz | |
| created_at | timestamptz | NN |

CHECK: `scope='application_documents'` требует `application_id`; активный грант (`status='active'`, `valid_until > now()`) создаёт запись в `ncis_core.application_participants` (`party='support'`, `access_expires_at=valid_until`) и в аудите; по истечении срока/отзыве проекция деактивируется воркером.

**notifications**

| Поле | Тип | Смысл |
|---|---|---|
| id | uuid | PK |
| user_id | uuid | Получатель (логическая ссылка на IAM) |
| channel | varchar(12) | `in_app`, `email`, `sms` |
| type | varchar(48) | Код события (например, `application.status_changed`) |
| entity_type / entity_id | varchar(32) / uuid | Ссылка на объект |
| payload | jsonb | Параметры шаблона (без лишних ПДн) |
| status | varchar(12) | `pending`, `sent`, `failed`, `read` |
| created_at / sent_at / read_at | timestamptz | |

### 5.2. `ncis_integration`

**outbox_messages**

| Поле | Тип | Смысл |
|---|---|---|
| id | uuid | PK |
| event_id | uuid | UK, NN; идемпотентный идентификатор доменного события |
| aggregate_type / aggregate_id | varchar(32) / uuid | Заявка, документ, подпись |
| application_id / tenant_id | uuid | Для трассировки и RLS |
| event_type | varchar(64) | Например, `application.status_changed`, `document.signed` |
| payload | jsonb | Каноническое сообщение для портала |
| idempotency_key | varchar(128) | UK, NN |
| status | varchar(12) | `pending`, `processing`, `sent`, `failed`, `dead` |
| attempt_count | integer | default 0 |
| next_attempt_at / locked_at / sent_at | timestamptz | |
| locked_by | varchar(64) | Идентификатор воркера |
| last_error_code / last_error_text | varchar(64) / text | |
| created_at | timestamptz | NN |

Индекс: `(status, next_attempt_at) WHERE status IN ('pending','failed')`; `(application_id, created_at DESC)`.

**inbox_messages**

| Поле | Тип | Смысл |
|---|---|---|
| id | uuid | PK |
| external_message_id | varchar(128) | UK, NN (дедупликация) |
| source | varchar(32) | `state_portal` |
| message_type | varchar(64) | `status_update`, `receipt`, `error`, `info_request` |
| application_id | uuid | Логическая ссылка |
| correlation_id | varchar(128) | |
| payload | jsonb | |
| payload_sha256 | char(64) | NN |
| signature_verified | boolean | Результат проверки подписи отправителя |
| processing_status | varchar(12) | `received`, `processed`, `failed`, `ignored` |
| error_code / error_text | varchar(64) / text | |
| attempt_count | integer | |
| received_at / processed_at | timestamptz | |

**portal_receipts**

| Поле | Тип | Смысл |
|---|---|---|
| id | uuid | PK |
| outbox_message_id / inbox_message_id | uuid | Одно из полей заполнено (CHECK) |
| receipt_no | varchar(128) | NN |
| receipt_type | varchar(24) | `delivery`, `acceptance`, `status`, `error` |
| portal_status | varchar(64) | Статус в терминах портала |
| status_code | varchar(32) | |
| payload_sha256 | char(64) | |
| payload | jsonb | Ограниченный доступ |
| received_at | timestamptz | NN |

UK: `(receipt_no, receipt_type, coalesce(outbox_message_id, inbox_message_id))`; индекс по `application_id` (при наличии).

**integration_errors** — журнал ошибок обмена.

| Поле | Тип | Смысл |
|---|---|---|
| id | uuid | PK |
| direction | varchar(4) | `out`, `in` |
| outbox_message_id / inbox_message_id | uuid | Ссылка на сообщение |
| application_id | uuid | |
| error_code | varchar(64) | `HTTP_TIMEOUT`, `AUTH_FAILED`, `UNMAPPED_STATUS`, `SIGNATURE_INVALID`… |
| error_text | text | Без ПДн/секретов |
| retryable | boolean | |
| attempt_no | integer | |
| created_at | timestamptz | NN |
| resolved_at / resolved_by_user_id / resolution_note | timestamptz / uuid / text | Ручное урегулирование |

Индекс: `(resolved_at, created_at DESC) WHERE resolved_at IS NULL`; `(application_id)`.

**integration_exchange_log** — журнал обмена (read-only, партиционирование по месяцам).

| Поле | Тип | Смысл |
|---|---|---|
| id | bigserial | PK |
| direction | varchar(4) | `out`, `in` |
| message_id | uuid | outbox/inbox id |
| external_message_id | varchar(128) | |
| application_id | uuid | |
| event_type / portal_status | varchar(64) | |
| receipt_no | varchar(128) | |
| http_status | smallint | |
| duration_ms | integer | |
| result | varchar(12) | `success`, `retry`, `error` |
| error_code | varchar(64) | |
| created_at | timestamptz | NN |

### 5.3. `ncis_audit`

**audit_log** — append-only журнал действий.

| Поле | Тип | Смысл |
|---|---|---|
| id | uuid | PK |
| occurred_at | timestamptz | NN, время события (UTC) |
| chain_seq | bigint | NN, сквозной номер в хеш-цепочке (выдаёт single-writer коллектор) |
| action_code | varchar(64) | `auth.login`, `application.status_changed`, `document.version_created`, `document.signed`, `support.access_granted`, `admin.role_granted`… |
| actor_user_id | uuid | NULL для системы |
| actor_role / actor_scope_type / actor_scope_id | varchar(32) / varchar(24) / uuid | Контекст полномочий на момент действия |
| tenant_id / customer_org_id / application_id | uuid | Область действия |
| entity_type / entity_id | varchar(32) / uuid | Объект действия |
| outcome | varchar(12) | `success`, `denied`, `error` |
| request_id / correlation_id | varchar(64) | |
| ip / user_agent | inet / text | |
| payload_redacted | jsonb | Минимизированные детали (без ПДн, секретов, тел документов) |
| prev_hash / record_hash | char(64) | Хеш-цепочка |
| created_at | timestamptz | Время записи |

Индексы: `(occurred_at DESC)`, `(actor_user_id, occurred_at DESC)`, `(entity_type, entity_id, occurred_at DESC)`, `(application_id, occurred_at DESC)`, `(action_code, occurred_at DESC)`, `(tenant_id, occurred_at DESC)`. Партиционирование по `occurred_at` (месяц). Права: коллектор — только `INSERT`; аудитор — `SELECT` через представление/сервис; `UPDATE/DELETE` запрещены триггером и правами. Целостность цепочки проверяется периодической задачей и при экспорте.

**audit_anchors**

| Поле | Тип | Смысл |
|---|---|---|
| id | uuid | PK |
| period_from / period_to | timestamptz | NN |
| first_chain_seq / last_chain_seq | bigint | |
| last_record_hash | char(64) | |
| record_count | integer | |
| anchor_hash | char(64) | Хеш корня периода |
| anchor_signature | text | Опционально: подпись ЭЦП ответственного |
| external_ref | varchar(200) | Ссылка на внешнее хранилище/реестр якорей |
| created_at | timestamptz | NN |

**audit_exports**

| Поле | Тип | Смысл |
|---|---|---|
| id | uuid | PK |
| requested_by_user_id | uuid | Аудитор/оператор |
| filter | jsonb | Период, действия, области |
| reason | text | NN (цель выгрузки) |
| status | varchar(12) | `pending`, `ready`, `failed`, `expired` |
| file_storage_key | text | Шифрованный файл в S3, TTL |
| row_count | integer | |
| created_at / ready_at / expires_at | timestamptz | |

## 6. Статусная модель заявки

### 6.1. Статусы

| Статус | Назначение | Кто видит/действует |
|---|---|---|
| `DRAFT` | Черновик; номер уже присвоен | Заказчик (владелец/представитель) |
| `SUBMITTED` | Подана, ожидает проверки комплектности | Исполнитель (тенант): `team_lead`/`tenant_admin` |
| `COMPLETENESS_REWORK` | Возвращена на доработку | Заказчик |
| `COMPLETENESS_REJECTED` | Отклонена по результатам проверки (терминальный) | Все участники, read-only |
| `CONTRACT_SIGNING` | Комплектность принята; формируется и подписывается договор | Заказчик, подписант исполнителя |
| `IN_PROGRESS` | Договор подписан; экспертное рассмотрение, замечания, ответы, заключение | Команда, заказчик |
| `ACT_SIGNING` | Работы завершены; формируется и подписывается АВР | Подписант исполнителя, заказчик |
| `CLOSED` | АВР подписан обеими сторонами; дело закрыто (терминальный) | Все участники, read-only |
| `CANCELLED` | Отменена/прекращена (терминальный) | Все участники, read-only |

`SUSPENDED` (приостановка) — задел на будущее, в 1-ю очередь не включается. Детализация этапа хранится в статусах дочерних сущностей (`contracts.status`, `acts.status`, `expert_reviews.status`) и отражается в `sub_status` истории; UI показывает подэтап в степпере.

### 6.2. Матрица переходов

| Из → В | Инициатор (роль) | Обязательные условия / проверки | Результат и побочные эффекты |
|---|---|---|---|
| `DRAFT` → `SUBMITTED` | `customer`, `customer_signer`, `operator_admin` | Заполнены обязательные поля; документы по снимку набора требований: все применимые обязательные загружены, `clean`, актуальны (если для типа экспертизы не включён флаг `allow_incomplete_submission`); `tenant_id` указан | `submitted_at`, снимок чек-листа, `application_assignments` (active), `application_participants` для тенанта, уведомление тенанту, outbox-событие |
| `SUBMITTED` → `COMPLETENESS_REWORK` | `team_lead`, `tenant_admin` | `completeness_check.result=needs_rework`; комментарий обязателен; доступ к заявке своего тенанта | `completeness_checks`, уведомление заказчику, заявка снова доступна для правок |
| `COMPLETENESS_REWORK` → `SUBMITTED` | `customer`, `customer_signer` | Исправлены замечания/добавлены документы; повторная валидация | Новый `attempt_no`; уведомление тенанту |
| `SUBMITTED` → `COMPLETENESS_REJECTED` | `team_lead`, `tenant_admin` | Комментарий обязателен | Терминальный статус, уведомление, чат/документы read-only |
| `SUBMITTED` → `CONTRACT_SIGNING` | `team_lead`, `tenant_admin` | `completeness_check.result=accepted`; активные шаблоны договора и приложений (RU/KK); активный шаблон/реквизиты сторон | `accepted_at`; создаётся договор (`draft`), номер по маске `contract`; генерируются договор + приложения (снимок данных); создаются `signature_requests`: заказчик (order 1), подписант исполнителя (order 2, ожидает order 1); `contract.status=on_customer_signing`; уведомления |
| `CONTRACT_SIGNING` → `IN_PROGRESS` | Система (автоматически) | Обе обязательные подписи договора валидны для актуальной версии; `contract.status=signed` | `contract_signed_at`, `work_started_at`; считается `work_started_at`; создаётся чат сделки; `expert_teams` в статусе `forming`; уведомления; outbox-событие |
| `CONTRACT_SIGNING` → `CANCELLED` | `customer`, `tenant_admin`, `operator_admin` | Причина обязательна; если подписан только одной стороной — договор `terminated` | Терминальный статус, уведомления, отзыв pending-запросов подписи |
| `IN_PROGRESS` → `ACT_SIGNING` | `team_lead` | Активная команда; все `remarks.status=closed`; `expert_reviews.status=signed`; действующий договор | `work_completed_at`; создаётся АВР (`draft`), номер по маске `act`; генерация АВР по шаблону; `signature_requests`: подписант исполнителя (order 1), заказчик (order 2); `acts.status=on_executor_signing`; уведомления |
| `ACT_SIGNING` → `CLOSED` | Система (автоматически) | Обе подписи АВР валидны для актуальной версии; `acts.status=signed` | `act_signed_at`, `closed_at`; проекции истории сделок; уведомления; outbox-событие; документы и чат переходят в read-only |
| `ACT_SIGNING` → `IN_PROGRESS` | `customer` (отказ от подписания АВР) или `team_lead` (отзыв АВР) | Причина обязательна; `acts.status=declined` (отказ) или `superseded` (отзыв); pending-запросы отменяются | Возврат к работам; при следующем завершении последний АВР перегенерируется (новая версия, номер сохраняется) либо создаётся новый; история сохраняется |
| `DRAFT`/`SUBMITTED`/`COMPLETENESS_REWORK`/`CONTRACT_SIGNING` → `CANCELLED` | `customer` (до Contract signing), `operator_admin` | Причина обязательна | Терминальный статус; отзыв pending-подписей; уведомления |
| `IN_PROGRESS`/`ACT_SIGNING` → `CANCELLED` | Только `operator_admin` (прекращение сделки) | Причина, юридическое основание; двойное подтверждение (step-up MFA) | Договор `terminated`; всё read-only; аудит; уведомления |

Общие правила:
- Переходы выполняет только workflow-движок; прямой `PATCH status` запрещён. Каждый переход — отдельная транзакция с блокировкой строки заявки (`SELECT ... FOR UPDATE`), проверкой `row_version`, записью `application_status_history`, outbox и аудита.
- Если предусловие не выполнено — `409 Conflict` с машиночитаемым кодом и списком нарушений; если нет прав — `403`.
- Автоматические переходы идемпотентны: повторная обработка события подписи не создаёт дубль истории/уведомлений.

## 7. Нумерация, поиск, индексы

### 7.1. Маска и выдача номера

- Маска по умолчанию для заявки: `КВЭ-{YYYY}-{SEQ:6}` → `КВЭ-2026-000123`. Допустимые токены: `{YYYY}`, `{YY}`, `{MM}`, `{REGION}` (код региона заявки), `{SEQ:N}` (N от 4 до 8, zero-padded). Маска проверяется при сохранении; неизвестный токен → ошибка валидации.
- `period_key` зависит от `reset_policy`: `yearly` → `YYYY`, `monthly` → `YYYYMM`, `never` → `GLOBAL`. `scope_key` = `''` для `global` или `tenant_id` для `tenant` (например, у каждой экспертной организации своя нумерация договоров).
- Выдача в одной транзакции с созданием сущности:

```sql
INSERT INTO number_sequences (mask_id, period_key, scope_key, last_value)
VALUES (:mask_id, :period_key, :scope_key, 1)
ON CONFLICT (mask_id, period_key, scope_key)
DO UPDATE SET last_value = number_sequences.last_value + 1
RETURNING last_value;
-- сформировать public_number; вставить application/contract/act/ticket
```

- Номер **неизменяем** (триггер `BEFORE UPDATE` отклоняет изменение `public_number`/`number`), не переиспользуется при отмене; пропуски при откате транзакции не возникают.
- Для быстрого поиска: точное совпадение и префикс по `upper(public_number)`; триграммный индекс — для «почти точного» ввода. Нормализация: trim, uppercase, `Ё→Е`; латинские гомоглифы в кириллических номерах можно обрабатывать отдельным индексом/словарём (опция).

### 7.2. Поисковая проекция `application_search_index` (`ncis_core`)

Проекция обновляется асинхронно из доменных событий (или синхронно в той же транзакции для простоты 1-й очереди) и используется только для чтения/фильтрации:

| Поле | Тип | Смысл |
|---|---|---|
| application_id | uuid | PK |
| public_number | varchar(40) | Нормализованный номер |
| tenant_id / customer_org_id / customer_user_id | uuid | Область доступа |
| status | varchar(32) | |
| expertise_type_code / region_code | varchar(32) / varchar(8) | |
| executor_name / customer_name | text | Денормализованные имена участников |
| participant_user_ids | uuid[] | Все активные участники (для фильтра «участник») |
| participant_names | text | Конкатенация ФИО/наименований участников |
| doc_type_codes | text[] | Типы документов, присутствующих в заявке |
| has_documents | boolean | |
| submitted_at / closed_at / updated_at | timestamptz | Для фильтров по датам |
| search_tsv | tsvector | `public_number`, `title`, `object_name`, `object_address`, `customer_name`, `executor_name`, `participant_names` |

Индексы: GIN `search_tsv`, GIN `participant_user_ids`, GIN `doc_type_codes`, btree `(tenant_id, status, updated_at DESC)`, `(customer_org_id, status, updated_at DESC)`, `(submitted_at)`, `(closed_at)`, trgm `public_number`.

Быстрый поиск по номеру (`GET /search/quick?q=`) идёт:
1. точное совпадение `upper(public_number) = upper(:q)` — мгновенно по unique-индексу;
2. префикс/подстрока через trgm-индекс (лимит 20 результатов);
3. при необходимости — FTS по проекции. Результаты всегда пересекаются с областью доступа (RLS + явные предикаты).

## 8. Иммутабельность, RLS и целостность

### 8.1. Неизменяемые сущности

| Сущность | Правило | Реализация |
|---|---|---|
| `document_versions` | Нет UPDATE/DELETE; файл в S3 с Object Lock | Триггер + права БД; версия создаётся только после загрузки/генерации |
| `signatures`, `file_scans`, `signature_requests` (завершённые) | Завершённые записи не изменяются; отмена — новый статус до завершения, после — только новые запросы | Триггеры на ключевые поля + сервис |
| `application_status_history`, `remark_responses`, `ticket_events`, `audit_log` | Только INSERT/SELECT | Триггер + отдельные DB-роли |
| `audit_anchors` | Только INSERT | То же |
| Сообщения чата | Редактирование/удаление — мягкое, с сохранением оригинала и записью в аудит | `edited_at`, `deleted_at`; контент не перезаписывается физически |
| Документы и подписи, участвующие в закрытой сделке | WORM до истечения retention | S3 Object Lock + запрет удаления в приложении |

### 8.2. RLS (иллюстративно)

```sql
-- ncis_core.applications
ALTER TABLE applications ENABLE ROW LEVEL SECURITY;

CREATE POLICY tenant_isolation ON applications
  USING (
    tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid
    AND current_setting('app.realm', true) = 'executor'
  )
  WITH CHECK (
    tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid
  );

CREATE POLICY customer_own ON applications
  FOR SELECT
  USING (
    current_setting('app.realm', true) = 'customer'
    AND (
      customer_user_id = NULLIF(current_setting('app.user_id', true), '')::uuid
      OR customer_org_id = NULLIF(current_setting('app.customer_org_id', true), '')::uuid
    )
  );

CREATE POLICY operator_breakglass ON applications
  FOR SELECT
  USING (current_setting('app.breakglass', true) = 'on');
```

- Для операций записи заказчика добавляются отдельные policy `FOR UPDATE`/`FOR INSERT` с проверкой статуса (`DRAFT`, `COMPLETENESS_REWORK`) и владельца; смена статусов выполняется workflow-движком через служебную роль. Пример выше — иллюстративный.
- В каждом запросе транзакция начинается с `SET LOCAL app.realm`, `app.user_id`, `app.tenant_id`, `app.customer_org_id`; значения берутся из подписанной серверной сессии, **не** из заголовков клиента.
- Приложение работает ролью `ncis_app_<db>` без `SUPERUSER`/`BYPASSRLS` и не является владельцем таблиц; владелец — миграционная роль.
- Для документов и сообщений дополнительно проверяется членство/участие в заявке (через `application_participants` или `chat_members`), а для поддержки — активный `support_access_grants` с `valid_until > now()`.
- RLS дополняет, а не заменяет проверки сервиса: policy не сможет отличить все бизнес-условия (этап, полномочие подписанта), поэтому оба уровня обязательны.
- Аудит-таблица доступна приложению только на запись через отдельную роль коллектора (`ncis_audit_writer`); чтение — через сервис аудита.

### 8.3. Целостность между БД

- Ссылочные идентификаторы проверяются сервисом при создании (например, `tenant_id` существует и активен, `expert_id` принадлежит тенанту, `document_version_id` относится к заявке).
- Ночные сверки (reconciliation): осиротевшие `application_participants` после увольнения/смены команды, зависшие `pending`-запросы подписи, расхождения проекций истории сделок, `outbox` без обработки > 15 мин.
- Все изменения состава участников и грантов поддержки синхронизируются в `application_participants` идемпотентными обработчиками.

## 9. Классификация данных и хранение

| Категория | Примеры | Меры | Ориентировочный срок |
|---|---|---|---|
| Публичные | Названия тенантов в каталоге, справочники | — | Бессрочно до архивации |
| Внутренние | Метаданные заявок, статусы, шаблоны | Доступ по ролям, аудит | По номенклатуре дел |
| ПДн | ФИО, ИИН, телефон, e-mail, адрес | Шифрование, маскирование, согласие, доступ по необходимости | До отзыва согласия/по закону; далее обезличивание или удаление по регламенту |
| Конфиденциально/коммерческая тайна | Проектная документация, замечания, переписка, договоры | Изоляция, шифрование, антивирус, WORM для подписанных, аудит скачиваний | По номенклатуре дел и договору |
| Юридически значимые | Версии договоров/АВР/заключений, подписи, метки времени | WORM, хеш-цепочка, резервные копии, запрет удаления | Не менее срока исковой давности/номенклатуры; уточнить |
| Аудит и ИБ | `audit_log`, события безопасности, ошибки интеграции | Append-only, WORM/якоря, SIEM, ограниченный доступ | ≥ 5 лет (уточнить) |
| Секреты | Ключи, пароли, TOTP-секреты | KMS/Vault, шифрование, ротация; **никогда** в логах/аудите | По политике |

**Retention-регламент** оформляется до промышленной эксплуатации: сроки по типам документов (`document_types.retention_years`), правила удаления/обезличивания, Legal Hold для споров и проверок, порядок выгрузки в архив. Резервные копии шифруются и хранятся только в РК; удаление из бэкапов — по естественному циклу ротации.


