# Системный дизайн

**Язык:** [English](DESIGN.md) · Русский

> Доменная модель, ключевые инварианты, потоки данных и evolution roadmap для SportLegion — **эталонной архитектуры мультирегиональной multi-tenant SaaS-платформы**, работающей под тремя регуляторными режимами. Runtime-топология — в [ARCHITECTURE](ARCHITECTURE.ru.md). Отдельные дизайн-решения и их trade-off'ы — в [индексе ADR](adr/). Почему ограничения именно такие — в [README §Ограничения выбраны, а не унаследованы](../README.ru.md#ограничения-выбраны-а-не-унаследованы).

## Постановка задачи

SportLegion — это **multi-tenant SaaS-платформа для операторов сетей спортивных объектов**. Каждый клиент SaaS — называется **tenant** — это организация, управляющая одним или несколькими залами / спортивными объектами. Reference launch tenant управляет 15 залами в 5 городах 5 стран:

- **Париж, Франция** — 3 зала
- **Берлин, Германия** — 3 зала
- **Рим, Италия** — 3 зала
- **Лос-Анджелес, США** — 3 зала
- **Мумбаи, Индия** — 3 зала

Tenants изолированы друг от друга by design — оператор "Forma Network" никогда не видит данных оператора "Atlas Network", и на уровне приложения, и на уровне БД (через `tenant_id` колонки + Postgres Row-Level Security согласно [ADR-0073](adr/0073-multi-tenancy-organization.md), [ADR-0075](adr/0075-row-level-security.md)).

Клиенты каждого tenant'а бронируют сессии с конкретными тренерами, регистрируются на групповые занятия и резервируют self-led доступ к кортам, дорожкам, стойкам и залам. Система координирует availability, форматы сессий (1:1 / pair / mini-group / group / self-led), capacity, прайсинг, платежи (drop-in + месячные + годовые memberships), wearables-ингест, структурированное workout programming и customer communication через **три часовых пояса** (CET для Парижа/Берлина/Рима, PT для LA, IST для Мумбаи), **три валюты** (EUR, USD, INR), **девять Tier-1 локалей** (`en-US`, `en-GB`, `fr-FR`, `de-DE`, `it-IT`, `es-ES`, `hi-IN`, `en-IN`, `ru-RU` — полный набор и обоснование по каждой в [ADR-0116](adr/0116-i18n-architecture.md)), и **две различных платёжных экосистемы** (Stripe для EU+US, Razorpay+Cashfree для Индии с UPI AutoPay first-class).

Выбор география launch tenant'а намеренный. Каждая страна заставляет архитектуру обрабатывать реальный концерн, который single-country система могла бы пропустить:

- Несколько валют поднимают два независимых класса багов. **Float-деньги** — лечится bigint minor units везде ([ADR-0009](adr/0009-pricing-model.md)), потому что двоичная плавающая точка не представляет десятичную дробь точно, а ошибка накапливается по строкам разбивки цены. **Ручное форматирование** — лечится тем, что число вообще не форматируется вне `babel`, потому что группировка разрядов не универсальна: `₹1,49,900.00` в `en-IN` группируется по индийской системе лакхов (2-2-3 справа), против `$149,900.00` в `en-US` (3-3-3) и `1 500,00 €` во `fr-FR`, где отличается и разделитель разрядов, и десятичный знак. `f"{amount:,.2f}"` неверен хотя бы для одной из трёх валют, под какую бы его ни писали.
- Не-латинские алфавиты (Devanagari для хинди) стресс-тестят Unicode-обработку через БД, API, мессенджеры и LLM-промпты; Latin-1 supplements (немецкие умляуты, французские акценты, итальянские диакритики) гоняют locale-aware case-folding и per-locale ElasticSearch-аналайзеры ([ADR-0092](adr/0092-search-engine-elasticsearch-primary.md), [ADR-0116](adr/0116-i18n-architecture.md)).
- Разные платёжные экосистемы (Stripe для EU+US, Razorpay+Cashfree для Индии с UPI AutoPay first-class) форсят pluggable provider abstraction вместо хардкода ([ADR-0015](adr/0015-payment-provider-abstraction.md)); SEPA Direct Debit (mature по всем трём EU-странам с per-country cultural defaults — Lastschrift в DE, prélèvement automatique во FR, SDD/RID в IT) добавляет non-card rail поверх Stripe Subscriptions ([ADR-0068](adr/0068-subscription-billing.md)).
- Международные privacy-режимы — first-class architectural concerns: **GDPR** для Парижа/Берлина/Рима (один закон, три supervisory authorities — CNIL/BfDI/Garante Privacy), **CCPA/CPRA** для LA, **DPDP Act 2023** для Мумбаи. Три разных breach notification SLA (GDPR DPA 72ч, CISA CIRCIA 72ч, CERT-In 6ч), три набора data-subject-rights эндпоинтов, три regulatory enforcement culture ([ADR-0021](adr/0021-compliance-posture.md), [ADR-0098](adr/0098-dpdp-act-compliance-posture.md), [ADR-0099](adr/0099-multi-jurisdiction-breach-response.md)).
- Регионально-популярные виды спорта (**Петанк** во Франции, **Faustball** в Германии, **Bocce** в Италии, **Американский футбол** в США, **Кабадди** в Индии) форсят полноценно смоделированный sport-каталог вместо хардкод-списка ([ADR-0061](adr/0061-sport-catalog.md)).

Форма развёртывания выбрана по тому же принципу и является ограничением с наименьшей готовой поддержкой: **три континента, ровно по одной машине на континент** ([ADR-0086](adr/0086-capacity-planning-baseline.md), [ADR-0031](adr/0031-active-active-application-deployment.md)).

Трёхконтинентальная платформа со стойкой машин в каждом регионе — решённая задача: вся вендорская HA-документация написана именно под неё, и ответ там — внутрирегиональная избыточность плюс асинхронная репликация между регионами. Эта форма позволяет проектировщику пропустить вопрос, на который данное развёртывание обязано ответить, потому что **локального пира для failover просто нет**. Высокая доступность здесь либо берётся из кворума, растянутого по линкам 80-200 мс, либо её нет вообще — и этот единственный факт прорастает во все stateful-компоненты:

