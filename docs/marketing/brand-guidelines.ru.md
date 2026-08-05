# Brand guidelines

**Язык:** [English](brand-guidelines.md) · Русский

## Mission

Убрать географию как барьер между атлетами и спортами, которые они любят.

## Slogan / tagline

**"Find your sport, anywhere in the world."**

Variations для context:

- Short: "Find your sport, anywhere."
- Operator-facing: "The platform your members never leave behind."
- B2B headline: "Cult.fit-class experience. Global reach. Compliance built in."

## Voice and tone

- **Confident, не cocky** — мы знаем что решаем real problem
- **Globally-minded, locally-rooted** — speak местный язык и idiom в каждом регионе; не pretend быть local-everywhere from single voice
- **Engineering-respectful** — многие из наших operator-tenants имеют technical staff; мы не oversimplify когда audience может handle nuance
- **Member-centric** — когда speaking к operators, frame в terms их member experience
- **Plainspoken** — никакого buzzword salad; "AI-powered hyperscale synergistic platform" запрещён

## Voice per locale

### English (US/EU/global)

Direct, optimistic, modern. Active voice. Short sentences. American или British spelling per audience.

### Hindi (IN)

Warm, family-oriented, respectful. Honorifics где appropriate. Mix Hindi + English (Hinglish) acceptable в casual contexts; formal Hindi в regulated content.

### French (EU FR/BE/LU — Paris launch tenant)

Slightly more formal чем English equivalent. Tu/vous distinction respected (vous в operator-facing, tu в casual member content где pre-established). Avoid англицизмов в marketing copy где есть clean French equivalent ("séance" not "session" в member-facing contexts).

### German (EU DE/AT/CH — Berlin launch tenant)

Direct, precise, no flourish. Sie в operator-facing always. German consumers ожидают SEPA Direct Debit как payment option в checkout copy — say "Lastschrift" explicitly, not just "direct debit". Compound nouns OK когда они standard (Mitgliedschaft, Trainingsplan, Buchungsbestätigung).

### Italian (EU IT — Rome launch tenant)

Warm but not informal в operator-facing; Lei в B2B contexts always, tu в casual member-facing где pre-established. Italian consumers ожидают Bocce, Pallavolo, Calcio Storico если facility offers traditional sports — use local terms, not English equivalents. SDD (formerly RID) — local term для SEPA Direct Debit на invoices.

### Spanish (EU ES + future LATAM)

Warm, inclusive, peninsular Spanish для EU; neutral Latin American для future expansion.

### Russian (диаспора across all EU + US locations)

Существенные русскоязычные communities по нашим локациям — ~2.5 млн говорящих по-русски дома в Германии (Destatis Mikrozensus 2023), берлинская община оценивается в 150-250 тыс. и сосредоточена в Marzahn-Hellersdorf, Reinickendorf, Charlottenburg-Wilmersdorf и Mitte, плюс Paris, Rome, Los Angeles. UI strings и member-facing copy translated в `ru-RU` для diaspora opt-in. Voice — clear, direct, avoid heavy bureaucratic register; brotherly tone в casual contexts.

## Logo

(Logo design itself — separate creative deliverable; этот section документирует usage rules)

- Minimum size 32px in any dimension
- Clear-space requirement: 1× height of symbol на all sides
- Approved colour: brand-primary (defined in design system); white на dark backgrounds; black mono для print
- Wordmark или symbol-only acceptable; never combine с другим logo без explicit pairing layout

## Colours

- **Brand primary**: deep blue (energy, trust, sport)
- **Brand secondary**: warm orange (action, motion)
- **Neutrals**: charcoal grey (text), light grey (UI background), white
- **Status**: green (success), amber (warning), red (error)
- Accessibility: все text/background combinations meet WCAG AA contrast minimum (4.5:1 normal, 3:1 large)

## Typography

- **Display / Headline**: modern sans-serif с strong character (e.g. Inter, custom display face)
- **Body**: highly-readable sans-serif (Inter family suffices)
- **Hindi**: Noto Sans Devanagari pairs cleanly с Inter; renders Devanagari conjuncts correctly

## Currency display per locale

