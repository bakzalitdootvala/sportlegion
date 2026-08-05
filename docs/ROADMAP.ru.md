# Roadmap

> Forward-looking план развития SportLegion. Каждая фаза самодостаточна: система функционально согласована к концу каждой из них, а следующая фаза — это слой возможностей сверху. Дат сознательно нет — это эталонная архитектура, ритм задаётся сессиями работы, а не релизами.

Живое состояние каждой фазы трекается в GitHub Issues (с метками по фазам). Этот документ — нарратив.

## Текущее состояние

Архитектурный проход завершён: 118 ADR, полные DESIGN.md и ARCHITECTURE.md, AGENTS.md для AI-кодинг-агентов, скаффолд для версионирования промптов, диаграммы Mermaid. Структура репозитория с девятью Python-сервис-модулями, `pyproject.toml` с девятью группами зависимостей, тулинг для линта/типизации/тестов, билингвальная документация. Runtime-кода ещё нет — это естественный конец architecture-first фазы.

## Phase 0 — Платформенный фундамент

Цель: substrate платформы — three-host hardware bootstrap, encrypted mesh, управление секретами, internal PKI, observability-скелет — работает локально и в CI **до того**, как любой application-сервис их потребит.

- **Три peer-class хоста** провижененные согласно [ADR-0086](adr/0086-capacity-planning-baseline.md) (8 vCPU / 32 GB RAM / 400 GB NVMe / 32 TB bandwidth каждый) в EU / Americas / APAC регионах; **EU — primary** согласно [ADR-0087](adr/0087-multi-region-data-residency.md). Hardware tier-jump path задокументирован.
- **mdadm software RAID 1** на каждом хосте на двух NVMe-дисках согласно [ADR-0091](adr/0091-disk-reliability-raid1.md); алерт на `node_md_state` через Prometheus node_exporter.
- **WireGuard mesh** на `10.0.0.0/24` между тремя хостами согласно [ADR-0089](adr/0089-wireguard-mesh-network.md); per-peer keys, PSKs для defence-in-depth, метрики через `wireguard_exporter`; public-WAN порты для infrastructure-протоколов (Postgres, etcd, Vault, RabbitMQ) закрыты firewall'ом.
- **HashiCorp Vault three-node Raft cluster** согласно [ADR-0077](adr/0077-secrets-management-vault.md), auto-unseal через Transit seal против отдельного seal-Vault инстанса (сам распечатывается вручную Shamir-шарами), на WireGuard internal-адресах.
- Vault secret engines: KV v2, Database (dynamic Postgres credentials), PKI (`pki/internal/sportlegion-internal` для inter-host mTLS), Transit (column encryption).
- AppRole auth backend с per-service полисами; Vault Agent sidecar template обрабатывает auth, token renewal, secret templating.
- **etcd 3-node cluster** на WireGuard mesh, тюнингованные heartbeat (500ms) + election timeout (5s) под cross-continent latency согласно [ADR-0019](adr/0019-postgres-ha-patroni-etcd.md).
- **Patroni 4.1.2** установлен на каждом хосте; etcd watch API проверен — leader-discovery propagation < 100ms.
- **HAProxy + keepalived/VIP** на каждом хосте согласно [ADR-0090](adr/0090-edge-load-balancing-nginx-haproxy.md): два HAProxy-инстанса per host с floating VIP; конфигурация валидирована chaos-killing'ом primary HAProxy и проверкой VIP failover.
- Cloudflare Tunnel daemon конфигурация для скрытых сервисов (Vault UI и т.д.).
- OpenTelemetry Collector задеплоен как host-level sidecar согласно [ADR-0018](adr/0018-opentelemetry-collector.md).
- Loki + Prometheus + Jaeger + Grafana стек, провижененный через `ops/grafana/`.
- `docker-compose.dev.yaml` поднимает platform substrate локально для разработки; production-parity тестирование WireGuard mesh + HAProxy через lightweight VMs.

Exit criterion: три peer-class хоста на RAID 1-дисках, соединённые WireGuard mesh, с Vault Raft + etcd + Patroni + HAProxy/keepalived all operational; chaos-test "kill primary HAProxy on Host A" проходит с VIP failover < 5s; разработчик может записать секрет в Vault с любого хоста и прочитать с любого другого.

## Phase 1 — Фундамент booking-сервиса с multi-tenancy

Цель: booking-сервис стартует, отдаёт `/health` и чисто прогоняет миграции против testcontainer Postgres. Схема всей baseline-доменной модели, **multi-tenant с первого дня**.

- Конфигурация через `pydantic-settings` с env-префиксом `SPORTLEGION_BOOKING_*`; секреты читаются через Vault Agent-templated файлы.
- Async SQLAlchemy engine с явными параметрами пула; PgBouncer-сайдкар pool согласно [ADR-0072](adr/0072-database-per-service.md).
- Alembic baseline-миграции, покрывающие полную booking-side доменную модель из [DESIGN](DESIGN.ru.md), все с `tenant_id` колонками: `tenant`, `tenant_domain`, `users`, `external_identities`, `role_membership`, `refresh_tokens`, `locations`, `sport`, `service`, `facility_session_price`, `trainer`, `trainer_service`, `time_off`, `bookings`, `payments` (reference rows), `audit_logs`, плюс расширение `btree_gist` и exclusion constraints. Миграция идемпотентна согласно [ADR-0007](adr/0007-migration-safety-policy.md).
- **Row-Level Security полисы** согласно [ADR-0075](adr/0075-row-level-security.md) на каждой бизнес-таблице, enforced tenant isolation на уровне БД. Migration helper macro для uniform policy application.
- **Soft-delete колонки** (`deleted_at`, `deleted_reason`, `deleted_by`) на eligible сущностях согласно [ADR-0074](adr/0074-soft-delete-pattern.md), с partial-index uniqueness (`UNIQUE (tenant_id, lower(email)) WHERE deleted_at IS NULL`).
- Seed-миграция каталога видов спорта согласно [ADR-0061](adr/0061-sport-catalog.md), с заполненным `name_i18n` для `en-US`, `fr-FR`, `de-DE`, `it-IT`, `hi-IN` (+ `ru-RU` для диаспоры). Sport — **не tenant-scoped**.
- Default-tenant fixture seed — `tenant 'default'` с детерминированным UUID для разработки и интеграционных тестов.
- Эндпоинты `/health/live` и `/health/ready` с разной семантикой.
- Первые интеграционные тесты против testcontainer Postgres: миграция отрабатывает, RLS полисы применяются, пустой запрос к каждой таблице выполняется, exclusion constraint отклоняет пересекающееся бронирование, seed видов спорта загружается, **cross-tenant запрос возвращает zero rows даже с raw SQL**.
- `structlog` сконфигурирован с payload-санитайзером из [ADR-0012](adr/0012-log-payload-sanitisation.md) и инъекцией `trace_id` + `tenant_id`.
- Nginx-сайдкар конфиг для booking согласно [ADR-0076](adr/0076-edge-architecture-nginx-sidecar.md): TLS-терминация, Cloudflare-IP allowlist, real-IP forwarding, upstream Uvicorn workers, mTLS к другим сайдкарам.
- Makefile с целями `up`, `test`, `lint`, `fmt`, `migrate svc=booking`.