- **Пять кворумов делят один домен отказа и один набор линков** — Postgres под `synchronous_commit = on` с `ANY 2` ([ADR-0088](adr/0088-synchronous-replication-postgres.md)), etcd, Vault Raft, ElasticSearch и RabbitMQ ([ADR-0079](adr/0079-rabbitmq-topology.md)). Они обязаны одинаково понимать, что такое большинство, и одинаково себя вести, когда до него не дотянуться, — а не разъезжаться по дефолтам своих библиотек.
- **Политика при разрыве становится платформенным решением, а не пятью покомпонентными.** Правило одно и то же везде: сторона в меньшинстве останавливается, сторона с большинством продолжает. `ANY 2` у Postgres, `pause_minority` у RabbitMQ, Raft-большинство у остальных.
- **Латентность межконтинентального подтверждения приходится инженерно уводить с пути пользователя**, поскольку убрать её нельзя. Именно поэтому публикация событий идёт через transactional outbox с фоновым релеем, а не из обработчика запроса: ожидание кворумного ack поглощает релей, а не пользователь.
- **Расположение лидера перестаёт быть деталью реализации.** Лидер quorum-очереди или primary Postgres не на том континенте превращает регион-локальную операцию в два межконтинентальных round-trip'а, поэтому placement задаётся явно, а не оставляется на дефолты.

Топология фальсифицируема, и условие названо: если разрывы WAN станут рутиной, а не исключением, — предпосылка не выдержала. Ответ на это не в подкручивании порогов детекции, пока не замолчат алерты, а во второй машине на регион; с этого момента правильным дизайном становится обычная внутрирегиональная кластеризация с межрегиональной федерацией, и вендорская рекомендация, написанная под эту форму, начинает применяться.

## Декомпозиция сервисов

Домен покрывается **девятью кооперирующими сервисами** согласно [ADR-0071](adr/0071-service-decomposition-nine-services.md); девятый добавлен согласно [ADR-0107](adr/0107-marketing-service-bounded-context.md). Каждый владеет срезом модели и срезом БД (согласно [ADR-0072](adr/0072-database-per-service.md)). Декомпозиция не произвольная — каждый сервис представляет distinct bounded context с материально различными operational характеристиками:

| Сервис | Bounded context | Владеет |
|---|---|---|
| `sportlegion_booking` | Транзакционное ядро | Tenant, User, Location, Sport, Service, Trainer, Booking, ClassInstance, Resource, ResourceBooking, Membership (subscription), MembershipPlan, AuditLog, Exercise, ProgramTemplate, UserProgram, ScheduledSession, WearableAccount/Activity/Readiness |
| `sportlegion_bot` | Multi-messenger conversation | (без Postgres) — только Redis FSM |
| `sportlegion_ai` | RAG-ассистент | (без Postgres) — Qdrant + S3 |
| `sportlegion_payments` | Интеграция платёжных провайдеров | PaymentIntent, ProviderWebhook, Reconciliation |
| `sportlegion_notifications` | Fan-out delivery | Template, Delivery, Bounce, OptOut |
| `sportlegion_search` | Поиск по каталогу | SearchIndex (денормализованные projections), SearchLog, FacetCache |
| `sportlegion_warehouse` | Аналитическая платформа | (ClickHouse + warehouse_metadata_db для Airflow / dbt) |
| `sportlegion_realtime` | Live-обновления | (Redis pub/sub; опциональный connection registry) |
| `sportlegion_marketing` | Growth engineering | Campaign, Audience (определение + материализованная когорта), Experiment, VariantAssignment, AutomationRule, AttributionPath, MarketingTemplate |

Этот DESIGN-документ фокусируется на **booking-домене** как канонической source of truth для пользователей, каталога, сессий и lifecycle states. Другие сервисы потребляют этот домен через HTTP API и RabbitMQ-события; их внутренние модели документированы в их service-level доках.

## Доменная модель

Система структурирована в пять перекрывающихся subdomain'ов:

1. **Tenancy** — tenants и tenant-scoped ресурсы.
2. **Каталог и identity** — спорты, услуги, тренеры, локации, пользователи.
3. **Booking и capacity** — сессии, class instances, waitlists, ресурсы.
4. **Pricing и memberships** — drop-in платежи, recurring subscriptions.
5. **Workout и wearables** — программы, упражнения, sets, biometric data ингест.

### Tenancy

```mermaid
erDiagram
    Tenant ||--o{ TenantDomain : "owns"
    Tenant ||--o{ Location : "operates"
    Tenant ||--o{ User : "registers"
    Tenant ||--o{ Service : "configures"
    Tenant ||--o{ Trainer : "employs"
    Tenant ||--o{ Booking : "scopes"
    Tenant ||--o{ MembershipPlan : "offers"
    Tenant ||--o{ AuditLog : "scopes"
```

Tenant — top-level isolation boundary. Каждая бизнес-сущность в booking-домене несёт `tenant_id`. Cross-tenant запросы запрещены by default — RLS enforcer'ит это даже если application-код забыл фильтр (согласно [ADR-0075](adr/0075-row-level-security.md)).

### Каталог и identity

```mermaid
erDiagram
    Tenant ||--o{ User : "registers"
    Tenant ||--o{ Location : "operates"
    User ||--o{ RoleMembership : "has roles"
    User ||--o{ ExternalIdentity : "links via OAuth/messenger"
    User ||--o{ UserSportSkill : "declares skill levels"
    User ||--o{ Booking : "books"
    User ||--o{ ResourceBooking : "reserves"
    Location ||--o{ Trainer : "employs"
    Location ||--o{ FacilitySessionPrice : "prices"
    Location ||--o{ RoleMembership : "scopes"
    Location ||--o{ Resource : "houses"
    Sport ||--o{ Service : "categorises"
    Sport ||--o{ Exercise : "categorises"
    Sport ||--o{ Resource : "compatible with"
    Service ||--o{ FacilitySessionPrice : "priced at"
    Service ||--o{ TrainerService : "performed as"
    Trainer ||--o{ TrainerService : "performs"
    Trainer ||--o{ TimeOff : "is off during"
```

`Sport` **не tenant-scoped** — это глобальный controlled vocabulary, общий для всех tenants согласно [ADR-0061](adr/0061-sport-catalog.md). Все остальные сущности этого subdomain'а — tenant-scoped.

### Booking и capacity

```mermaid
erDiagram
    Tenant ||--o{ Booking : "scopes"
    Tenant ||--o{ ClassInstance : "scopes"
    User ||--o{ Booking : "books"
    User ||--o{ WaitlistEntry : "queues for"
    User ||--o{ ResourceBooking : "reserves"
    Service ||--o{ ClassInstance : "scheduled as"
    Trainer ||--o{ ClassInstance : "leads"
    Location ||--o{ ClassInstance : "hosts"
    Trainer ||--o{ Booking : "fulfills"
    ClassInstance ||--o{ Booking : "confirms"
    ClassInstance ||--o{ WaitlistEntry : "queues"
    Booking ||--o{ Payment : "paid by"
    Resource ||--o{ ResourceBooking : "reserved as"
    Resource ||--o{ ResourceSlot : "shared via"
    ResourceSlot ||--o{ ResourceBooking : "fills"
```

