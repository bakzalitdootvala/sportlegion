# Marketing — strategic documentation

> Non-code marketing strategy that complements the `sportlegion_marketing` service. Owned by product / growth function; consumed by engineering for technical alignment.

**Language:** English · [Русский](README.ru.md)

## Why this folder exists

The `sportlegion_marketing` service ships the *technical* layer of growth engineering — campaign engine, audience segmentation, A/B framework, lifecycle automation, attribution. This folder ships the *strategic* layer — the decisions that the technical layer executes against.

A platform that stops at "we have a campaign engine" without "what campaigns, in what voice, to what audiences, with what message" is incomplete. This folder closes that gap.

## Contents

- [channel-matrix.md](channel-matrix.md) — per-region channel allocation (which channels we use for which message types in US / EU / IN)
- [gtm-playbook-us.md](gtm-playbook-us.md) — go-to-market for US tenants (positioning, ICP, value prop, key competitors)
- [gtm-playbook-eu.md](gtm-playbook-eu.md) — go-to-market for EU tenants
- [gtm-playbook-in.md](gtm-playbook-in.md) — go-to-market for IN tenants
- [brand-guidelines.md](brand-guidelines.md) — logo, colours, voice, tone, slogan, language treatment per locale
- [pricing-strategy.md](pricing-strategy.md) — pricing rationale per region, tier philosophy, freeze/pause UX, referral mechanics
- [lifecycle-map.md](lifecycle-map.md) — user lifecycle communication map (welcome → activation → retention → reactivation → win-back)
- [seo-content.md](seo-content.md) — SEO and content strategy for organic acquisition

## How this folder relates to code

- `docs/marketing/` describes **what we want to do** (strategy, positioning, messaging)
- `sportlegion_marketing/` implements **how we do it** (campaign engine, automation rules, segmentation queries)
- `sportlegion_notifications/` delivers **the actual messages** (per [ADR-0107](../adr/0107-marketing-service-bounded-context.md) bounded contexts)

When marketing strategy changes:

1. Update the relevant doc in `docs/marketing/`
2. Translate strategy into concrete campaign / audience / rule definitions
3. Configure those in `sportlegion_marketing` admin or via API
4. Notifications delivers per the existing channel infrastructure

## Core positioning

**Tagline: "Find your sport, anywhere in the world."**

SportLegion exists to remove geography as a barrier between athletes and the sports they love. An Indian moving to Chicago should find cricket. A Brazilian in Berlin should find capoeira. A German in Bangalore should find handball. **Sports have no borders. We follow the player.**

This positioning differentiates the platform from regional incumbents (Cult.fit IN-only, Mindbody US/EU-focused, Glofox EU-focused). It is the foundational message every marketing artefact reinforces.

## See also

- [sportlegion_marketing service README](../../sportlegion_marketing/README.md) — technical layer
- [ADR-0107: Marketing service bounded context](../adr/0107-marketing-service-bounded-context.md)
- [ADR-0109: Global sport catalog](../adr/0109-global-sport-catalog.md) — the architectural backbone of the "find your sport, anywhere" positioning