Exit criterion: `make up` запускает platform substrate + booking; `make test` прогоняет unit- и integration-тесты зелёно включая tenant-isolation тесты; ревьюер может склонировать и запустить локально менее чем за 10 минут.

## Phase 2 — Доменный слой и availability

Цель: жизненный цикл бронирования реализуется end-to-end против БД, ещё без HTTP.

- SQLAlchemy-модели для каждой таблицы Phase 1, с tenant-aware base query class.
- Booking-enum со всеми семью статусами (`DRAFT`, `HOLD`, `CONFIRMED`, `CANCELLED`, `EXPIRED`, `COMPLETED`, `NO_SHOW`).
- `BookingService`, реализующий state machine. Переходы покрыты unit-тестами в изоляции и integration-тестами против exclusion constraint согласно [ADR-0004](adr/0004-booking-conflict-detection.md).
- `AvailabilityService`, вычисляющий свободные слоты как `(working_hours − time_off − existing_bookings)`. Кеширование через Redis с TTL из [ADR-0008](adr/0008-timing-and-ttl-constants.md), keyed by `(tenant_id, trainer_id, date)`. Fail-open при недоступности Redis согласно [ADR-0006](adr/0006-fail-open-for-auxiliary-systems.md).
- `PriceCalculator` как Protocol с реализацией `SimplePriceCalculator` согласно [ADR-0009](adr/0009-pricing-model.md).
- Celery Beat-задача `expire_holds`, выполняющаяся каждые 60 секунд.
- Слоистый DTO согласно [ADR-0046](adr/0046-dto-layering-and-mapping.md): RequestDTO / DomainModel / ResponseDTO с написанными вручную мапперами.
- Property-based тесты на Hypothesis для расчёта availability-слотов, timezone-границ и tenant isolation.

Exit criterion: тест создаёт tenant, ставит RLS-контекст, создаёт пользователя, создаёт draft-бронирование (формат 1:1 personal), переводит в hold, переводит в confirmed, и availability-сервис на каждом шаге корректно отражает новое состояние.

## Phase 3 — Аутентификация, публичный API каталога, service-identity issuance

Цель: API, против которого мог бы интегрироваться будущий веб-фронтенд. Auth, публичные read-эндпоинты, self-service пользователя. **Service-identity JWT issuance** через Vault для inter-service вызовов.

- JWT access- и refresh-токен flow согласно [ADR-0014](adr/0014-auth-jwt-rotation.md), включая reuse detection и хеширование паролей через `argon2id`. JWT несёт `tnt` claim согласно [ADR-0073](adr/0073-multi-tenancy-organization.md).
- Auth-эндпоинты: `/v1/auth/register`, `/v1/auth/login`, `/v1/auth/refresh`, `/v1/auth/logout`, `/v1/auth/telegram`.
- **Tenant resolution** из request hostname для unauthenticated роутов (`dynamo.sportlegion.com` → tenant `dynamo`); кешируется в Redis.
- Self-service эндпоинты: `/v1/me`, `/v1/me/bookings`, `/v1/me/export`, `DELETE /v1/me` с soft-delete + GDPR-erasure scheduling согласно [ADR-0074](adr/0074-soft-delete-pattern.md).
- Публичный каталог: `/v1/sports`, `/v1/locations`, `/v1/services`, `/v1/trainers`, `/v1/availability/slots`.
- **Service-identity JWT issuer** в booking через Vault JWT secret engine согласно [ADR-0080](adr/0080-service-to-service-auth.md). Booking auth middleware принимает и user, и service токены uniformly.
- Middleware: CORS, RateLimit (slowapi + Redis), RequestID, structured logging, payload-санитайзер, security headers согласно [ADR-0039](adr/0039-web-security-posture.md).
- Глобальный error handler, отдающий RFC 7807 Problem Details.
- Версионирование API согласно [ADR-0036](adr/0036-api-versioning-and-deprecation.md): все эндпоинты под `/v1/`, deprecation headers подключены.
- Schemathesis contract-тесты против OpenAPI-спеки в CI.

Exit criterion: ревьюер может пройти `curl`-сценарий регистрации, аутентификации, просмотра каталога и полного 1:1 booking-flow против локального стека внутри одного tenant'а, с rejected попытками cross-tenant.

## Phase 4 — Админский слой и audit

Цель: административный тулинг для tenant-операторов. (Payment-provider stubs выносятся в Phase 5 — см. ниже.)

- Admin-эндпоинты под `/v1/admin/*`: locations, services, sports, trainers, bookings, time-off, **tenant-administration** (suspend/reactivate/delete tenant, manage tenant_domain). Role check через `RoleMembership` (`TENANT_ADMIN`, `SUPER_ADMIN`) и `platform_admin` для cross-tenant операций.
- SQLAdmin Phase A согласно [ADR-0044](adr/0044-admin-panel-sqladmin-mvp.md) — сгенерированный CRUD по сущностям каталога, tenant-scoped views, аудит-хук.
- Audit-log middleware, пишущий строку на каждую admin-мутацию согласно [ADR-0011](adr/0011-interaction-log-vs-audit-log.md), с `tenant_id` scoping.
- Идемпотентность на каждом payment-смежном POST согласно [ADR-0005](adr/0005-idempotency-via-sha256-keys.md).