`Payment` — граница между booking и `sportlegion_payments` — payment-запись в booking-БД это *референс* (`payment_intent_id`, `provider`, `state`, `amount`, `currency`, копия статуса), а каноническое lifecycle-состояние принадлежит `sportlegion_payments` и синхронизируется через события.

### Pricing и memberships

```mermaid
erDiagram
    Tenant ||--o{ MembershipPlan : "offers"
    Tenant ||--o{ Membership : "scopes"
    User ||--o{ Membership : "subscribes to"
    Membership }o--|| MembershipPlan : "follows"
    Location ||--o{ MembershipPlan : "scoped to"
    MembershipPlan ||--o{ Membership : "instantiated by"
    Booking }o--o| Membership : "covered by"
    Booking }o--o| Payment : "paid drop-in"
    ResourceBooking }o--o| Membership : "covered by"
    ResourceBooking }o--o| Payment : "paid drop-in"
```

`MembershipPlan.location_scope` различает single-location и network-wide планы. Network-wide план ограничен **сетью одного tenant'а** — никаких cross-tenant планов by design.

### Workout programming и wearables

```mermaid
erDiagram
    Tenant ||--o{ UserProgram : "scopes"
    Tenant ||--o{ ProgramTemplate : "owns"
    User ||--o{ UserProgram : "follows"
    UserProgram }o--|| ProgramTemplate : "instantiates"
    ProgramTemplate ||--o{ ProgramTemplateBlock : "scheduled as"
    ProgramTemplateBlock ||--o{ ProgramTemplateExercise : "prescribes"
    UserProgram ||--o{ ScheduledSession : "produces"
    ScheduledSession }o--o| Booking : "fulfilled by"
    ScheduledSession ||--o{ SessionExercise : "logs"
    SessionExercise ||--o{ SessionSet : "tracks"
    SessionExercise }o--|| Exercise : "instance of"
    User ||--o{ WearableAccount : "links"
    WearableAccount ||--o{ WearableActivity : "imports"
    WearableAccount ||--o{ WearableReadiness : "imports"
    WearableActivity }o--o| ScheduledSession : "matched to"
```

`Exercise` **не tenant-scoped** — как и `Sport`, это глобальная библиотека согласно [ADR-0065](adr/0065-workout-programming-model.md). `ProgramTemplate` — tenant-scoped (операторы владеют своими программами), но `Exercise` building blocks — общие.

### Ключевые сущности

**Tenant** — SaaS-customer организация. `tenant(id, name, slug, status, billing_email, plan_code, created_at, suspended_at, deleted_at)`. `status ∈ {active, trial, suspended, cancelled}` контролирует platform-level доступ; suspended tenants пользователей не пускают. Owned by `sportlegion_booking` как source of truth; tenant-lifecycle-события идут через `tenant.events` всем сервисам согласно [ADR-0073](adr/0073-multi-tenancy-organization.md).

**TenantDomain** — `tenant_domain(tenant_id, hostname, verified_at, deleted_at)` для tenants, желающих свой кастомный домен (`booking.dynamoclub.ru` → tenant `dynamo`). Hostname-верификация через DNS TXT-запись.

**User** — единая identity внутри tenant'а через все каналы (Telegram, веб, native messenger-адаптеры). Несёт `tenant_id` (FK на tenant), поддерживает Telegram-логин (`telegram_user_id`), email/password (`email` + `password_hash` через argon2id), OAuth-провайдеров (Google, Apple, Yandex, Telegram Login согласно [ADR-0058](adr/0058-oauth-identity-providers.md)) плюс phone-OTP (по [ADR-0095](adr/0095-trai-dlt-sms-msg91.md), отдельный от OAuth flow). Уникальность: `UNIQUE (tenant_id, lower(email)) WHERE deleted_at IS NULL` — один email допустим в разных tenants и после soft-delete. Несёт `preferred_locale`, `preferred_currency`, `country_code`, `home_region` (`eu` | `us` | `ap`), `consent_flags`, soft-delete колонки.

**ExternalIdentity** — `(user_id, provider_kind ∈ {oauth, messenger}, provider, external_user_id)` с provider-specific токенами (зашифрованы at rest через Vault Transit согласно [ADR-0077](adr/0077-secrets-management-vault.md)). Co-locate'ит OAuth-identity-линки и messenger-platform-юзер-линки под одной схемой ([ADR-0058](adr/0058-oauth-identity-providers.md), [ADR-0057](adr/0057-multi-messenger-ingress.md)). Soft-deletable.

**Location** — зал, принадлежащий tenant'у. Несёт `tenant_id`, `country_code` (ISO 3166), `default_locale` (BCP 47), `currency` (ISO 4217), `timezone`, `payment_provider` (enum над MOCK, STRIPE, RAZORPAY, CASHFREE), еженедельные `working_hours` как JSONB. Soft-deletable.

**Sport** — controlled vocabulary из **120 засеянных дисциплин**, покрывающий объединение летних олимпийских программ Paris 2024 и LA28 (55 дисциплин — именно объединение, потому что залу, где играют в крикет, всё равно, на каких Играх он был), все зимние олимпийские (Milano Cortina 2026, 16 sports), регионально-популярные неолимпийские (Петанк, Faustball, Bocce, Американский футбол, Кабадди, Pickleball и т.д.) и cross-cutting fitness modalities (CrossFit, HIIT, варианты йоги, Пилатес, спиннинг и т.д.). **Не tenant-scoped** — глобальный vocabulary. Несёт `family` (closed enum), `physical_intensity` (1-5), `medical_attention_tier` (1-3) — последний driver'ит роутинг Safety Reviewer для AI-ассистента ([ADR-0061](adr/0061-sport-catalog.md)).

**Service** — каталожная запись, scoped to tenant. Ссылается на `sport_id` (глобальный) и `format_code` (closed enum: `group` / `mini_group` / `personal` / `pair` / `self_led` согласно [ADR-0062](adr/0062-session-formats.md)). Несёт `tenant_id`, `duration_minutes` (default 60), `capacity_min/default/max`, `skill_level`, internationalised `title_i18n` / `description_i18n` / `recovery_notes_i18n`. **Не несёт цену** — pricing per-location. Soft-deletable.

