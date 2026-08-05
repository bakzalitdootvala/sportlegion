# 0061. Sport catalog: Olympic disciplines plus region-popular sports

- **Status:** Proposed
- **Date:** 2026-04-25
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-25 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

The sport catalog has to cover an unusually wide structural surface for a single platform: a boxing gym, a yoga studio, a CrossFit box, an indoor tennis club, a multi-sport leisure centre, and a hockey arena have wildly different categories of training, equipment dependencies, and class formats. The catalog must accommodate all of them within a single relational model while keeping intelligible names and a controlled vocabulary the AI assistant ([ADR-0016](0016-rag-as-langgraph-stategraph.md)) can reason about.

Two things have to be decided up front: *what's in the catalog at launch* (so we ship with credible breadth) and *how the catalog is structured* (so it can scale without re-modelling). Without an explicit ADR the first implementation will pick whichever 30 sports the first contributor had in mind, then drift as new gyms onboard. That drift is what the catalog import discipline of [ADR-0010](0010-external-id-catalog-import.md) is meant to prevent — but it only works if the controlled vocabulary it imports against is stable.

## Decision

### Coverage at launch: Olympic + region-popular

The launch catalog covers, in priority order:

1. **All Summer Olympic sports from the union of the Paris 2024 and Los Angeles 2028 programmes** — 55 seeded disciplines. Paris 2024 was 32 sports; LA28 adds baseball, softball, cricket, flag football, lacrosse and squash, and swaps lightweight sculls for coastal rowing, while dropping breaking. The catalog seeds the **union**, because a facility that runs cricket does not care which Games it was in.
2. **All Winter Olympic sports** (Milano Cortina 2026 programme: 16 sport disciplines).
3. **Region-popular non-Olympic sports** for our five operating geographies, curated below.
4. **Cross-cutting fitness modalities** that aren't single-sport disciplines (CrossFit, HIIT, yoga, Pilates, Zumba, etc.) — these are the *bread and butter* of urban gyms regardless of region.

This is opinionated breadth on purpose. A booking platform for facility networks cannot launch with "we only do tennis and yoga" — operators in real markets need to onboard whatever they actually run.

### Summer Olympic sports — Paris 2024 ∪ Los Angeles 2028, frozen for the catalog seed

**55 disciplines.** LA28-only additions are marked `[LA28]`; breaking was on the Paris programme and is off the LA28 one, marked `[PAR]`. Everything unmarked is on both.

Aquatics (Swimming, Marathon Swimming, Diving, Water Polo, Artistic Swimming), Archery, Athletics, Badminton, Baseball `[LA28]`, Softball `[LA28]`, Basketball, 3x3 Basketball, Boxing, Breakdancing `[PAR]`, Canoe Sprint, Canoe Slalom, Cricket `[LA28]`, BMX Freestyle, BMX Racing, Road Cycling, Track Cycling, Mountain Bike, Equestrian Dressage, Equestrian Eventing, Equestrian Jumping, Fencing, Flag Football `[LA28]`, Football, Golf, Artistic Gymnastics, Rhythmic Gymnastics, Trampoline Gymnastics, Handball, Field Hockey, Judo, Lacrosse `[LA28]`, Modern Pentathlon, Rowing, Coastal Rowing `[LA28]`, Rugby Sevens, Sailing, Shooting, Skateboarding, Sport Climbing, Squash `[LA28]`, Surfing, Table Tennis, Taekwondo, Tennis, Triathlon, Beach Volleyball, Volleyball, Weightlifting, Greco-Roman Wrestling, Freestyle Wrestling.

### Winter Olympic sports (Milano Cortina 2026 programme)

Alpine Skiing, Biathlon, Bobsleigh, Cross-Country Skiing, Curling, Figure Skating, Freestyle Skiing, Ice Hockey, Luge, Nordic Combined, Short Track Speed Skating, Skeleton, Ski Jumping, Ski Mountaineering, Snowboard, Speed Skating.

### Region-popular non-Olympic sports