Exit criterion: tenant admin может залогиниться, создать локацию, добавить services и trainers внутри своего tenant'а, увидеть аудит-лог; cross-tenant запросы блокируются.

## Phase 5 — Payments-сервис

Цель: `sportlegion_payments` выделен как отдельный сервис согласно [ADR-0071](adr/0071-service-decomposition-nine-services.md). Интеграция платёжных провайдеров с PCI-isolated compliance scope.

- Новый модуль `sportlegion_payments/` с FastAPI app, config, Alembic для `sportlegion_payments_db` согласно [ADR-0072](adr/0072-database-per-service.md).
- Schema: `payment_intents` (append-only state log), `webhook_events` (idempotency), `subscriptions` (placeholder для Phase 11).
- `PaymentProvider` Protocol и полный stub-скелет для Stripe, Razorpay, Cashfree согласно [ADR-0015](adr/0015-payment-provider-abstraction.md). Реализован только `MockPaymentProvider`.
- HTTP API `POST /v1/payment-intents` потребляется booking через service-identity JWT (scope `booking:payments:write`).
- Webhook-эндпоинты `/v1/hooks/{provider}` со скаффолдом верификации подписи на каждого провайдера.
- Publishing payment-событий в RabbitMQ (`payment.received`, `payment.failed`, `payment.refunded`) согласно [ADR-0078](adr/0078-inter-service-event-taxonomy.md).
- Booking подписывается на `payment.events` и обновляет `Booking.status` на confirmation.
- Vault Transit-шифрование для любых sensitive payment-метаданных.
- Nginx-сайдкар конфиг для payments.

Exit criterion: 1:1 бронирование может дойти до `CONFIRMED` через payments-сервис с mock-провайдером; webhook-идемпотентность верифицирована; payment-события идут в booking через RabbitMQ.

## Phase 6 — Notifications-сервис

Цель: `sportlegion_notifications` как отдельный fan-out delivery сервис согласно [ADR-0071](adr/0071-service-decomposition-nine-services.md).

- Новый модуль `sportlegion_notifications/` с FastAPI app, config, Alembic для `sportlegion_notifications_db`.
- Schema: `templates` (Jinja-templated, versioned, soft-deletable), `deliveries` (append-only delivery log), `bounces`, `opt_outs`.
- RabbitMQ-консьюмер, подписывающийся на `booking.events`, `payment.events`, `subscription.events`, `wearable.events`, `human.handoff.requested` согласно [ADR-0078](adr/0078-inter-service-event-taxonomy.md).
- Channel-адаптеры: stub `MockEmail`, stub `MockSMS`, stub `MockPush` для MVP. Реальные интеграции (FCM, APNs, SendGrid, Twilio, WhatsApp Business) отложены до конкретных фаз, где они нужны.
- Per-platform messaging-window enforcement согласно [ADR-0057](adr/0057-multi-messenger-ingress.md) (placeholder для адаптеров Phase 13: WhatsApp Business via BSP).
- Идемпотентность на каждом consumer'е через `processed_events` table.
- Notifications-event publication (`notification.scheduled`, `notification.sent`, `notification.bounced`) для последующего warehouse-потребления.
- HTTP admin API для tenant admins для управления своими шаблонами.
- Nginx-сайдкар конфиг.

Exit criterion: событие `booking.confirmed` в RabbitMQ фанаутится в notification-доставку (mock-канал), записанную в `deliveries`; bounce / opt-out flow работают; `notification.events` идут downstream.

## Phase 7 — Multi-messenger ingress (Telegram first)

Цель: бронирование через диалог в Telegram с готовой абстракцией для добавления новых мессенджеров.