**FacilitySessionPrice** — junction между Location и Service, держит `base_price` в валюте локации. Несёт `tenant_id` для RLS scope. *Отсутствие* строки означает, что услуга не предлагается в этой локации.

**Trainer** — практик в tenant'овой Location. Несёт `tenant_id`, свой `working_hours` JSONB, заявленные sport-специализации. Soft-deletable.

**TrainerService** — junction между Trainer и Service с опциональными `price_override` и `duration_override`. Tenant-scoped через parent FKs.

**Booking** — запись на class- или 1:1-format сессии. Tracks `tenant_id`, `user_id`, `trainer_id`, `service_id`, `location_id`, `class_instance_id` (NULL для 1:1, обязателен для group/mini-group), `start_at` и `end_at` как `timestamptz`, `status` (DRAFT → HOLD → CONFIRMED → CANCELLED | EXPIRED | COMPLETED | NO_SHOW), `visit_mode` (`drop_in` | `membership_month` | `membership_year`), `membership_id` или `payment_intent_ref` (mutually exclusive — один funds бронь), `price_total`, `currency`, `expires_at` для 15-минутного HOLD-countdown'а. Booking **не soft-deletable** — status state machine это source of truth.

**ClassInstance** — scheduled run group/mini-group `Service` ([ADR-0066](adr/0066-class-capacity-waitlist-skill-levels.md)). Несёт `tenant_id`, одна строка на (trainer, start_at). `capacity_max`, `confirmed_count` (атомарный счётчик), `waitlist_count`, `skill_level`, `cancel_threshold_min_attendees`.

**WaitlistEntry** — `(class_instance_id, user_id, position, status, promotion_offered_at, promotion_expires_at)`. 30-минутный TTL на promotion'ы ([ADR-0066](adr/0066-class-capacity-waitlist-skill-levels.md)). Tenant-scoped.

**UserSportSkill** — `(user_id, sport_id, skill_level, self_reported, verified_by_trainer_user_id)`. Tier-3 спорты требуют trainer-верификации для `advanced` / `elite`. Tenant-scoped через `user_id`.

**Resource** — физический актив, бронируемый независимо от тренеров (корт, дорожка, стойка, машина, комната, поле, ринг, мат-зона, клетка, симулятор). Несёт `tenant_id`, `resource_kind`, `sport_id` и `sport_compatibility[]`, `capacity_max`, `quantity`, `setup_minutes` и `teardown_minutes` буфера ([ADR-0067](adr/0067-equipment-and-resource-booking.md)). Soft-deletable.

**ResourceBooking** — отдельно от `Booking`. Те же lifecycle states, enforced через EXCLUDE constraint с buffered range. Shared-capacity ресурсы используют `ResourceSlot` с атомарным счётчиком. Tenant-scoped. Не soft-deletable.

**Payment (reference)** — в booking-БД это *референс*-строка, указывающая на канонический `PaymentIntent` в `sportlegion_payments_db`. Несёт `tenant_id`, `payment_intent_id`, `provider`, `status_local` (синхронизируется через `payment.events`), `amount_minor`, `currency`, `created_at`. Единственная source of truth для реального состояния транзакции живёт в `sportlegion_payments` согласно [ADR-0071](adr/0071-service-decomposition-nine-services.md).

