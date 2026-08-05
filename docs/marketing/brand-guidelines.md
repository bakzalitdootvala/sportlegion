# Brand guidelines

**Language:** English · [Русский](brand-guidelines.ru.md)

## Mission

Remove geography as a barrier between athletes and the sports they love.

## Slogan / tagline

**"Find your sport, anywhere in the world."**

Variations for context:

- Short: "Find your sport, anywhere."
- Operator-facing: "The platform your members never leave behind."
- B2B headline: "Cult.fit-class experience. Global reach. Compliance built in."

## Voice and tone

- **Confident, not cocky** — we know we're solving a real problem
- **Globally-minded, locally-rooted** — speak the local language and idiom in each region; don't pretend to be local-everywhere from a single voice
- **Engineering-respectful** — many of our operator-tenants have technical staff; we don't oversimplify when the audience can handle nuance
- **Member-centric** — when speaking to operators, frame in terms of their member experience
- **Plainspoken** — no buzzword salad; "AI-powered hyperscale synergistic platform" is forbidden

## Voice per locale

### English (US/EU/global)

Direct, optimistic, modern. Active voice. Short sentences. American or British spelling per audience.

### Hindi (IN)

Warm, family-oriented, respectful. Honorifics where appropriate. Mix of Hindi + English (Hinglish) acceptable in casual contexts; formal Hindi in regulated content.

### French (EU FR/BE/LU — Paris launch tenant)

Slightly more formal than English equivalent. Tu/vous distinction respected (vous in operator-facing, tu in casual member content where pre-established). Avoid Anglicisms in marketing copy where a clean French equivalent exists ("séance" not "session" in member-facing contexts).

### German (EU DE/AT/CH — Berlin launch tenant)

Direct, precise, no flourish. Sie in operator-facing always. German consumers expect SEPA Direct Debit as a payment option in checkout copy — say "Lastschrift" explicitly, not just "direct debit". Compound nouns are fine when they're standard (Mitgliedschaft, Trainingsplan, Buchungsbestätigung).

### Italian (EU IT — Rome launch tenant)

Warm but not informal in operator-facing; Lei in B2B contexts always, tu in casual member-facing where pre-established. Italian consumers expect Bocce, Pallavolo, and Calcio Storico if your facility offers traditional sports — use the local terms, not English equivalents. SDD (formerly RID) is the local term for SEPA Direct Debit on invoices.

### Spanish (EU ES + future LATAM)

Warm, inclusive, peninsular Spanish for EU; neutral Latin American for future expansion.

### Russian (diaspora across all EU + US locations)

Substantial Russian-speaking communities across our locations — ~2.5M Russian speakers in Germany (Destatis Mikrozensus 2023), Berlin's own community estimated at 150-250k and concentrated in Marzahn-Hellersdorf, Reinickendorf, Charlottenburg-Wilmersdorf and Mitte, plus Paris, Rome and Los Angeles. UI strings and member-facing copy translated to `ru-RU` for diaspora opt-in. Voice — clear, direct, avoid heavy bureaucratic register; brotherly tone in casual contexts.

## Logo

(Logo design itself is a separate creative deliverable; this section documents usage rules)

- Minimum size 32px in any dimension
- Clear-space requirement: 1× the height of the symbol on all sides
- Approved colour: brand-primary (defined in design system); white on dark backgrounds; black mono on print
- Wordmark or symbol-only acceptable; never combine with another logo without explicit pairing layout

## Colours

- **Brand primary**: deep blue (energy, trust, sport)
- **Brand secondary**: warm orange (action, motion)
- **Neutrals**: charcoal grey (text), light grey (UI background), white
- **Status**: green (success), amber (warning), red (error)
- Accessibility: all text/background combinations meet WCAG AA contrast minimum (4.5:1 normal, 3:1 large)

## Typography

- **Display / Headline**: a modern sans-serif with strong character (e.g. Inter, custom display face)
- **Body**: a highly-readable sans-serif (Inter family suffices)
- **Hindi**: Noto Sans Devanagari pairs cleanly with Inter; renders Devanagari conjuncts correctly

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

`Intl.NumberFormat('en-IN', {style: 'currency', currency: 'INR'})` handles the IN grouping correctly. `it-IT` uses dot for thousands and comma for decimal — same convention as `de-DE`.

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

ISO 8601 (YYYY-MM-DD) accepted in technical / admin contexts in all locales.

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

`libphonenumber` handles formatting; brand templates use the locale-appropriate format.

## Brand language do's and don'ts

### Do

- Use "members" for end users (not "customers" or "users")
- Use "operators" for tenant gym/studio owners (not "merchants" or "clients")
- Use "facility" for the physical location (not "venue" — too event-coded)
- Use "session" for the bookable unit (not "appointment" — too medical)
- Refer to the platform as "SportLegion" — single word, capital S, capital L

### Don't

- "Mindbody-killer" / "Cult.fit-killer" — punching down is bad voice
- "AI-powered" as adjective — say what the AI does, don't decorate
- "Synergistic", "leverage", "drive efficiencies" — buzzword soup
- Mock competitors — they exist, they have customers, we win on merit

## Slogans for specific use cases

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

## See also

- [README.md](README.md) — overall marketing strategy
- [channel-matrix.md](channel-matrix.md) — voice consistency per channel
- [gtm-playbook-us.md](gtm-playbook-us.md) — US-specific positioning
- [gtm-playbook-eu.md](gtm-playbook-eu.md) — EU-specific positioning
- [gtm-playbook-in.md](gtm-playbook-in.md) — IN-specific positioning
