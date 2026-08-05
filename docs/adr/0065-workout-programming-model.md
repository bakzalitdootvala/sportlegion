# 0065. Workout programming model: exercises, sets, RPE, periodisation

- **Status:** Proposed
- **Date:** 2026-04-25
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-25 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

A booking is "the user reserves Maria's tennis lesson at 18:00." A *workout program* is what happens inside that booking: the trainer's plan for what the user actually does — exercises, sets, reps, weights, rest, RPE. In strength training and structured sport, this is the bulk of the value. Without modelling it:

- Trainers track plans in WhatsApp / Excel / paper. Continuity dies between sessions.
- Progressive overload (the core training-effect mechanism) becomes invisible to the system.
- AI can't help: it doesn't know "user has been benching 80kg×5 for three weeks, time to push" unless the data exists.
- Wearables data ([ADR-0064](0064-wearables-integration.md)) hangs in isolation — there's no programmatic intent to compare against.

This is genuinely new territory for the codebase: a structured, programmatic data model with relational complexity *and* analytical query patterns. The design draws from established workout-tracking app schemas (Setgraph, Hevy, Strong) plus periodisation conventions from strength-and-conditioning literature.

## Decision

### Three-layer model

```
ExerciseLibrary (catalog of exercises)
        │
ProgramTemplate ─── ProgramTemplateBlock ─── ProgramTemplateExercise
        │
UserProgram (user's assigned plan)  ─── ScheduledSession ─── SessionExercise ─── SessionSet
```

Same shape as workout-tracker industry standard but adapted to our booking-centred system: a `ScheduledSession` may or may not be linked to a `Booking`, depending on whether it's a coach-supervised (booked) or self-led (recorded) session.

### `exercise` — controlled exercise library

Same shape as `sport` ([ADR-0061](0061-sport-catalog.md)): a controlled vocabulary, not free text. Trainers pick from the library; new entries require admin review.

```sql
CREATE TABLE exercise (
    id                  UUID PRIMARY KEY,                -- UUIDv7
    code                TEXT NOT NULL UNIQUE,            -- 'back_squat', 'pullup_strict', 'tennis_serve_drill'
    name_i18n           JSONB NOT NULL,
    description_i18n    JSONB NOT NULL,
    sport_id            UUID REFERENCES sport (id),      -- NULL for generic strength/cardio movements
    family              TEXT NOT NULL,                   -- closed enum: 'compound_lift', 'isolation', 'cardio_endurance', 'cardio_intervals', 'mobility', 'plyometric', 'sport_drill', 'machine', 'bodyweight'
    primary_muscle      TEXT,                            -- 'quads', 'pecs', 'lats' — closed enum
    secondary_muscles   TEXT[],
    equipment_required  TEXT[],                          -- 'barbell', 'rack', 'bench', 'tennis_court' — references resource catalog (ADR-0067)
    intensity_default   SMALLINT NOT NULL,               -- 1-5 baseline; per-set RPE overrides
    metric_kind         TEXT NOT NULL,                   -- 'reps_weight' | 'reps_only' | 'time' | 'distance' | 'time_distance' | 'tempo'
    video_url           TEXT,                            -- demo video; admin-curated, brand-approved
    contraindications_i18n JSONB,                        -- 'avoid if lower-back issues' — per ADR-0028 safety routing
    medical_attention_tier SMALLINT NOT NULL DEFAULT 1,  -- mirrors ADR-0061 sport tier; 3 = certain barbell movements, plyometrics
    active              BOOLEAN NOT NULL DEFAULT true,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ON exercise (family);
CREATE INDEX ON exercise (sport_id);
```

Why `metric_kind`:
- `reps_weight` — strength: sets × reps × weight (e.g. 4×6 @ 80kg).
- `reps_only` — bodyweight: sets × reps (e.g. 3×10 pullups).
- `time` — duration only (e.g. 60s plank).
- `distance` — distance only (e.g. 5km run).
- `time_distance` — both, for pace/intensity (e.g. 5km in 25:00).
- `tempo` — for tempo-prescribed lifts (eccentric-pause-concentric-pause notation, e.g. "3-1-1-0").

A `SessionSet` row's required columns depend on `metric_kind` — validated at write time with a per-kind CHECK constraint.

### `program_template` — coach-curated programs

A program template is a reusable plan a trainer can assign. "12-Week Beginner Powerlifting", "8-Week Marathon Build", "6-Week BJJ Comp Prep".