| Locale | Format | Example |
|---|---|---|
| en-US | $X,XXX.XX | $1,499.00 |
| en-GB | £X,XXX.XX | £1,499.00 |
| fr-FR | X XXX,XX € | 1 499,00 € |
| de-DE | X.XXX,XX € | 1.499,00 € |
| it-IT | X.XXX,XX € | 1.499,00 € |
| en-IN | ₹X,XX,XXX.XX (Indian grouping) | ₹1,49,900.00 |
| hi-IN | ₹X,XX,XXX.XX | ₹1,49,900.00 |
| ru-RU (diaspora — uses location's currency) | per-location format | 1 499,00 € (in EU) / $1,499.00 (in US) |

`Intl.NumberFormat('en-IN', {style: 'currency', currency: 'INR'})` handles IN grouping correctly. `it-IT` uses dot для thousands и comma для decimal — same convention что у `de-DE`.

## Date format per locale

| Locale | Format | Example |
|---|---|---|
| en-US | MM/DD/YYYY | 05/15/2026 |
| en-GB | DD/MM/YYYY | 15/05/2026 |
| fr-FR | DD/MM/YYYY | 15/05/2026 |
| de-DE | DD.MM.YYYY | 15.05.2026 |
| it-IT | DD/MM/YYYY | 15/05/2026 |
| en-IN | DD/MM/YYYY | 15/05/2026 |
| hi-IN | DD/MM/YYYY | 15/05/2026 |
| ru-RU | DD.MM.YYYY | 15.05.2026 |

ISO 8601 (YYYY-MM-DD) accepted в technical / admin contexts во всех locales.

## Phone format per locale

| Locale | Format | Example |
|---|---|---|
| en-US | +1 (XXX) XXX-XXXX | +1 (415) 555-0123 |
| en-GB | +44 XXXX XXXXXX | +44 7700 900123 |
| fr-FR | +33 X XX XX XX XX | +33 1 23 45 67 89 |
| de-DE | +49 XXX XXXXXXXX | +49 30 12345678 |
| it-IT | +39 XXX XXX XXXX | +39 06 1234 5678 |
| en-IN / hi-IN | +91 XXXXX XXXXX | +91 98765 43210 |
| ru-RU (diaspora) | per-location format | +49 / +33 / +39 / +1 as appropriate |

`libphonenumber` handles formatting; brand templates используют locale-appropriate format.

## Brand language do's and don'ts

### Do

- Use "members" для end users (не "customers" или "users")
- Use "operators" для tenant gym/studio owners (не "merchants" или "clients")
- Use "facility" для physical location (не "venue" — too event-coded)
- Use "session" для bookable unit (не "appointment" — too medical)
- Refer к платформе as "SportLegion" — single word, capital S, capital L

### Don't

- "Mindbody-killer" / "Cult.fit-killer" — punching down is bad voice
- "AI-powered" как adjective — скажи what AI does, don't decorate
- "Synergistic", "leverage", "drive efficiencies" — buzzword soup
- Mock competitors — они existу, имеют customers, мы win по merit

## Slogans для specific use cases

- **Travel**: "Where your sport lives, you live."
- **Cross-cultural**: "Your sport is everywhere. Now your platform is too."
- **For operators**: "Your members. Their world. One platform."
- **For Indian tenants**: "Cult.fit जैसा अनुभव. ग्लोबल पहुँच." (Cult.fit-class experience, global reach)
- **For US tenants**: "Mindbody is the standard. SportLegion is what comes next."
- **For French tenants (Paris)**: "La discipline européenne. La portée mondiale. RGPD intégré."
- **For German tenants (Berlin)**: "Europäische Disziplin. Globale Reichweite. DSGVO eingebaut."
- **For Italian tenants (Rome)**: "Disciplina europea. Portata globale. GDPR integrato."
- **For EU tenants (general)**: "European-built. Globally-connected. GDPR by design."
- **For Russian-speaking diaspora**: "Твой спорт. Где бы ты ни был." (Your sport. Wherever you are.)

## См. также

- [README.ru.md](README.ru.md) — overall marketing strategy
- [channel-matrix.ru.md](channel-matrix.ru.md) — voice consistency per channel
- [gtm-playbook-us.ru.md](gtm-playbook-us.ru.md) — US-specific positioning
- [gtm-playbook-eu.ru.md](gtm-playbook-eu.ru.md) — EU-specific positioning
- [gtm-playbook-in.ru.md](gtm-playbook-in.ru.md) — IN-specific positioning
