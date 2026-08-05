# Marketing — стратегическая документация

> Не-кодовая marketing стратегия, дополняющая `sportlegion_marketing` сервис. Owned product / growth function; consumed engineering для technical alignment.

**Язык:** [English](README.md) · Русский

## Зачем эта папка существует

Сервис `sportlegion_marketing` доставляет *технический* слой growth engineering — campaign engine, audience segmentation, A/B framework, lifecycle automation, attribution. Эта папка доставляет *стратегический* слой — решения, против которых технический слой исполняется.

Платформа, которая останавливается на "у нас есть campaign engine" без "какие кампании, в каком voice, для каких аудиторий, с каким сообщением" — неполная. Эта папка эту дыру закрывает.

## Содержимое

- [channel-matrix.ru.md](channel-matrix.ru.md) — per-region channel allocation (какие каналы используем для каких типов сообщений в US / EU / IN)
- [gtm-playbook-us.ru.md](gtm-playbook-us.ru.md) — go-to-market для US tenants (positioning, ICP, value prop, key competitors)
- [gtm-playbook-eu.ru.md](gtm-playbook-eu.ru.md) — go-to-market для EU tenants
- [gtm-playbook-in.ru.md](gtm-playbook-in.ru.md) — go-to-market для IN tenants
- [brand-guidelines.ru.md](brand-guidelines.ru.md) — logo, colours, voice, tone, slogan, language treatment per locale
- [pricing-strategy.ru.md](pricing-strategy.ru.md) — pricing rationale per region, tier philosophy, freeze/pause UX, referral mechanics
- [lifecycle-map.ru.md](lifecycle-map.ru.md) — user lifecycle communication map (welcome → activation → retention → reactivation → win-back)
- [seo-content.ru.md](seo-content.ru.md) — SEO и content strategy для organic acquisition

## Как эта папка относится к коду

- `docs/marketing/` описывает **что мы хотим делать** (strategy, positioning, messaging)
- `sportlegion_marketing/` реализует **как мы это делаем** (campaign engine, automation rules, segmentation queries)
- `sportlegion_notifications/` доставляет **реальные сообщения** (по [ADR-0107](../adr/0107-marketing-service-bounded-context.md) bounded contexts)

Когда marketing strategy меняется:

1. Обновляем соответствующий doc в `docs/marketing/`
2. Переводим strategy в конкретные campaign / audience / rule definitions
3. Конфигурируем их в `sportlegion_marketing` admin или через API
4. Notifications доставляет через существующую channel infrastructure

## Core positioning

**Слоган: "Find your sport, anywhere in the world."**

SportLegion существует, чтобы убрать географию как барьер между атлетами и спортами, которые они любят. Индиец, переехавший в Чикаго, должен найти крикет. Бразилец в Берлине — капоэйру. Немец в Бангалоре — гандбол. **Sports have no borders. We follow the player.**

Это positioning отличает платформу от региональных incumbents (Cult.fit IN-only, Mindbody US/EU-focused, Glofox EU-focused). Это foundational message, которое каждый marketing artefact подкрепляет.

## См. также

- [sportlegion_marketing service README](../../sportlegion_marketing/README.ru.md) — технический слой
- [ADR-0107: Marketing service bounded context](../adr/0107-marketing-service-bounded-context.md)
- [ADR-0109: Global sport catalog](../adr/0109-global-sport-catalog.md) — архитектурный backbone positioning'а "find your sport, anywhere"