```sql
CREATE TABLE program_template (
    id              UUID PRIMARY KEY,                -- UUIDv7
    name_i18n       JSONB NOT NULL,
    description_i18n JSONB NOT NULL,
    author_user_id  UUID NOT NULL REFERENCES users (id),  -- the coach who built it
    sport_id        UUID REFERENCES sport (id),
    duration_weeks  SMALLINT NOT NULL,
    sessions_per_week SMALLINT NOT NULL,
    skill_level     TEXT NOT NULL,                   -- 'beginner' | 'intermediate' | 'advanced' | 'elite'
    goal            TEXT,                            -- 'strength' | 'hypertrophy' | 'endurance' | 'fat_loss' | 'sport_specific' | 'rehab' | 'general'
    visibility      TEXT NOT NULL,                   -- 'private' (coach only) | 'location' | 'network'
    location_id     UUID REFERENCES location (id),
    active          BOOLEAN NOT NULL DEFAULT true,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE program_template_block (
    id                  UUID PRIMARY KEY,
    program_template_id UUID NOT NULL REFERENCES program_template (id) ON DELETE CASCADE,
    week_index          SMALLINT NOT NULL,           -- 1-based week position
    day_index           SMALLINT NOT NULL,           -- 1-based day-of-week
    title_i18n          JSONB,                       -- 'Lower Body Strength' / 'Active Recovery'
    notes_i18n          JSONB,
    UNIQUE (program_template_id, week_index, day_index)
);

CREATE TABLE program_template_exercise (
    id                          UUID PRIMARY KEY,
    program_template_block_id   UUID NOT NULL REFERENCES program_template_block (id) ON DELETE CASCADE,
    exercise_id                 UUID NOT NULL REFERENCES exercise (id),
    order_index                 SMALLINT NOT NULL,
    prescribed_sets             SMALLINT NOT NULL,
    prescribed_reps_low         SMALLINT,
    prescribed_reps_high        SMALLINT,            -- range, e.g. 6-8
    prescribed_weight_pct_1rm   NUMERIC(4,2),        -- percent of 1RM, for percentage-based programs
    prescribed_weight_kg        NUMERIC(6,2),        -- absolute, for fixed-load
    prescribed_rpe              NUMERIC(3,1),        -- target RPE per set
    prescribed_rest_seconds     INT,
    prescribed_tempo            TEXT,                -- '3-1-1-0' notation
    prescribed_duration_seconds INT,
    prescribed_distance_metres  NUMERIC(10,2),
    notes_i18n                  JSONB,
    UNIQUE (program_template_block_id, order_index)
);
```

A program template is *prescription* — what the coach intends. Some fields can be NULL (e.g. weight_kg when prescribing %1RM; or reps when prescribing time). The combination is validated against `exercise.metric_kind`.

### `user_program` — the user's assigned plan

A user runs a program with concrete dates:

```sql
CREATE TABLE user_program (
    id                       UUID PRIMARY KEY,                -- UUIDv7
    user_id                  UUID NOT NULL REFERENCES users (id),
    program_template_id      UUID NOT NULL REFERENCES program_template (id),
    assigned_by_user_id      UUID NOT NULL REFERENCES users (id),
    started_on               DATE NOT NULL,
    expected_end_on          DATE NOT NULL,
    actual_end_on            DATE,                            -- when completed or abandoned
    status                   TEXT NOT NULL,                   -- 'active' | 'completed' | 'paused' | 'abandoned'
    pause_count              SMALLINT NOT NULL DEFAULT 0,
    notes                    TEXT,
    created_at               TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ON user_program (user_id, status);
```

### `scheduled_session` — concrete planned session

Each block in the template materialises into one `scheduled_session` per assigned user:

```sql
CREATE TABLE scheduled_session (
    id                          UUID PRIMARY KEY,                -- UUIDv7
    user_program_id             UUID NOT NULL REFERENCES user_program (id) ON DELETE CASCADE,
    program_template_block_id   UUID NOT NULL REFERENCES program_template_block (id),
    booking_id                  UUID REFERENCES booking (id),    -- NULL for self-led / unsupervised
    scheduled_for               DATE NOT NULL,
    completed_at                TIMESTAMPTZ,
    perceived_effort            SMALLINT,                        -- post-session RPE 1-10
    perceived_quality           SMALLINT,                        -- 1-5; "how good did this feel?"
    notes                       TEXT,
    skipped_reason              TEXT,                            -- 'illness' | 'low_recovery' | 'travel' | 'unmotivated' | 'time'
    created_at                  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ON scheduled_session (user_program_id, scheduled_for);
CREATE INDEX ON scheduled_session (booking_id) WHERE booking_id IS NOT NULL;
```