| Region | Sports |
| --- | --- |
| **France (PAR)** | Pétanque, Pelote Basque, Savate (French boxing), Parkour |
| **Germany (BER)** | Faustball (German fistball, traditional outdoor team sport), Schwingen (Swiss-Alemannic wrestling, also strong in southern DE), Kegeln (German nine-pin bowling, indoor variant) |
| **Italy (ROM)** | Bocce (Italian outdoor traditional sport, analog of Pétanque), Pallapugno (Italian handball-with-a-glove, played in Piedmont and Liguria; genuinely non-Olympic, unlike volleyball in either form — both indoor and beach are already seeded from the Olympic list), Calcio Storico Fiorentino (historical Florentine football, niche but iconic) |
| **United States (LA)** | American Football, MMA, Pickleball, Spikeball, Disc Golf |
| **India (BOM)** | Kabaddi, Kho-Kho, Mallakhamba, Kushti (Indian wrestling) |
| **Pan-Asian / shared** | Sumo, Kendo, Karate, Krav Maga, Muay Thai, Brazilian Jiu-Jitsu, Capoeira |
| **Cross-cutting combat (multi-region heritage)** | Sambo (FIAS holds **permanent IOC recognition, granted at the 138th IOC Session, 20 July 2021** — provisional recognition dated 2018; note that recognition of a federation is not inclusion in the Olympic programme, and sambo is not an Olympic sport; popular across CIS diaspora, EU, Brazil, Mongolia — listed here as cross-cutting rather than single-region) |

> **No sport appears in more than one section.** Five entries used to: `cricket` and `field_hockey` sat in both the Olympic list and India's regional list; `powerlifting` and `crossfit` sat in both the US regional list and the fitness modalities below; `olympic_weightlifting` duplicated the Olympic `weightlifting`. Each is now seeded exactly once, in the section that owns it — cricket and field hockey are Olympic (both are on the LA28 programme, and their regional popularity is a property of the sport, not a second sport); powerlifting and CrossFit are cross-cutting modalities that happen to be popular in the US, not US sports.
>
> This is not tidiness. The seed migration upserts on `code`, so a duplicated code meant the **second row silently overwrote the first** — cricket would have taken its `olympic_status` from the India row, powerlifting its `family` from the fitness row, and, worst, `medical_attention_tier` from whichever row happened to come last. That column routes the Safety Reviewer ([ADR-0028](0028-multi-agent-role-decomposition.md)); a Tier-3 sport silently demoted to Tier-1 stops requiring clearance review.

### Cross-cutting fitness modalities (not single-sport disciplines)

CrossFit, HIIT, Functional Training, Strength & Conditioning, Powerlifting, Bodybuilding, Calisthenics, Yoga (Hatha / Vinyasa / Ashtanga / Yin / Power / Hot), Pilates (Mat / Reformer), Spinning / Indoor Cycling, Zumba, Dance Fitness, Aerobics, Step, Stretching / Mobility, Aqua Aerobics, Aqua Cycling, TRX / Suspension Training, Kettlebell, Barre, Boxing Fitness, Group Cardio.

### Catalog data model

```sql
CREATE TABLE sport (
    id              UUID PRIMARY KEY,                -- UUIDv7 per ADR-0020
    code            TEXT NOT NULL UNIQUE,            -- 'tennis', 'olympic_weightlifting', 'crossfit'
    name_i18n       JSONB NOT NULL,                  -- {'en': 'Tennis', 'fr': 'Tennis', 'de': 'Tennis', 'it': 'Tennis', 'hi': 'टेनिस', 'ru': 'Теннис'}
    family          TEXT NOT NULL,                   -- closed enum, see below
    olympic_status  TEXT NOT NULL,                   -- 'summer' | 'winter' | 'former' | 'non_olympic'
    governing_body  TEXT,                            -- 'IOC', 'FIBA', 'ITF', etc., free text but vetted
    requires_equipment BOOLEAN NOT NULL DEFAULT true,
    indoor_outdoor  TEXT NOT NULL,                   -- 'indoor' | 'outdoor' | 'either'
    individual_team TEXT NOT NULL,                   -- 'individual' | 'team' | 'either'
    physical_intensity SMALLINT NOT NULL,            -- 1 (low) - 5 (extreme); used by safety routing
    medical_attention_tier SMALLINT NOT NULL,        -- 1-3, see Safety section
    active          BOOLEAN NOT NULL DEFAULT true,
    external_source TEXT,                            -- ADR-0010 import trail
    external_id     TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (external_source, external_id)
);
CREATE INDEX ON sport (family) WHERE active = true;
CREATE INDEX ON sport (olympic_status) WHERE active = true;
```