- Скелет aiogram 3 с Telegram webhook flow согласно [ADR-0047](adr/0047-telegram-webhook-ingress.md).
- `MessengerAdapter` Protocol согласно [ADR-0057](adr/0057-multi-messenger-ingress.md), Telegram-адаптер как первая реализация.
- Idempotency-кеш в Redis — у сервиса бота нет реляционного стора согласно [ADR-0072](adr/0072-database-per-service.md).
- FSM-стейт в shared Redis с TTL 24 часа, fallback на `MemoryStorage` при недоступности Redis согласно [ADR-0006](adr/0006-fail-open-for-auxiliary-systems.md).
- API-клиент (`httpx.AsyncClient`) с автоматическим JWT-refresh и кешированием токенов в Redis по ключу `(provider, external_user_id)`.
- Бот достаёт свой service-identity JWT из Vault (когда действует от имени unauthenticated webhook validation).
- Полный booking-flow: location → sport → service → trainer → date → slot → confirm.
- Бот подписывается на user-targeted уведомления через HTTP от `sportlegion_notifications`.
- Interaction log middleware, пишущий в Redis-стрим `interactions` (booking pull'ит в свою `interactions` Postgres-таблицу по расписанию согласно [ADR-0011](adr/0011-interaction-log-vs-audit-log.md), с fail-open семантикой).
- Per-platform rate limiter, оборачивающий исходящие API-вызовы.

Exit criterion: Telegram-аккаунт общается со staging-ботом и завершает 1:1 бронирование end-to-end; пользователь получает уведомление; interaction-лог отражает каждый шаг.

## Phase 8 — AI-ассистент (RAG baseline)

Цель: grounded RAG-сервис, отвечающий на вопросы по корпусу видов спорта. Tenant-isolated через Qdrant collection.

- Pipeline LangChain + LangGraph согласно [ADR-0016](adr/0016-rag-as-langgraph-stategraph.md), [ADR-0022](adr/0022-langchain-langgraph-role-split.md).
- Multi-agent декомпозиция (Retrieval / Synthesis / Safety) согласно [ADR-0028](adr/0028-multi-agent-role-decomposition.md).
- **Per-tenant Qdrant collections** с multi-vector + filterable HNSW согласно [ADR-0051](adr/0051-qdrant-usage-patterns.md). Embeddings OpenAI `text-embedding-3-large` с MRL-truncation.
- Версионирование промптов через файловую систему с frontmatter согласно [ADR-0048](adr/0048-prompt-versioning-and-lifecycle.md).
- Multi-provider model router согласно [ADR-0024](adr/0024-multi-provider-chat-model-router.md) с pinned snapshots согласно [ADR-0049](adr/0049-ai-model-version-pinning.md).
- Structured output по умолчанию согласно [ADR-0025](adr/0025-structured-output-default.md).
- Few-shot примеры в PostgreSQL, читаются на каждый LLM-вызов и засеваются идемпотентной data-миграцией Alembic согласно [ADR-0027](adr/0027-few-shot-examples-as-versioned-files.md).
- Read-only инструменты согласно [ADR-0026](adr/0026-tool-calling-scope-and-injection-defense.md): `lookup_service`, `availability_check`, `lookup_trainer`, `location_details` — вызываются через service-identity JWT (scope `catalog:read`).
- Ingestion-pipeline через RabbitMQ согласно [ADR-0017](adr/0017-rabbitmq-event-bus.md) и `corpus.events` согласно [ADR-0078](adr/0078-inter-service-event-taxonomy.md).
- Cohere reranker как primary + BGE как fallback согласно [ADR-0043](adr/0043-reranker-cohere-with-bge-fallback.md).
- Self-RAG critic loop (за фича-флагом, off первые 30 дней) согласно [ADR-0050](adr/0050-self-rag-critic-loop.md).
- Circuit breakers на OpenAI и Qdrant; Moderation API на pre- и post-проверках.
- Langfuse callback handler для per-generation observability.
- Seed-корпус для default-tenant'а на английском (плюс основные launch-локали fr-FR / de-DE / it-IT / hi-IN, и русский для диаспоры).

Exit criterion: пользователь бота может задать вопрос на любой из локалей, получить grounded ответ с source attribution и (для safety-tier категорий) дисклеймером; полная генерация появляется в Langfuse; cross-tenant retrieval невозможен.

## Phase 9 — Capacity групповых классов, waitlist, skill levels

Цель: группа и mini-group форматы становятся first-class — capacity-enforced, waitlist-managed, skill-gated.

- Таблица `class_instance` с атомарным `confirmed_count` согласно [ADR-0066](adr/0066-class-capacity-waitlist-skill-levels.md).
- Поддержка форматов group / mini-group / pair / self-led через `Service.format_code` согласно [ADR-0062](adr/0062-session-formats.md).
- Таблица `waitlist_entry` с promotion flow + TTL 30 минут. Celery Beat-задача для sweeping просроченных promotion'ов.
- Таблица `user_sport_skill` с self-report + trainer-verification path. Skill-проверка на момент бронирования.
- Tier-3 skill-верификация обязательна для combat sports / olympic weightlifting / equestrian согласно [ADR-0061](adr/0061-sport-catalog.md).
- Политики отмены per service.
- Расширение AI Skills: `find_class_with_capacity`, `verify_skill_level_match` согласно [ADR-0052](adr/0052-ai-skills-above-tools.md).

Exit criterion: популярный yoga-класс заполняется; waitlist promotion работает; Tier-3 skill-gating блокирует unverified бронирования.

## Phase 10 — Бронирование ресурсов (корты, дорожки, стойки, машины, залы)

Цель: self-led доступ к физическим активам — бронируются независимо от тренеров.

- Таблица `resource` с закрытым enum `resource_kind` + `sport_compatibility[]` согласно [ADR-0067](adr/0067-equipment-and-resource-booking.md).
- Таблица `resource_booking` с EXCLUDE-constraint на buffered range.
- Shared-capacity ресурсы через `resource_slot` с атомарным счётчиком.
- Flow бронирования fungible-ресурса.
- Cross-coupling: `Service.default_resource_id` для class instances, использующих один и тот же физический актив.
- AI Skills: `book_resource_self_led`, `find_court_for_partner_match`.

Exit criterion: резерв теннисного корта работает с буфером; self-led Studio-резерв блокирует параллельные scheduled-class бронирования.

## Phase 11 — Memberships и регулярный биллинг

Цель: drop-in плюс месячные и годовые подписочные продукты. Subscription handling живёт в `sportlegion_payments`.

- Таблицы `membership_plan` и `membership` в booking_db согласно [ADR-0063](adr/0063-visit-and-membership-pricing.md). Существовавшая таблица `membership` (роль) переименована в `role_membership` через expand-contract миграцию.
- Атомарный инкремент visit-счётчика для capped-планов.
- Flow паузы membership с лимитом `max_pause_days_per_year`.
- `SubscriptionProvider` Protocol реализован в `sportlegion_payments` согласно [ADR-0068](adr/0068-subscription-billing.md). Stripe Subscriptions реализация (cards + SEPA Direct Debit по 3 EU-локациям); Razorpay и Cashfree stub-реализации.
- Subscription-webhook-обработчики в payments для Stripe lifecycle-событий; идемпотентные.
- Поток `subscription.events` из payments в booking + warehouse + notifications.
- Интеграция Stripe Customer Portal.
- Кастомный UI (в админке) для pause / cancel / plan-change с enforcement политик.
- Daily reconciliation-задача в payments, сверяющая состояние провайдера с `Membership.status`.
- AI Skills: "сколько у меня осталось visits в этом месяце?".

Exit criterion: subscription lifecycle работает end-to-end (signup → covered booking → pause → resume → cancel-with-notice).

## Phase 12 — OAuth identity-провайдеры

Цель: международные пользователи логинятся через тех провайдеров, которыми реально пользуются.

- OAuth-провайдеры согласно [ADR-0058](adr/0058-oauth-identity-providers.md): Google, Apple, Yandex, Telegram Login, WhatsApp Business.
- Таблица `external_identities` расширяется дискриминатором `provider_kind ∈ {oauth, messenger}`.
- Identity-linking flow: одинаковый email у разных провайдеров требует активной сессии оригинала.
- Step-up auth для чувствительных операций.
- Per-provider конфиг в `ops/config/oauth_providers.yaml`.
- Новые OAuth-flow уважают `tnt` claim — регистрация через OAuth на `dynamo.sportlegion.com` приземляет пользователя под tenant `dynamo`.

Exit criterion: французский / индийский / российский / Apple пользователи могут залогиниться через своих провайдеров, все под правильным tenant'ом.

## Phase 13 — Расширение multi-messenger

Цель: native-адаптеры за пределами Telegram под географии присутствия.

- Адаптер WhatsApp Business Channel (Мумбаи) согласно [ADR-0057](adr/0057-multi-messenger-ingress.md).
- Адаптер Telegram Bot API.
- Адаптер Facebook Messenger.
- Адаптер iMessage Business Chat.
- Notifications-сервис обзаводится реальными channel-адаптерами (WhatsApp Business через BSP, MSG91 SMS, Exotel voice), заменяя Phase 6 stubs.
- Per-platform enforcement messaging-window.
- Twilio Conversations gateway как escape hatch согласно [ADR-0059](adr/0059-omnichannel-messenger-gateway.md).

Exit criterion: WhatsApp Business / iMessage пользователи завершают бронирования end-to-end с native-уведомлениями.

## Phase 14 — Интеграция wearables

Цель: Strava / Garmin / WHOOP / Polar данные кормят AI-персонализацию и тренерские дашборды.

- `WearableAdapter` Protocol согласно [ADR-0064](adr/0064-wearables-integration.md). Адаптеры Strava + Garmin + WHOOP + Polar в минимальном scope.
- Таблицы `wearable_account` / `wearable_activity` / `wearable_readiness` с tenant-scoping. Токены зашифрованы через Vault Transit согласно [ADR-0077](adr/0077-secrets-management-vault.md).
- One-time disclosure consent UI перед первым подключением.
- Pull через webhook + scheduled-poll backstop каждые 6 часов.
- AI-инструменты: `get_user_recent_activities`, `get_user_readiness_today`, `get_user_sleep_last_night`, `get_user_training_load_7d`.
- AI Skill: `recommend_class_by_recovery`.
- Notifications: подписка на `wearable.events` для low-readiness рекомендаций.
- Тренерская briefing-карточка.
- `DELETE /v1/me/wearables/{provider}` с provider-side revocation в SLA 60 секунд.

Exit criterion: пользователь подключает Garmin; activities втягиваются; AI референсит readiness в рекомендациях; отключение → токены отозваны на стороне Garmin.

## Phase 15 — Workout programming

Цель: тренеры ведут структурированные программы с логированием sets / reps / RPE / tempo.

- Three-layer схема согласно [ADR-0065](adr/0065-workout-programming-model.md): глобальная библиотека `exercise` + tenant-scoped `program_template` + `user_program` → `scheduled_session` → `session_exercise` → `session_set`.
- Дискриминатор `metric_kind` с per-kind CHECK-constraints.
- Seed библиотеки упражнений (~200 движений).
- UI-конструктор program-template (custom web-admin Phase B согласно [ADR-0044](adr/0044-admin-panel-sqladmin-mvp.md)).
- Coach-side быстрый logging UI.
- Wearables-coupling задача.
- Materialised метрики: оценочный 1RM, training load, volume per muscle group per week.
- AI-инструменты: `get_user_active_program`, `get_user_recent_sessions`, `get_user_pr`, `get_user_training_load`, `get_program_template`.
- AI Skills: `analyse_training_load`, `suggest_program`, `summarise_progress`. Write-back только через `ai_drafts`.

Exit criterion: полный coach-workflow работает end-to-end через tenants; AI-summarisation accurate.

## Phase 16 — Multimodal AI

Цель: транскрипция голосовых сообщений и поддержка image-input согласно [ADR-0060](adr/0060-multimodal-ai-capabilities.md).

- Voice-транскрипция через OpenAI **GPT-Transcribe** ($0.0045/мин) с fallback на `gpt-4o-mini-transcribe` ($0.003/мин) — не на `whisper-1`, который и дороже, и точностью хуже той модели, которую подстраховывал бы, согласно [ADR-0060](adr/0060-multimodal-ai-capabilities.md).
- Vision-input через multi-provider routing для form-check на тяжёлых движениях, идентификации упражнений, парсинга whiteboard-программ.
- Privacy / biometric safeguards: никакого face-recognition, one-time disclosure consent.
- Image moderation pre-pass; fail-closed.
- Image-генерация сознательно отложена согласно [ADR-0060](adr/0060-multimodal-ai-capabilities.md).

Exit criterion: voice → booking flow; squat-photo form-feedback flow; safety-reviewer disclaimers attached.

## Phase 17 — Search-сервис с ElasticSearch как primary backend

Цель: `sportlegion_search` как отдельный сервис согласно [ADR-0071](adr/0071-service-decomposition-nine-services.md). Sub-100ms каталог и admin-search на ElasticSearch согласно [ADR-0092](adr/0092-search-engine-elasticsearch-primary.md) (который supersedes [ADR-0056](adr/0056-search-infrastructure-admin-catalogue.md)).

- Новый модуль `sportlegion_search/` с FastAPI app, config, Alembic для `sportlegion_search_db` согласно [ADR-0072](adr/0072-database-per-service.md). Postgres-БД держит operational-метаданные search-сервиса (search-аналитика, query-log, состояние reindex-задач); сами поисковые индексы живут в ElasticSearch.
- ElasticSearch 3-node кластер на трёх peer-class хостах согласно [ADR-0086](adr/0086-capacity-planning-baseline.md) и [ADR-0089](adr/0089-wireguard-mesh-network.md). Discovery через WireGuard mesh internal-адреса. Кластер membership установлен до деплоя сервиса.
- Per-tenant индексная стратегия согласно [ADR-0092](adr/0092-search-engine-elasticsearch-primary.md): один ES-индекс на (entity, tenant) пару (например, `sportlegion-services-{tenant_id}`, `sportlegion-trainers-{tenant_id}`).
- Per-locale analyzer-конфигурация: `standard` для en-US, `french` (Snowball) для fr-FR, `german` (Snowball) для de-DE, `italian` (Snowball) для it-IT, Hindi Devanagari-анализатор для hi-IN, `russian` (Snowball) для ru-RU (диаспора).
- Index templates и ILM (Index Lifecycle Management) полисы для shard / replica / retention defaults.
- Indexing pipeline: search consumes `service.events`, `trainer.events`, `booking.events` из RabbitMQ; bulk-indexes в соответствующие per-tenant ES-индексы.
- Tenant-lifecycle integration: на `tenant.created` событии search-сервис создаёт entity-индексы для tenant'а; на `tenant.cancelled` (после grace period) удаляет.
- Bulk reindex задача per tenant через REST API (admin endpoint) — тянет из `sportlegion_booking` и реиндексирует весь каталог tenant'а.
- Periodic reconciliation, оркеструемый Airflow (Phase 24): сравнивает ES document counts с Postgres source-of-truth; alerts на drift > 0.1%.
- Search API: `/v1/admin/search/{bookings|users|trainers|audit}`, `/v1/catalogue/services` с faceted aggregations.
- Postgres FTS остаётся в коде как **legacy emergency fallback** только — включается если ES-кластер полностью недоступен; queries через simple `ILIKE` / `pg_trgm` против `sportlegion_booking` данных с degraded relevance и без facets. Toggle через feature flag.
- API authentication: tenant-scoped JWT (согласно [ADR-0073](adr/0073-multi-tenancy-organization.md)) определяет, какой tenant'а индекс query'ится; клиент не может указать tenant в URL.

Exit criterion: catalog search работает sub-100ms p95 против ElasticSearch; per-tenant isolation проверен integration-тестом; emergency fallback на Postgres FTS работает если ES выключен; reconciliation drift < 0.1%.

## Phase 17.5 — ElasticSearch federation (отложено)

Цель: cross-region ES federation через Cross-Cluster Replication (CCR) или Cross-Cluster Search (CCS) когда Phase B/C regional sharding активируется согласно [ADR-0087](adr/0087-multi-region-data-residency.md).

Эта фаза **отложена** пока один из триггеров в [ADR-0092](adr/0092-search-engine-elasticsearch-primary.md) и [ADR-0087](adr/0087-multi-region-data-residency.md) не станет релевантным:

- Phase B активирует регионарные shards → per-region ES кластеры с CCR
- Cross-region admin queries становятся bottleneck → CCS для global admin search
- Срабатывает одно из двух условий [ADR-0092](adr/0092-search-engine-elasticsearch-primary.md) (требование, выполнимое только патчем самого ElasticSearch, либо нужная возможность оказывается за ELv2) — миграция на OpenSearch, заложенная как reindex плюс переписывание query-слоя и клиента, а не как замена одного на другое

При триггере: деплой регионарных ES кластеров; конфигурация CCR follower indices для catalog данных, нуждающихся в global queryability; конфигурация CCS для admin-global queries; обновление `sportlegion_search` для маршрутизации по JWT `region` claim.

Exit criterion: регионарные ES кластеры operational; tenant индексы изолированы по региону согласно data-residency policy; cross-cluster admin search возвращает aggregated результаты в пределах p95 latency targets.

## Phase 18 — Интернационализация

Цель: контент каталога и UI-строки на английском, с активацией французского / немецкого / итальянского / хинди под Париж / Берлин / Рим / Мумбаи (плюс русский для диаспоры).

- Helper резолвинга локали согласно [ADR-0013](adr/0013-i18n-via-jsonb.md).
- Все seed-записи каталога заполнены для `en-US`, `fr-FR`, `de-DE`, `it-IT`, `hi-IN` (+ `ru-RU` для диаспоры).
- Форматирование чисел, дат и валют через `babel` (у INR индийская группировка разрядов лакх/крор — ₹1,49,900.00 — и две десятичные, как у EUR и USD).
- UI-строки бота в `sportlegion_bot/i18n/{locale}.py`.
- Notifications-шаблоны в tenant-scoped table поддерживают per-locale варианты.
- Hindi tokenizer fallback для Postgres FTS.
- Tenant config несёт `enabled_locales[]` — tenants opt'ят in в локали, нужные им.

Exit criterion: переключение локали меняет каждую user-видимую строку в боте, API, notifications.

## Phase 19 — Realtime-сервис

Цель: `sportlegion_realtime` как отдельный WebSocket / SSE сервис согласно [ADR-0071](adr/0071-service-decomposition-nine-services.md).

- Новый модуль `sportlegion_realtime/` с FastAPI app, websockets, config. По умолчанию Redis-only; опциональный `sportlegion_realtime_db` только если persistent connection-registry окажется нужен.
- WebSocket и SSE endpoints с JWT-on-upgrade аутентификацией.
- Connection registry в Redis pub/sub для in-process fanout.
- Подписки на `booking.events`, `service.events`, `class.events` из RabbitMQ.
- HTTP-fetch к booking при подключении (service-identity JWT, narrow scope) для initial state.
- Live-availability stream, live-class-roster stream, live-admin-dashboard event stream.
- Per-tenant connection scoping.

Exit criterion: клиент подключается через WebSocket, подписывается на класс, видит live-обновления capacity по мере регистраций / отмен других пользователей.

## Phase 20 — Observability, resilience, операции

Цель: полный telemetry pipeline и операционный тулинг через все девять сервисов.

- OpenTelemetry-инструментация в каждом сервисе согласно [ADR-0018](adr/0018-opentelemetry-collector.md): авто-инструментация для FastAPI, SQLAlchemy, Redis, httpx, aiogram, aio-pika, websockets.
- Prometheus-дашборды, покрывающие все девять сервисов в `ops/grafana/`.
- Alertmanager с трёхуровневой маршрутизацией; runbooks в `docs/runbooks/` для каждого critical-алерта.
- SLO и error-budget policy согласно [ADR-0032](adr/0032-slo-and-error-budget-policy.md), per-service.
- Load-тесты согласно [ADR-0030](adr/0030-load-testing-methodology.md) — baseline / stress / spike / soak / failover сценарии.
- Backup-стратегия (WAL-G / pgBackRest) per-database + задокументированный restore drill.
- Мониторинг глубины очередей RabbitMQ и лага outbox-релея; алерты на DLQ size; `rabbitmq_cluster_partitions` алертится на любом ненулевом значении.
- Vault audit log стримится в Loki.
- Cost-tracking интеграция согласно [ADR-0033](adr/0033-cost-model-methodology.md).

Exit criterion: симулированный outage любого сервиса или shared-store укладывается в RTO-бюджет с timeline'ом, видимым в Grafana.

## Phase 21 — Active-active production-топология

Цель: три peer-class хоста, трёхконтинентальный деплой с HA через все девять сервисов.

- **Три peer-class хоста** согласно [ADR-0086](adr/0086-capacity-planning-baseline.md): EU primary + Americas + APAC; идентичные specs и software-стек на каждом.
- Patroni 4.1.2 + etcd 3-node full quorum согласно [ADR-0019](adr/0019-postgres-ha-patroni-etcd.md) (revised: без witness асимметрии — все три full peers). **Синхронная репликация** с `ANY 2` sync standbys согласно [ADR-0088](adr/0088-synchronous-replication-postgres.md) (RPO = 0). Все базы под [ADR-0072](adr/0072-database-per-service.md) живут в этом кластере.
- Active-active application-слой согласно [ADR-0031](adr/0031-active-active-application-deployment.md): все три хоста обслуживают трафик всех девяти сервисов.
- WireGuard mesh согласно [ADR-0089](adr/0089-wireguard-mesh-network.md) несёт весь inter-host трафик; public-WAN порты для infrastructure-протоколов закрыты.
- HAProxy + keepalived/VIP согласно [ADR-0090](adr/0090-edge-load-balancing-nginx-haproxy.md) для application LB и DB-front primary discovery.
- PgBouncer на каждом Postgres-хосте (уточнено в revised [ADR-0072](adr/0072-database-per-service.md)); per-database / per-user пулы.
- RAID 1 disk reliability согласно [ADR-0091](adr/0091-disk-reliability-raid1.md) на каждом хосте.
- Cloudflare перед всеми публичными эндпоинтами с geo-LB; Cloudflare Tunnel для внутренних сервисов (Vault UI, Airflow webserver, Grafana).
- Единый RabbitMQ-кластер, по ноде на хост, quorum queues с `queue-leader-locator = client-local` и `cluster_partition_handling = pause_minority` согласно [ADR-0079](adr/0079-rabbitmq-topology.md).
- Site-replication MinIO между тремя хостами согласно [ADR-0045](adr/0045-object-storage-minio.md).
- Shared Redis-кластер для cross-origin стейта (Sentinel-managed).
- Vault three-node Raft кластер на хостах согласно [ADR-0077](adr/0077-secrets-management-vault.md).
- ElasticSearch three-node кластер согласно [ADR-0092](adr/0092-search-engine-elasticsearch-primary.md).
- Feature-флаги через self-hosted Unleash согласно [ADR-0034](adr/0034-feature-flags-progressive-delivery.md).
- Pipeline ротации секретов согласно [ADR-0038](adr/0038-secrets-rotation-policy.md).
- GitHub Actions pipeline пушит в GHCR; rolling deploy через SSH per service per host с Patroni switchover перед primary-host drain.
- Smoke-test намеренного primary-host failover; chaos drills для: HAProxy primary kill (VIP failover), Patroni primary kill (cluster failover), single-disk failure на RAID 1, WireGuard peer disconnect.

Exit criterion: деплой переживает контролируемый outage primary-host в задокументированный RTO ≤ 30s и RPO = 0 согласно [docs/quality-targets.ru.md](quality-targets.ru.md). Recovery runbook — одна страница. Все chaos drills проходят.

## Phase 22 — Фундамент warehouse (CDC + ClickHouse + raw layer)

Цель: фундамент data-платформы — CDC-стримы из каждой application-БД в ClickHouse warehouse raw layer согласно [ADR-0082](adr/0082-warehouse-data-layers.md).

- Новый модуль `sportlegion_warehouse/` согласно [ADR-0071](adr/0071-service-decomposition-nine-services.md), с поддиректориями `debezium/`, `dbt/`, `airflow/`.
- Alembic для `sportlegion_warehouse_metadata_db` (Airflow / dbt internal state).
- Деплой Debezium Connect с коннекторами для каждой application-БД (booking, payments, notifications, search) согласно [ADR-0035](adr/0035-analytics-boundary-cdc.md).
- RabbitMQ `cdc.events` exchange с per-source routing keys согласно [ADR-0078](adr/0078-inter-service-event-taxonomy.md).
- Деплой ClickHouse cluster с three-layer database структурой: `sportlegion_warehouse_raw`, `_staging`, `_marts`.
- Raw-layer loader: подписывается на `cdc.events`, persists в `raw_*` таблицы в ClickHouse с metadata-колонками (`_cdc_op`, `_cdc_ts`, `_warehouse_ingested_at`).
- Event-stream snapshot loader: подписывается на `*.events`, persists в `raw_events_*` в ClickHouse.
- Reconciliation-задача: hourly compare row counts между source Postgres и raw ClickHouse, alert на drift > 0.1%.

Exit criterion: запись в booking_db видна в raw ClickHouse в течение 30 секунд; row-count reconciliation проходит.

## Phase 23 — Warehouse-трансформации (dbt)

Цель: полный dbt-проект от raw до marts согласно [ADR-0084](adr/0084-dbt-warehouse-transformations.md), со star schema и SCD Type 2 согласно [ADR-0083](adr/0083-warehouse-star-schema-scd2.md).

- Структура проекта `sportlegion_warehouse/dbt/`: `models/staging/`, `models/intermediate/`, `models/marts/`, `snapshots/`, `tests/`, `macros/`, `seeds/`, `analyses/`.
- dbt-sources declaration ссылается на raw layer с freshness checks.
- Staging-модели для каждой raw-таблицы (deduplication, type normalisation, soft-delete handling, PII hashing, locale canonicalisation).
- Intermediate-модели для cross-cutting joins (`int_booking_with_payment_state`, `int_user_session_history`).
- Marts:
  - **Dimensions**: `dim_user`, `dim_user_cohort`, `dim_tenant`, `dim_location`, `dim_service`, `dim_trainer`, `dim_sport`, `dim_time`, `dim_membership_plan`, `dim_payment_provider`.
  - **Fact-таблицы**: `fact_booking_lifecycle`, `fact_payment`, `fact_subscription_lifecycle`, `fact_class_attendance`, `fact_ai_query`, `fact_tool_call`, `fact_notification_delivery`, `fact_search_query`.
  - **Aggregates**: `agg_daily_revenue`, `agg_weekly_active_users`, `agg_monthly_retention_cohorts`.
- Snapshots для SCD Type 2 dimensions: `snapshot_user`, `snapshot_service`, `snapshot_trainer`, `snapshot_location`, `snapshot_tenant`, `snapshot_membership_plan`.
- Macros: `tenant_filter`, `soft_delete_filter`, `pii_hash`, `current_dim_lookup`.
- Tests: schema-тесты на каждой модели, singular tests для cross-table инвариантов, dbt-utils + dbt-expectations пакеты.
- dbt-docs build деплоится на static-host endpoint за Cloudflare Zero Trust.
- CI: `dbt build --select state:modified+ --defer` против testcontainer ClickHouse.
- Initial Metabase / Grafana дашборды поверх marts.

Exit criterion: продуктовый вопрос ("какая sport-family даёт самую высокую конверсию в годовой membership в этом квартале?") отвечается в Metabase против marts; dbt-тесты проходят; SCD-2 история видна.

## Phase 24 — Airflow-оркестрация

Цель: полная оркестрация data-pipeline согласно [ADR-0085](adr/0085-airflow-data-pipeline-orchestration.md) — dbt scheduling, reverse-ETL, reconciliation, ML retraining, operational DAG'и.

- Airflow webserver / scheduler / workers / triggerer задеплоены согласно [ADR-0085](adr/0085-airflow-data-pipeline-orchestration.md).
- CeleryExecutor с RabbitMQ broker (отдельный vhost `airflow`).
- Vault secrets backend для Airflow connections.
- Webserver за Cloudflare Zero-Trust Access.
- Категории DAG приземляются:
  - **Transformation**: `dbt_staging_hourly`, `dbt_marts_daily`, `dbt_snapshots_fast`, `dbt_snapshots_slow`, `dbt_test_30min`, `dbt_source_freshness_5min`.
  - **Reconciliation**: `reconcile_payments_oltp_vs_warehouse_hourly`, `reconcile_subscription_state_daily`.
  - **Reverse-ETL**: `push_high_value_users_to_notifications`, `push_at_risk_churn_to_marketing`. Calls идут через service-identity JWT в API потребляющих сервисов согласно [ADR-0080](adr/0080-service-to-service-auth.md).
  - **Operational**: `vacuum_warehouse_partitions_weekly`, `audit_log_archive_monthly`, `backup_metadata_db_daily`, `gdpr_anonymisation_daily` (анонимизирует soft-deleted users 30 дней post-soft-delete согласно [ADR-0074](adr/0074-soft-delete-pattern.md)).
  - **ML retraining (placeholder)**: `retrain_churn_classifier_weekly`, `retrain_recommendation_model_daily`. Initial pipelines stub-only; реальный training отложен пока корпус не вырастет.
- Airflow audit log стримится в Loki.
- Slack failure-нотификации для всех production-critical DAG.

Exit criterion: end-to-end data flow доказан — запись в booking → CDC → raw → staging → marts → reverse-ETL update в notifications, всё оркестрируется Airflow с full observability; GDPR-анонимизация DAG корректно анонимизирует soft-deleted test user через 30 дней.

## Beyond Phase 24

Инициативы ниже сознательно не входят в текущую фазу — они требуют либо реального трафика, либо реальных пользователей, либо коммерческого деплоя.

- **Регионарный shard split (Phase B в DESIGN).** Активировать роутинг по `User.home_region`, когда non-EU регионального трафика (US / India резиденты) будет достаточно; outbox-based репликация каталога.
- **Полный geo-split (Phase C в DESIGN).** Регионарные primary-инстансы в APAC и US.
- **Реальные платёжные провайдеры.** Реализация stub'ов `PaymentProvider` и `SubscriptionProvider` против live Stripe, Razorpay и Cashfree sandboxes.
- **Реальные notification-каналы.** Замена notifications-сервис stubs на реальные FCM, APNs, SendGrid, Twilio, WhatsApp Business интеграции end-to-end.
- **Class packs (10-pack / 20-pack visit modes).** Сейчас отложены согласно [ADR-0063](adr/0063-visit-and-membership-pricing.md).
- **Fine-tuned модели.** Opt-in per use case согласно [ADR-0040](adr/0040-fine-tuning-strategy.md).
- **Image-генерация** (отложена согласно [ADR-0060](adr/0060-multimodal-ai-capabilities.md)).
- **DAST и live-security testing.** OWASP ZAP сканы против staging, red-team упражнения.
- **Multi-agent debate enrolment.** Механизм DebateGraph ([ADR-0054](adr/0054-multi-agent-debate.md)) — конкретный enrolment per skill требует production-данных.
- **Web frontend.** First-party веб-клиент в отдельном репозитории (`sportlegion_web`).
- **Native mobile app.** Требуется чтобы разблокировать пути HealthKit (iOS) и Health Connect (Android).
- **Tenant-silo deployments для enterprise tier.** Dedicated infrastructure per high-value tenant согласно [ADR-0073](adr/0073-multi-tenancy-organization.md).
- **Service mesh adoption.** Re-evaluate согласно [ADR-0081](adr/0081-service-mesh-not-adopted.md) re-evaluation criteria — likely на K8s migration.
- **K8s migration сам по себе.** Сейчас bare hosts согласно [ADR-0031](adr/0031-active-active-application-deployment.md); миграция разблокировала бы несколько отложенных решений.
- **Федерация поиска между кластерами.** Пер-региональные кластеры ElasticSearch с CCR/CCS, отложено согласно [ADR-0092](adr/0092-search-engine-elasticsearch-primary.md) до момента, когда региональный шардинг по [ADR-0087](adr/0087-multi-region-data-residency.md) сделает один растянутый кластер неправильной формой.

## Поддержание этого документа в актуальном состоянии

Каждая завершённая фаза заканчивается записью в CHANGELOG, обновлениями релевантных ADR (Proposed → Accepted с revision-историей) и короткой ретроспективой в описании PR — что было пересмотрено относительно плана. Если фаза заброшена — её запись здесь помечается как заброшенная, а не удаляется; обоснование является частью записи.
