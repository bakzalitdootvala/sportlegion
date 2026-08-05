# 0013. Internationalisation via JSONB fields and a locale fallback chain

- **Status:** Proposed
- **Date:** 2026-04-07
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-07 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

The network spans five primary locales for content (`en-US`, `fr-FR`, `de-DE`, `it-IT`, `hi-IN`) plus `ru-RU` for the established Russian-speaking diaspora across Berlin / Paris / Rome / LA, and the UI will need to render service titles, descriptions, and recovery notes in whichever language the user prefers. There is a standard trade-off for storing multilingual content:

1. **Translations table.** A dedicated `service_translations (service_id, locale, title, description)` row per service per locale. Relational, indexable, supports full-text search per language with a tsvector per row.
2. **JSONB column.** One column per translatable field, holding a `{locale: text}` object. Flat query path, no join for the common case.

The needs here are modest: the catalog has hundreds of rows, not millions; full-text search is not on the immediate roadmap; the common query is "give me this service's title in the user's locale". The heavy machinery of a translations table is not yet earning its keep.

But the choice must leave room to grow. If full-text search on service descriptions becomes a feature, we should be able to migrate to a translations table in one pass, not in a slow grind.

## Decision

Translatable text lives in JSONB columns with locale keys. A consistent fallback chain resolves the display string from the stored shape plus the user's preference.

### Schema

```python
class Service(Base):
    __tablename__ = "services"

    id: Mapped[UUID] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(unique=True)
    title_i18n: Mapped[dict[str, str]] = mapped_column(JSONB)
    description_i18n: Mapped[dict[str, str]] = mapped_column(JSONB)
    recovery_notes_i18n: Mapped[dict[str, str] | None] = mapped_column(JSONB)
    # ...
```

`title_i18n` holds a shape like `{"en-US": "Workout", "fr-FR": "Entraînement", "de-DE": "Training", "it-IT": "Allenamento", "hi-IN": "व्यायाम", "ru-RU": "Тренировка"}`.

Locale keys are always BCP 47 tags with both language and region (`en-US`, not `en`), for future-proofing against region-specific copy (`en-US` vs `en-GB`, `fr-FR` vs `fr-CA`).

### Locale resolution

A request resolves its locale through a fallback chain, high priority to low:

1. `User.preferred_locale` — set explicitly through the profile settings.
2. The `Accept-Language` header, parsed into a BCP 47 tag and validated against supported locales.
3. Telegram `from_user.language_code` for bot requests (`fr` → `fr-FR`, `de` → `de-DE`, `it` → `it-IT`, `hi` → `hi-IN`, `ru` → `ru-RU`, anything else → `en-US`).
4. `Location.default_locale` — if the request is scoped to a specific gym.
5. `en-US` — the global fallback.

The chain resolves to a single chosen locale *before* any JSONB reads. The reader function then does:

```python
def localised(field: dict[str, str], preferred: str) -> str:
    return (
        field.get(preferred)
        or field.get("en-US")
        or next(iter(field.values()), "")
    )
```

The hardcoded `"en-US"` fallback is deliberate: it guarantees a non-empty string for any row that has content in at least one locale. The final `next(iter(...))` covers the edge case of a row whose `en-US` key was never populated.

### Ownership of translations

- **Catalog content** (service titles, descriptions, recovery notes) is written by administrators through the admin API. The admin interface exposes one field per locale, not a raw JSONB editor.
- **UI strings** (bot prompts, error messages) live in `sportlegion_bot/i18n/{locale}.py` and are authored by developers. These are not in the database.
- **API error messages** are produced as error codes (`booking.slot_taken`), resolved to locale text by the client or the bot.

### Validation

A pre-commit hook ensures every service catalog fixture has the `en-US` key (mandatory global fallback) plus at least one of the location's primary locales for the location it ships with. Fixtures intended for the Paris launch must include `fr-FR`; fixtures for Berlin must include `de-DE`; fixtures for Rome must include `it-IT`; fixtures for Mumbai must include `hi-IN`. `ru-RU` is encouraged across all fixtures because diaspora coverage spans Berlin / Paris / Rome / LA, but absent `ru-RU` falls back gracefully to `en-US`.

An API-level validator rejects incoming admin writes that attempt to remove the `en-US` key from a row — losing the global fallback silently is too easy.

### Locale formatting (numbers, dates, currencies)

Not stored, formatted. The backend returns `start_at` as a UTC timestamp and `amount` as a decimal plus a currency code. The frontend (and the bot) formats via `babel` using the resolved locale:

```python
from babel.dates import format_datetime
from babel.numbers import format_currency

format_datetime(booking.start_at, "long", locale=preferred)
format_currency(amount, currency, locale=preferred)
```

All three currencies in the mix carry two decimal places, so the trap is not the precision — it is the **digit grouping**. INR groups in the Indian lakh system (`₹1,49,900.00`, i.e. 2-2-3 from the right), USD groups 3-3-3 (`$149,900.00`), and EUR in `fr-FR` changes both the group separator and the decimal mark (`149 900,00 €`). `babel` handles all three from CLDR data; an ad-hoc `f"{amount:,.2f}"` renders exactly one of them correctly and silently mangles the other two.

## Consequences

**Easier:**

- One row per service. Admin queries, catalogue listings, and availability joins need no extra JOIN.
- Adding a new locale is a data operation, not a schema change. Populate the `fr-FR` key across the existing rows and the Paris launch has translations.
- Cache invalidation is simple — a service update invalidates one row.

**Harder:**

- No per-locale full-text search. GIN indexes on JSONB are possible (`USING GIN (title_i18n jsonb_path_ops)`) but they do not provide the stemmed, language-aware search that a tsvector per row would. When that feature lands, the migration path is:
  1. Create `service_translations` in an expand step.
  2. Backfill from JSONB columns.
  3. Keep JSONB as a shadow for one release cycle.
  4. Drop JSONB after callers migrate.
- Catalogue consistency falls on the admin interface and on validators. The JSONB column itself does not enforce "every row has an English key"; the write path does.
- Locale resolution logic is a shared helper, not a framework primitive. Three services need to agree on how they pick a locale. The chain above lives in a single module used by all of them.

## Alternatives considered

### Translations table from day one

The right answer for a system that genuinely needs full-text search per language, or that expects tens of thousands of catalog rows. For a hundreds-of-rows catalog at this stage, it is additional joins and additional inserts for zero current benefit.

### One column per locale

`title_en`, `title_fr`, `title_de`, `title_it`, `title_hi`, `title_ru` — simple, rigid, adds a migration for every new locale. Rejected because future per-region variants (`title_en_GB` vs `title_en_US`, `title_fr_CA` vs `title_fr_FR`) or expansion to Tier 2 locales would be painful.

### Store one copy and translate at read time (LLM-driven)

Cheap to populate, expensive to serve, unpredictable on technical terms. A user visiting the Mumbai location wants the canonical Indian title, not an on-the-fly paraphrase. Rejected.

### Separate content service

The pattern at Shopify scale. Overkill here; we would be running a tier-one service for dozens of catalogue rows.