`Service` ([ADR-0009](0009-pricing-model.md), DESIGN.md) gains a foreign key to `sport`:

```sql
ALTER TABLE service
    ADD COLUMN sport_id UUID REFERENCES sport (id),
    ADD COLUMN format_code TEXT NOT NULL;            -- 'group', 'personal', 'mini_group' — see ADR-0062
```

A `Service` is "tennis lesson, group format" — the combination of (sport, format) describes what's actually offered. Pricing remains per-`(Service, Location)` per [ADR-0009](0009-pricing-model.md).

### Sport `family` (closed enum)

Bounded vocabulary so AI routing and analytics can reason about sport classes:

`team_ball`, `racket`, `combat`, `aquatic`, `gymnastic`, `track_field`, `weight_strength`, `endurance`, `cycling`, `equestrian`, `winter_snow`, `winter_ice`, `precision_shooting`, `mind_strategy`, `dance_fitness`, `functional_fitness`, `mind_body` (yoga / Pilates / barre), `extreme_action` (skateboarding / climbing / surfing / parkour), `motorsport_adjacent` (BMX, sailing), `traditional_regional`.

Adding a family requires an ADR amendment so the vocabulary stays meaningful.

### `physical_intensity` and `medical_attention_tier`: drives Safety routing

Two columns drive AI Safety Agent ([ADR-0028](0028-multi-agent-role-decomposition.md)) and Debate Graph ([ADR-0054](0054-multi-agent-debate.md)) behaviour:

- **`physical_intensity` (1-5)** — what cardio and strength stress this sport places on a body. 1 = chess / archery / curling. 3 = tennis / swimming / yoga (vigorous). 5 = combat sports / Olympic weightlifting / triathlon / marathon training.
- **`medical_attention_tier` (1-3)** — how strict our pre-class screening should be:
  - **Tier 1**: low-risk; standard waiver (chess, mind-body yoga at gentle level, walking).
  - **Tier 2**: moderate-risk; questions about cardiovascular history, pregnancy, recent surgery (most strength training, racket sports, group fitness, swimming).
  - **Tier 3**: high-risk; explicit medical clearance recommended; AI assistant routes to *human handoff* on contraindication questions, never offers an autonomous answer (combat sports, Olympic weightlifting, ultra-endurance training, ice hockey, equestrian).

This lookup is the cleanest place to put the "is this question safety-critical?" classifier. The Safety Reviewer ([ADR-0028](0028-multi-agent-role-decomposition.md)) consults `medical_attention_tier` of the sport-context and routes Tier-3 contraindication queries through the Debate Graph by default.

### Locale rollout

The `name_i18n` JSONB carries the five primary locales — English, French, German, Italian, Hindi — plus Russian for the diaspora across all locations, for every sport at launch. New locales added without schema change ([ADR-0013](0013-i18n-via-jsonb.md) discipline). Some sports have non-translated names (loanwords): CrossFit / Pilates / Krav Maga / Muay Thai stay in Latin script across locales — the JSONB row carries the same string in every locale slot, that's fine.

### Catalog seeding

`alembic/versions/NNNN_seed_sport_catalog.py` carries the initial seed — the lists above as one INSERT per sport, **120 rows** (55 summer Olympic + 16 winter Olympic + 27 region-popular + 22 fitness modalities). The migration is idempotent ([ADR-0007](0007-migration-safety-policy.md)) — `INSERT ... ON CONFLICT (code) DO UPDATE SET name_i18n = EXCLUDED.name_i18n, ...` so reruns refresh translations without breaking foreign keys.

**The seed asserts code-uniqueness before it inserts anything:**

```python
codes = [row["code"] for row in SPORT_SEED]
dupes = [c for c, n in Counter(codes).items() if n > 1]
if dupes:
    raise ValueError(f"duplicate sport codes in seed: {sorted(dupes)}")
```