**MembershipPlan** — каталогизированный recurring продукт. Tenant-scoped. Несёт `tenant_id`, `code`, `visit_mode` (`membership_month` | `membership_year`), `location_scope` (`single_location` | `all_locations` — внутри tenant'а), `price` и `currency`, `billing_period`, `included_session_formats[]`, `included_sport_families[]`, `excluded_service_codes[]`, `visit_allowance` (`unlimited` | `capped` с `visits_per_period`), `minimum_term_months`, `cancellation_notice_days`, `subscription_provider_ref` ([ADR-0063](adr/0063-visit-and-membership-pricing.md), [ADR-0068](adr/0068-subscription-billing.md)). Soft-deletable.

**Membership** — пользовательский subscription instance. Tracks `tenant_id`, `status` (active / cancelled / past_due / paused / expired), `current_period_start/end`, `cancel_requested_at` и `cancel_effective_at`, `paused_at` и `paused_until`, `visits_used_this_period`, `subscription_id_external`. Реальный subscription-провайдер lifecycle живёт в `sportlegion_payments`.

**RoleMembership** — `(user_id, location_id, role)` triple, дающий роль (`CLIENT`, `TRAINER`, `ADMIN`, `SUPER_ADMIN`, `TENANT_ADMIN`) в локации, или глобально внутри tenant'а когда `location_id` is null. Несёт `tenant_id`. **Отличается от `Membership`** (subscription).

Новая роль `PLATFORM_ADMIN` существует *только* на стороне платформы (SportLegion staff) и не представлена в `RoleMembership` — живёт в отдельной `platform_admin` таблице вне tenant scope, поскольку пересекает tenants.

**TimeOff** — `(trainer_id, start_at, end_at)` убирает availability тренера. Tenant-scoped через parent. Soft-deletable.

**Exercise** — controlled vocabulary библиотека training movements. **Не tenant-scoped** — глобальная библиотека согласно [ADR-0065](adr/0065-workout-programming-model.md). Несёт `family`, `metric_kind`, `primary_muscle`, `secondary_muscles[]`, `equipment_required[]`, `medical_attention_tier`.

**ProgramTemplate** — coach-curated reusable план ("12-Week Beginner Powerlifting"). Tenant-scoped — операторы владеют своими программами. `duration_weeks`, `sessions_per_week`, `skill_level`, `goal`, `visibility` (`private` | `location` | `tenant_network`). Соstоит из `ProgramTemplateBlock` и `ProgramTemplateExercise`. Soft-deletable.

**UserProgram** — пользовательский running instance `ProgramTemplate`. Tenant-scoped. Несёт даты, status, pause count.

**ScheduledSession** — конкретная planned session внутри `UserProgram`. Опционально линкуется к `Booking`. Tracks `completed_at`, `perceived_effort`, `perceived_quality`, `skipped_reason`. Tenant-scoped.

**SessionExercise** + **SessionSet** — actual execution log. `SessionSet` несёт reps, weight_kg, duration_seconds, distance_metres, RPE, RIR, tempo_actual, rest_seconds, bar_speed_mps. Tenant-scoped через parent.

**WearableAccount** — `(user_id, provider, external_user_id, scopes_granted[], encrypted tokens, consent_version)`. Токены column-зашифрованы через Vault Transit согласно [ADR-0077](adr/0077-secrets-management-vault.md). Tenant-scoped через `user_id`.

**WearableActivity** + **WearableReadiness** — нормализованные time-series, импортированные с wearables. Tenant-scoped через `user_id`.

**AuditLog** — одна строка на administrative-action. Tenant-scoped. Append-only — никогда не удаляется (retention управляется archival policy). Парный с отдельным **Interaction log**, владеемым ботом. См. [ADR-0011](adr/0011-interaction-log-vs-audit-log.md).

### External identifiers и catalog imports

Каждая каталожная сущность (`Location`, `Service`, `Trainer`, `Sport`, `Exercise`, `FacilitySessionPrice`, `TrainerService`) несёт опциональные `external_source` и `external_id` колонки с уникальностью на `(tenant_id, external_source, external_id)`. Они позволяют import-pipeline согласовать каталог tenant'а с системой, с которой новый оператор мигрирует — Mindbody, ClubReady, Glofox, legacy-CSV. Сущности, созданные внутри SportLegion, оставляют обе колонки null. См. [ADR-0010](adr/0010-external-id-catalog-import.md).

### Soft-delete pattern

Soft-delete-eligible сущности (User, Service, Trainer, Location, ExternalIdentity, MembershipPlan, ProgramTemplate, Resource, TimeOff и т.д. согласно [ADR-0074](adr/0074-soft-delete-pattern.md)) несут:

- `deleted_at TIMESTAMPTZ NULL` — null когда alive
- `deleted_reason TEXT NULL` — короткий код (`'user_initiated'`, `'admin_action'`, `'merge_duplicate'`)
- `deleted_by UUID NULL` — actor выполнивший soft-delete

ORM-модели объявляют base query class, включающий `WHERE deleted_at IS NULL` по умолчанию. Unique-constraints используют partial-индексы: `UNIQUE (tenant_id, lower(email)) WHERE deleted_at IS NULL`.

Soft-delete отличается от GDPR-erasure. GDPR-erasure запускается на 30 дней после soft-delete и заменяет PII-колонки на анонимизированные placeholder'ы, сохраняя referential integrity, но устраняя personal data. См. [ADR-0074](adr/0074-soft-delete-pattern.md).

Booking, ResourceBooking, AuditLog, Payment(ref) и append-only логи **не** soft-deletable — их lifecycle state machine обрабатывает эквивалентную семантику.

### Стратегия primary keys

Entity-таблицы используют **UUID v7** primary keys: time-sortable, B-tree-friendly, externally indistinguishable от UUID v4. Junction-таблицы (`TrainerService`, `RoleMembership`, `FacilitySessionPrice`, `UserSportSkill`) используют **composite primary keys** над их natural foreign-key combinations включая `tenant_id`. См. [ADR-0020](adr/0020-uuid-v7-primary-keys.md).

## Критические инварианты

Эти инварианты enforced на уровне БД, чтобы application-баги не могли их нарушить.

### Tenant isolation (RLS)

Каждая бизнес-таблица имеет включённую Row-Level Security с policy `tenant_id = current_setting('app.current_tenant')::uuid`. Приложение делает `SET LOCAL app.current_tenant = '<uuid>'` в начале каждой транзакции, source — аутентифицированный tenant запроса. Cross-tenant data exposure технически невозможна для application-юзеров (`*_app`) — даже raw SQL queries без фильтра молча отфильтровываются Postgres'ом. См. [ADR-0075](adr/0075-row-level-security.md).

`SET LOCAL` дисциплина критична: в PgBouncer transaction-pooling режиме (согласно [ADR-0072](adr/0072-database-per-service.md)), забыть `LOCAL` означает leak'нуть переменную через tenant boundaries на pooled connection — критическая cross-tenant data-leak уязвимость. Enforced через lint rule, integration test и code review.

### Non-overlapping confirmed bookings (1:1)

PostgreSQL `EXCLUDE` constraint с GiST-индексом на `(tenant_id, trainer_id, tstzrange(start_at, end_at, '[)'))` гарантирует, что два confirmed 1:1-бронирования одного тренера не могут пересекаться. `tenant_id` — часть constraint только как redundant safety — RLS уже изолирует tenants. Holds участвуют в constraint только пока не expired. Application-код наблюдает `IntegrityError` на конфликт и возвращает `409 Conflict` с RFC 7807 problem-документом. См. [ADR-0004](adr/0004-booking-conflict-detection.md).

### Атомарный class capacity (group / mini-group)

Group-бронирования не могут использовать EXCLUDE constraint. Capacity enforcement использует атомарный счётчик через WHERE-clause UPDATE на `class_instance.confirmed_count`:

```sql
UPDATE class_instance
SET confirmed_count = confirmed_count + 1
WHERE id = $1 AND confirmed_count < capacity_max AND status = 'scheduled'
RETURNING id;
```

Zero rows ⇒ class full ⇒ application предлагает waitlist. One row ⇒ race-safe, продолжаем с booking insert в той же транзакции. RLS автоматически scope'ит UPDATE на текущий tenant. См. [ADR-0066](adr/0066-class-capacity-waitlist-skill-levels.md).

### Атомарное resource booking с setup/teardown буфером

Resource bookings non-overlapping per `(tenant_id, resource_id, resource_instance_idx)`, range буферизован `setup_minutes` и `teardown_minutes`. Та же EXCLUDE-constraint дисциплина что и для 1:1, применённая к generated `buffered_range` колонке. См. [ADR-0067](adr/0067-equipment-and-resource-booking.md).

### Атомарный membership visit counter

Бронирования, оплаченные через membership, требуют тот же race-safe паттерн: `UPDATE membership SET visits_used_this_period = visits_used_this_period + 1 WHERE id = $1 AND visits_used_this_period < visits_per_period RETURNING *`. Zero rows ⇒ visit allowance исчерпан, fall through на drop-in. RLS scope'ит на текущий tenant. См. [ADR-0063](adr/0063-visit-and-membership-pricing.md).

### Идемпотентные платежи

Все endpoint'ы с payment-side-effects принимают `Idempotency-Key` header. Сервер хеширует SHA-256 и upsert'ит в unique-колонку на `Payment` (booking-side ref) и `PaymentIntent` (payments-side каноника). Retry с тем же ключом наблюдает оригинальный outcome вместо создания дубликата charge. См. [ADR-0005](adr/0005-idempotency-via-sha256-keys.md).

### Currency consistency

Booking'овая `currency` всегда равна `location.currency`. `FacilitySessionPrice.currency` равна `location.currency`. `MembershipPlan.currency` равна `location.currency` (или валюте любой из его локаций для `all_locations` планов, но никогда не пересекает tenants). Эти инварианты check-constrained на уровне БД. Система никогда не делает FX-конвертацию внутри транзакционных путей; конвертация — reporting concern, изолирована в warehouse.

### Skill-level gating для Tier-3 sports

`UserSportSkill` для Tier-3 sport (combat, олимпийская тяжёлая атлетика, конный спорт, plyometrics-heavy programs согласно [ADR-0061](adr/0061-sport-catalog.md)) требует `verified_by_trainer_user_id` для `advanced` / `elite` уровней. Self-reported `advanced` для этих видов спорта downgrade'ится в `intermediate` до trainer-верификации. Бронирования в такие классы блокируются на момент бронирования с `requires_trainer_verification` outcome.

### `home_region` как deployment-инвариант

`User.home_region` — enum `eu` | `us` | `ap`, ставится при регистрации по `country_code`. В MVP не используется для роутинга — вся система на одном Postgres-кластере — но станет ключом, который API-gateway будет читать из JWT для роутинга в region-local инстанс в Phase B (см. *Эволюция* ниже). Удержание инварианта в MVP делает будущую миграцию middleware-изменением, а не schema-миграцией.

## Поток данных: бронирование 1:1 personal training session (multi-service)

Полный flow теперь spans booking, payments, notifications и (асинхронно) warehouse. Customer-видимый синхронный путь сохранён; side-effects фанаутятся через RabbitMQ-события.

```mermaid
sequenceDiagram
    actor Client
    participant Bot as sportlegion_bot
    participant API as sportlegion_booking
    participant Pay as sportlegion_payments
    participant Provider as Stripe/Razorpay/Cashfree
    participant MQ as RabbitMQ
    participant Not as sportlegion_notifications
    participant WH as sportlegion_warehouse
    participant DB as PostgreSQL

    Client->>Bot: "Запиши на Mitte, personal training, 18:00 завтра"
    Bot->>API: POST /v1/bookings/draft (user JWT)
    API->>DB: INSERT Booking (tenant_id, status=DRAFT)
    API-->>Bot: 201, booking_id

    Bot->>API: POST /v1/bookings/{id}/hold<br/>Idempotency-Key: <uuid>
    API->>DB: UPDATE status=HOLD, expires_at=now()+15m
    API->>Pay: POST /v1/payment-intents (service JWT, scope=booking:payments:write)
    Pay->>DB: INSERT PaymentIntent (tenant_id, status=PENDING)
    Pay->>Provider: create payment intent
    Provider-->>Pay: client_secret
    Pay-->>API: payment_intent_id, client_secret
    API-->>Bot: 200, payment_intent_id, deposit_amount, client_secret

    Bot->>Provider: redirect user to checkout
    Provider-->>Pay: webhook: payment succeeded
    Pay->>DB: UPDATE PaymentIntent status=SUCCEEDED
    Pay->>MQ: publish payment.received

    MQ-->>API: payment.received
    API->>DB: UPDATE Booking status=CONFIRMED
    API->>MQ: publish booking.confirmed

    MQ-->>Not: booking.confirmed
    Not->>Bot: HTTP push of notification preferences
    Not-->>Client: notification (Telegram-сообщение через бота)

    MQ-->>WH: booking.confirmed (CDC + event)
    WH->>WH: append fact_booking_lifecycle
```

## Поток данных: регистрация на групповое занятие с capacity

```mermaid
sequenceDiagram
    actor Client
    participant Bot as sportlegion_bot
    participant API as sportlegion_booking
    participant DB as PostgreSQL
    participant MQ as RabbitMQ
    participant RT as sportlegion_realtime

    Client->>Bot: "Запиши меня на завтра 19:00 йога на Mitte"
    Bot->>API: POST /v1/class-instances/{id}/register

    Note over API,DB: Атомарный capacity claim (RLS-scoped)
    API->>DB: UPDATE class_instance SET confirmed_count = confirmed_count + 1<br/>WHERE id=? AND confirmed_count < capacity_max RETURNING id

    alt class full
        DB-->>API: 0 rows
        API-->>Bot: 409 + "join_waitlist?" suggestion
        Bot-->>Client: "Класс полный. Записать в waitlist?"
        Client->>Bot: да
        Bot->>API: POST /v1/class-instances/{id}/waitlist
        API->>DB: INSERT waitlist_entry (position = MAX(position)+1)
        API-->>Bot: 200, position=3
    else capacity ok
        DB-->>API: 1 row
        Note over API,DB: Membership coverage check
        API->>DB: UPDATE membership SET visits_used_this_period += 1<br/>WHERE id=? AND visits_used_this_period < visits_per_period RETURNING *
        alt membership covers
            API->>DB: INSERT Booking (visit_mode=membership_month, membership_id)
            API-->>Bot: 200, "Подтверждено через membership"
        else no membership / visits exhausted
            API-->>Bot: 200, "Drop-in платёж нужен"
            Note over Bot,API: Falls through на payment flow выше
        end
    end

    API->>MQ: publish class.registered
    MQ-->>RT: class.registered
    RT-->>Bot: WebSocket push: live class roster обновлён
```

## Scaling и resilience

### Availability query

Lookup свободных слотов для тренера или класса — самый горячий read-путь. Стратегия:

1. Кешировать slot-расчёты per `(tenant_id, trainer_id, YYYY-MM-DD)` в Redis с 60-секундным TTL.
2. На каждом booking state transition инвалидировать ровно затронутые cache keys — не весь availability space.
3. Расчёт runs over `working_hours` тренера, его активные `TimeOff`, существующие `Booking`, `ClassInstance` пересекающие день — всё RLS-scoped на текущий tenant.

Resource availability считается аналогично per `(tenant_id, resource_id, YYYY-MM-DD)`.

p99 target для `/v1/availability/slots` — под 200 ms на 100 RPS. Ни одного baseline не измерено — измерять нечего, runtime-кода нет, — так что это цель, в которую должна попасть первая фаза реализации, а не число, которое что-то выдало.

### Per-service connection pool isolation

С database-per-service согласно [ADR-0072](adr/0072-database-per-service.md), у каждого сервиса свой PgBouncer pool, sized под его workload. Spike трафика payment-webhooks не может starve booking pool — они подключаются к разным базам через разные пулы. Noisy-neighbour проблемы на cluster level устранены.

### Timing constants

Несколько user-видимых поведений governed таймингом и TTL-константами, которые должны быть консистентны между собой. Каноническая таблица — в [ADR-0008](adr/0008-timing-and-ttl-constants.md).

Кратко: HOLD expires 15 мин; expire-holds Celery-job sweep каждые 60 сек; availability cache TTL 60 сек; JWT access tokens 15 мин; service-identity JWT 15 мин; refresh tokens 30 дней; waitlist promotion TTL 30 мин.

### Fail-open policy для auxiliary systems

External dependencies классифицируются как **primary** (Postgres writes, JWT signing, payment / subscription provider — fail closed) или **auxiliary** (Redis cache, rate-limit counters, interaction-log writes, OpenAI / Qdrant calls, wearables APIs, search-index updates, notification delivery — fail open с explicit degraded fallback). Auxiliary outage никогда не становится primary outage. Каждый fallback-путь эмитит structured log event и Prometheus counter — degradation observable. См. [ADR-0006](adr/0006-fail-open-for-auxiliary-systems.md).

### Connection pooling

SQLAlchemy сконфигурирован с явными `pool_size`, `max_overflow`, `pool_pre_ping=True`. Redis использует `redis.ConnectionPool`. RabbitMQ-соединения persistent per service с multiplexed channels. Database-utilisation удерживается ниже 80% pool под нагрузкой; алерты срабатывают раньше.

### External service failure modes

Каждый вызов OpenAI, Qdrant, payment-провайдеров, wearables API или notification SDKs идёт под circuit breaker (`pybreaker`) с явным таймаутом (`httpx` timeout-параметры, не глобальные defaults). Circuit открывается после consecutive-фейлов и fallback'ится на canned response или queue retry, а не блокирует caller threads.

## Интернационализация

Девять Tier-1 локалей, заданных в [ADR-0116](adr/0116-i18n-architecture.md) — он же источник истины по набору и по доказательной базе каждой позиции:

- `en-US` — English, США (инженерный дефолт; продуктовый fallback на любой пробел)
- `en-GB` — English, Великобритания (EU operator-tenants предпочитают британское написание)
- `fr-FR` — French (Париж)
- `de-DE` — German (Берлин)
- `it-IT` — Italian (Рим)
- `es-ES` — Spanish (расширение Мадрид / Барселона)
- `hi-IN` — Hindi (Мумбаи)
- `en-IN` — English, Индия (деловой дефолт городской Индии)
- `ru-RU` — Russian (диаспора — ~2.5 млн говорящих по-русски дома в Германии (Destatis Mikrozensus 2023), берлинская община оценивается в 150-250 тыс., плюс Париж, Рим и Лос-Анджелес)

Каталожные сущности (`Service`, `Sport`, `Exercise`, `MembershipPlan`) хранят i18n-текст в JSONB с locale-ключами. Fallback-цепочка резолвится в `en-US` при отсутствии ключа. Веб-фронтенд, Telegram-бот и notifications-сервис форматируют даты, время и валюты через `babel` с `preferred_locale` пользователя. См. [ADR-0013](adr/0013-i18n-via-jsonb.md).

Tenant-specific локали: будущие tenants могут добавлять или убирать локали — схема не предполагает фиксированный набор. Tenant config несёт `enabled_locales[]`.

## Privacy by design

SportLegion трактует шесть universal принципов PII-protection — общий знаменатель GDPR, CCPA, DPDP — как baseline engineering practice независимо от конкретной юрисдикции.

1. **Consent** — explicit, не implied. Account creation требует distinct checkbox для terms и privacy policy; отдельный checkbox captures marketing-consent; чувствительные категории (wearables data ингест, biometric image analysis) требуют своего opt-in с одноразовым disclosure. Consent timestamp и version записываются per category на `User.consent_flags`.

2. **Purpose limitation** — собирать только то, что concrete product flow требует. Schema не содержит catch-all JSON blob для PII, никаких "just in case" колонок. Каждое persisted-поле имеет documented purpose.

3. **Data subject rights** — backend exposes полный набор self-service endpoint'ов: `GET /v1/me` (access), `PATCH /v1/me` (rectification), `DELETE /v1/me` (erasure: soft-delete затем 30-дневная GDPR-анонимизация согласно [ADR-0074](adr/0074-soft-delete-pattern.md)), `GET /v1/me/export` (portability), `GET /v1/me/wearables` и `DELETE /v1/me/wearables/{provider}` (wearable connection management с provider-side revocation согласно [ADR-0064](adr/0064-wearables-integration.md)).

4. **Data minimisation и retention** — у бронирований и audit logs bounded retention windows. Wearable activity rows retained 24 месяца; raw `provider_data` JSONB pruned at 12 месяцев. Soft-deleted users hard-anonymised Airflow DAG'ом на 30 дней post-soft-delete.

5. **Security** — пароли argon2id; TLS обязательный end-to-end (Cloudflare → nginx-sidecar → Uvicorn); object storage uses server-side encryption; structured logging фильтрует `password`, `email`, `phone`, token, wearable-token и provider-customer-id поля согласно [ADR-0012](adr/0012-log-payload-sanitisation.md). Sensitive колонки (wearable tokens, refresh tokens) зашифрованы через Vault Transit согласно [ADR-0077](adr/0077-secrets-management-vault.md). Inter-service mTLS согласно [ADR-0080](adr/0080-service-to-service-auth.md).

6. **Accountability** — каждое administrative-action лежит в `AuditLog`. Новые фичи, трогающие PII или biometric data, сопровождаются lightweight DPIA в ADR.

Это *privacy-by-design scaffolding*, не certified compliance programme. Commitment в том, что surfaces в месте — commercial deployment включил бы их без architectural rewrite. См. [ADR-0021](adr/0021-compliance-posture.md).

## Continuous AI ingestion

AI-сервис отвечает на вопросы из корпуса sport-документации. Корпус не frozen на момент деплоя — администраторы загружают новые документы без redeploy.

### Pipeline

```text
Admin              POST /v1/admin/ai/documents (user JWT, scope=ai:corpus:write)
   │               multipart: файл + metadata
   ▼
sportlegion_booking
   │  стримит файл в MinIO (S3-compatible, per-tenant prefix)
   │  inserts `ai_documents` row (tenant_id, status=PENDING, version=N)
   │  publishes `corpus.document.uploaded` в RabbitMQ
   ▼
RabbitMQ (corpus.events → q.ai_ingestion)
   ▼
sportlegion_ai worker
   1. скачивает файл из MinIO
   2. парсит по detected MIME (PDF, DOCX, Markdown, HTML)
   3. чанкит через LangChain recursive splitter с semantic boundaries
   4. enrich'ит каждый chunk metadata'ой (tenant_id, doc_id, version, sport_id, locale, location_id)
   5. embed'ит через OpenAI text-embedding-3-large (MRL-truncatable согласно ADR-0051)
   6. upsert'ит в Qdrant tenant-scoped collection (per-tenant collection name) с multi-vector
   7. на version > 1 атомарно удаляет старые chunks предыдущей version
   8. update'ит row (status=INDEXED, chunk_count, indexed_at)
   9. publishes `corpus.document.indexed`
   ▼
Admin polling или subscribe через realtime SSE для live status updates.
```

### Versioning и idempotency

Каждая загрузка логического документа (matched по `(tenant_id, slug)`) создаёт новую version. Предыдущий файл остаётся в MinIO как archived. Vector chunks удаляются атомарно. Каждое событие несёт UUID `event_id` согласно [ADR-0078](adr/0078-inter-service-event-taxonomy.md); consumer держит `processed_events` table и skip'ает duplicates.

### Security posture

- Parser выбирается по detected MIME, не по расширению.
- Каждый chunk проходит OpenAI Moderation перед embedding'ом; flagged документы отвергаются.
- Retrieval фильтрует по `(tenant_id, is_published)` — новая version invisible до admin-publish'а, и queries возвращают только chunks внутри tenant'а пользователя.
- Uploads аутентифицированы; events несут identity администратора, filename, checksum.

## AI safety и security

RAG-сервис — самая externally exposed surface с adversarial standpoint. В sport-домене AI-ошибки переводятся в real-world consequences — неверный ответ о contraindications может привести к real injury — поэтому security трактуется как first-class design concern. Tier-3 спорты согласно [ADR-0061](adr/0061-sport-catalog.md) несут highest care; их contraindication queries route'ятся через Safety Reviewer ([ADR-0028](adr/0028-multi-agent-role-decomposition.md)), Debate Graph ([ADR-0054](adr/0054-multi-agent-debate.md)) и HITL interrupt ([ADR-0069](adr/0069-human-in-the-loop-interrupt-pattern.md)) by default.

Threat model следует **OWASP LLM Top 10**, консолидированному в [ADR-0029](adr/0029-ai-security-posture.md). Highlights:

- **Prompt injection** — `ChatPromptTemplate` со structured-параметрами, никогда string concatenation. `intent_router` классифицирует inputs; off-topic и abuse short-circuit на canned responses. RAG-документы из закрытого per-tenant корпуса.
- **Insecure output handling** — Structured output через Pydantic-схемы. Outputs escape'ятся через `html.escape` и санитайзятся через `bleach`.
- **Denial of service / wallet** — Per-user rate limits через `slowapi`; input tokens capped через `tiktoken`; output tokens capped; Redis response cache; `pybreaker` circuit; daily budget alarms в Prometheus.
- **Sensitive information disclosure** — `safety_filter` node добавляет mandatory disclaimers для `contraindications` / `session_prep` категорий. Per-query context isolation; per-tenant Qdrant collection isolation. OpenAI Moderation на inputs и outputs.
- **Excessive agency** — Tool scope whitelisted и read-only ([ADR-0026](adr/0026-tool-calling-scope-and-injection-defense.md)); записи идут через `ai_drafts` review queue согласно [ADR-0053](adr/0053-ai-integration-patterns.md), никогда напрямую.
- **Overreliance** — Каждый ответ несёт source attribution. Grounding-check node fall back'ится при низкой retrieval confidence.

Каждый AI-запрос логируется с intent category, moderation result, retrieval document count, confidence score, token counts и cost. Langfuse capturing per-generation traces correlated с Jaeger через shared `trace_id`. Anomalies surface как алерты.

## Эволюция

Deployment-топология запланирована в три фазы; MVP реализует Phase A.

**Phase A — MVP active-active.** Three-host setup в трёх разных странах, со всеми девятью сервисами на каждом хосте согласно [ADR-0031](adr/0031-active-active-application-deployment.md). Patroni-managed Postgres HA с database-per-service внутри shared cluster (согласно [ADR-0072](adr/0072-database-per-service.md)). Один RabbitMQ-кластер с нодой на каждом хосте (quorum queues, federation нет). Vault three-node Raft cluster. Cloudflare LB делает geo-steering. `User.home_region` записывается, но пока не аффектит application routing.

**Phase B — Региональный shard split.** Когда sustained-трафик в non-EU регионе это оправдывает (US-resident users на Host B, India-resident users на Host C), regional secondary становится true production write-instance, держащий только данные резидентов своего региона. API-gateway routes по `region` claim в JWT (`User.home_region ∈ {eu, us, ap}`). Пер-сервисный transactional outbox плюс Debezium реплицируют catalog data из EU primary в regional secondaries через шину RabbitMQ с eventual consistency ([ADR-0087](adr/0087-multi-region-data-residency.md), [ADR-0079](adr/0079-rabbitmq-topology.md)). Outbox — таблица в Postgres, пишущаяся в той же транзакции, что и доменное изменение; Redis здесь вспомогательный и fail-open, а это неверный класс долговечности для репликации.

**Phase C — Полный geo-split.** Когда коммерческое расширение оправдывает дальнейшее regional separation (например, dedicated APAC region поверх Индии, или Latin America), добавляются дополнительные регионы. Каждый регион hosts свои writes; catalog replication via outbox bus.

**Beyond:** multi-tenant SaaS-модель открывает дальнейшие evolution paths — например, dedicated infrastructure per enterprise-tier tenant (silo deployment как опция согласно [ADR-0073](adr/0073-multi-tenancy-organization.md)), tenant-specific custom domains с per-tenant origin certificates, tenant-scoped observability dashboards. Эти отложены до commercial demand'а.

Engineering-стоимость этих эволюций намеренно front-loaded: положить `tenant_id` и `home_region` на каждую сущность в MVP-схеме заменяет несколько future 15-часовых миграций.

## Дополнительно

- [ARCHITECTURE](ARCHITECTURE.ru.md) — runtime-компоненты и как они общаются.
- [ADR index](adr/README.ru.md) — решения, сформировавшие систему.
- [ROADMAP](ROADMAP.ru.md) — план по фазам.
- [Quality targets](quality-targets.ru.md) — каталог SLO / SLI / SLA.