`booking_id` may be NULL for *self-led* sessions (user follows the program at home). Linking is the join from "I booked Maria at 18:00" to "this booking is part of your 8-week plan."

### `session_exercise` and `session_set` — actual performance

```sql
CREATE TABLE session_exercise (
    id                          UUID PRIMARY KEY,
    scheduled_session_id        UUID NOT NULL REFERENCES scheduled_session (id) ON DELETE CASCADE,
    program_template_exercise_id UUID REFERENCES program_template_exercise (id),  -- NULL for swap-ins
    exercise_id                 UUID NOT NULL REFERENCES exercise (id),
    order_index                 SMALLINT NOT NULL,
    notes                       TEXT,
    UNIQUE (scheduled_session_id, order_index)
);

CREATE TABLE session_set (
    id                  UUID PRIMARY KEY,
    session_exercise_id UUID NOT NULL REFERENCES session_exercise (id) ON DELETE CASCADE,
    set_index           SMALLINT NOT NULL,                       -- 1-based
    is_warmup           BOOLEAN NOT NULL DEFAULT false,
    reps                SMALLINT,
    weight_kg           NUMERIC(6,2),
    duration_seconds    INT,
    distance_metres     NUMERIC(10,2),
    rpe                 NUMERIC(3,1),                            -- 1.0 - 10.0
    rir                 SMALLINT,                                -- reps in reserve, alternative to RPE
    tempo_actual        TEXT,
    rest_seconds        INT,
    bar_speed_mps       NUMERIC(4,2),                            -- velocity-based training; from VBT devices
    completed_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    notes               TEXT,
    UNIQUE (session_exercise_id, set_index)
);
CREATE INDEX ON session_set (session_exercise_id, set_index);
```

The `metric_kind` of the parent `exercise` determines which columns are required (CHECK constraint per kind).

### Source-of-truth split

Two distinct write surfaces:

- **Trainer/coach app** writes `program_template`, `program_template_block`, `program_template_exercise` (template authoring) and updates `scheduled_session` / `session_set` during a session ("logging the workout for the client").
- **User self-led app** writes `session_exercise` + `session_set` directly, marking sessions complete.

Both end up in the same shape — analytics doesn't care which surface created the row.

### Wearables data integration

[ADR-0064](0064-wearables-integration.md) wearable activities link to scheduled_sessions when context matches:

```sql
ALTER TABLE wearable_activity
    ADD COLUMN matched_scheduled_session_id UUID REFERENCES scheduled_session (id);
```

Matching heuristic (run by a periodic job):
- Same `user_id`.
- `wearable_activity.started_at` within ±15 minutes of `scheduled_session.completed_at` or the linked `booking.start_at`.
- `sport_code` matches or both NULL.
- Exact match on duration within 20%.

Manual override available — user / trainer can re-link in the app.

### Computed metrics (materialised)

Several derived metrics live in materialised views or scheduled aggregates, refreshed daily:

- **Estimated 1RM per exercise per user**, using Epley formula on top sets: `1RM ≈ weight × (1 + reps/30)`. Drives `prescribed_weight_pct_1rm` mapping when a program prescribes percentages.
- **Training load (7-day, 28-day rolling)**, summed RPE × duration. Drives "are you over-/under-training?" signals.
- **Volume per muscle group per week**, from `exercise.primary_muscle` / `exercise.secondary_muscles` × sets × reps × weight.

Materialised view refresh is a scheduled job; not a per-write trigger.

### AI integration

Read-only tools per [ADR-0026](0026-tool-calling-scope-and-injection-defense.md):

```python
get_user_active_program(user_id) -> UserProgramSummary | None
get_user_recent_sessions(user_id, days=14) -> list[SessionSummary]
get_user_pr(user_id, exercise_code) -> PersonalRecord | None
get_user_training_load(user_id) -> TrainingLoad
get_program_template(template_code) -> ProgramTemplateSummary
```

Use cases:

- **Adaptive scheduling**: "user's recovery is 35/100 and they've done 4 high-RPE sessions this week — recommend a deload or skip."
- **Progress narrative**: "You've added 12kg to your back-squat top set over 8 weeks — here's what's next in the program."
- **Form-cue suggestions** (combined with vision per [ADR-0060](0060-multimodal-ai-capabilities.md)): "Your last squat session showed reduced depth on set 4 — maybe try lighter or longer rest."

Never write — write-back goes through `ai_drafts` per [ADR-0053](0053-ai-integration-patterns.md). AI may *propose* a new program template or session adjustment; trainer/admin approves before it persists.

### Skills

- `analyse_training_load` (new) — answer "am I doing too much?" with structured output.
- `suggest_program` (new) — based on goal, history, recovery: recommend a `program_template`.
- `summarise_progress` (new) — "tell me about my last 4 weeks."

### Coach UX considerations (for admin app, [ADR-0044](0044-admin-panel-sqladmin-mvp.md) Phase B)

Coaches need:
- Program-template builder (drag-drop blocks, paste from previous program).
- Per-client program assignment with start-date scheduling.
- Session-side logging: list scheduled exercises, log sets fast (the bulk of UX work).
- Bulk "today's clients" view with one-tap session-complete.

Implementation lives in the custom web-admin (Phase B, [ADR-0044](0044-admin-panel-sqladmin-mvp.md)); SQLAdmin Phase A surfaces basic CRUD only — too clunky for trainer-side daily use.

### Analytics boundary

Per [ADR-0035](0035-analytics-boundary-cdc.md), workout-programming tables enter the warehouse via Debezium. PII boundary applies (user_id pseudonymised). Workout aggregates power product analytics: average sets per session, popular templates, completion rates.

### Observability

- `program_assigned_total{template_code, location_id}` — counter.
- `program_completion_ratio{template_code}` — gauge of `completed / assigned`.
- `session_completion_total{outcome}` — counter; outcome ∈ `{completed, skipped, abandoned}`.
- `session_set_log_latency_seconds` — histogram (UX-critical: how fast can a coach log a set?).
- `pr_event_total{exercise_code, location_id}` — counter; PRs are celebration moments worth tracking.

## Consequences

**Easier:**
- The system *knows* what users actually do — not just what they booked.
- Progressive overload becomes data-driven, AI-augmentable.
- Trainer continuity across sessions; no more "what were we doing last week?"
- Analytics gain a first-class object (workout sessions) for product decisions.

**Harder:**
- Schema is non-trivial: 8 new tables, careful constraints. Migrations grow accordingly.
- Coach-side UX (logging sets in real time) is the make-or-break — bad UX kills adoption regardless of data model. Implementation in custom web-admin, not SQLAdmin.
- Self-led data quality (user honesty) is a known issue with all workout-tracking apps. Wearable cross-check ([ADR-0064](0064-wearables-integration.md) `matched_scheduled_session_id`) helps but doesn't eliminate.
- 1RM and training-load formulas are imperfect — documented as estimates, not authoritative.

## Alternatives considered

### Free-text "session notes" field on Booking

Zero schema work. No analysis possible. No progressive overload. Loses the entire point. **Rejected.**

### Use a third-party programming SDK / library (TrainHeroic-style API)

Saves modelling cost. Adds vendor lock + per-user pricing + data flowing through their infrastructure. Inconsistent with self-hosted stance. **Rejected.**

### One mega-table for "all activity" (exercise + cardio + sport drills)

Tempting flat shape. Loses kind-specific validation (a tempo-prescribed lift is structurally different from a 5km run). **Rejected** in favour of the kind-discriminator on `exercise.metric_kind`.

### Skip program templates; just log sessions ad-hoc

Cheaper; loses the most valuable trainer feature (reusable program assignment). Templates are how serious coaching apps differentiate. **Rejected.**

### Defer to mobile-app phase

Fair concern — workout logging is intensely UX-bound and a mobile app is the natural fit. Counter-argument: trainers in gyms use tablets, not phones, and a desktop/tablet web UX serves them well. The data model is web-deliverable; the mobile app, when it ships, slots into the same schema. **Rejected** as a deferral-of-the-data-model; UX delivery is a separate question.

### Use Anthropic's "skill" patterns for programming logic

Misuse of skill abstraction. Skills compose tool calls; programming-data-model is a *data* concern, not an AI orchestration concern. Skills *consume* this model via tools, they don't replace it. **Rejected.**