The assertion runs at module import, so a duplicate fails the migration — and therefore CI — instead of being absorbed by `ON CONFLICT ... DO UPDATE`. Without it, the upsert that makes reruns safe is exactly what makes a duplicate invisible: the second row wins, no error, and the loss shows up months later as a sport with the wrong `medical_attention_tier`. Idempotency and duplicate-detection are not the same property, and the clause that buys the first destroys the second unless the check is explicit.

### Adding a new sport

1. PR adds a row to the seed migration (or, post-launch, to a Migration that adds new sports without rewriting the original).
2. PR includes locale translations for at least `en` + the locale where the sport is requested by an operator. Missing translations CI-block.
3. PR sets `family`, `physical_intensity`, `medical_attention_tier` — reviewer cross-checks against sibling sports for consistency.
4. PR notes the *operator request* triggering the addition (a gym onboarding requested it, or analytics shows users searching for it). No speculative additions.

### What the catalog is NOT

- **Not a list of *services* offered.** A facility might offer "Group Tennis Lesson — Beginners" and "Personal Tennis Lesson — Advanced" — those are `Service` rows with `sport_id = tennis`. The catalog of sports is the controlled vocabulary; services compose against it.
- **Not a list of *trainers' specialisations*.** A trainer's specialisations are linked via `TrainerSport` junction (separate small table, mirrors `TrainerService`).
- **Not a list of equipment.** Equipment / courts / lanes belong to the facility's resource model ([ADR-0067](0067-equipment-and-resource-booking.md)).

### Observability

- `sport_catalog_size_total{olympic_status, family}` — gauge; tracks growth over time.
- `service_catalog_by_sport_total{sport_code, location_id}` — gauge; surfaces which sports are actually being operationalised by which gyms.
- `safety_routing_by_tier_total{medical_attention_tier}` — counter; the Tier-3 line is the one that needs eyes.

## Consequences

**Easier:**
- New gym onboarding ("we run Krav Maga and Brazilian Jiu-Jitsu") just maps to existing catalog entries — no schema change.
- AI Safety routing has a clean structural input (`medical_attention_tier`), not prose-based heuristics.
- Analytics can group meaningfully: "are our Tier-3 sports growing?" "Olympic versus non-Olympic mix per region?"
- Catalog import ([ADR-0010](0010-external-id-catalog-import.md)) has a stable controlled vocabulary to map onto.

**Harder:**
- Initial seed is large (~120 sports across all sources). Worth the time at design — saves drift later.
- `family` and `medical_attention_tier` need editorial discipline. A bad assignment leaks into Safety routing.
- Locale coverage at launch is non-trivial: 4 locales × ~120 sports = ~480 translation strings. Handled by a one-time translation pass + missing-translation CI check.

## Alternatives considered

### Pick the top 30 popular sports and grow on demand

Faster to launch. Creates the exact drift this ADR is trying to prevent. Each operator-driven addition becomes a one-off PR with no consistency guarantees. **Rejected.**

### Free-text sport name on `Service`

No catalog table — gym admin types "Tennis lesson" or "Tenis Lesson" or "Tnnis" and the system stores whatever they typed. Search and analytics break instantly; Safety routing impossible. **Rejected with prejudice.**

### Use IOC's sport taxonomy verbatim

The IOC programme is the *Olympic* lens; it omits CrossFit, MMA, regional combat sports, and most fitness modalities — exactly the categories urban gyms run most. We use the IOC programme as the seed for olympic-status flagging, not as the catalog itself. **Rejected as the sole source.**

### Per-region catalogs

Each operating region has its own sport list. Tempting (Bocce only in Italy, Faustball only in Germany, Kabaddi only in India, Pétanque only in France). Rejected because mobile customers travel — an Indian traveller in Paris should be able to find Taekwondo, an American visiting Berlin should be able to find Pickleball. The catalog is global; *which sports a specific Location offers* is the per-region filter via `Service` rows.

### Group equipment booking under sport

Tennis-court booking IS sport (tennis), so why a separate equipment ADR? Because equipment booking has a different temporal model (resource availability, often shared by multiple service offerings, scoped by physical asset id), distinct from class scheduling. Kept separate per [ADR-0067](0067-equipment-and-resource-booking.md).
