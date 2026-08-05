# Lifecycle communication map

**Language:** English · [Русский](lifecycle-map.ru.md)

## Phases and triggers

### 1. Pre-signup (acquisition)

| Touchpoint | Trigger | Channel(s) | Goal |
|---|---|---|---|
| Landing page visit | Organic SEO / paid ad click | Web | First-impression positioning |
| Pricing page view | Click-through from CTA | Web | Self-serve plan understanding |
| Demo request | Form submit | Email + sales follow-up | High-intent operator booking |
| Newsletter sign-up | Footer opt-in | Email | Long-cycle nurture |

### 2. Trial / signup

| Touchpoint | Trigger | Channel(s) | Goal |
|---|---|---|---|
| Welcome email | `tenant.provisioned.v1` | Email | Confirm + first-step guidance |
| Onboarding step 1 reminder | T+24h, no progress | Email + push | Activation drive |
| DLT registration nudge (IN) | T+48h, IN tenant, no DLT done | WhatsApp + email | Critical IN-specific blocker |
| Setup completion congrats | Onboarding wizard complete | Email + push | Positive reinforcement |
| First member invited | First member added | Email | Encouragement to scale invites |
| Trial expiry warning | T-3d before trial end | Email + in-app + WhatsApp (IN) | Reduce non-conversion churn |
| Trial ended → paid | Auto-conversion event | Email | Receipt + thank-you |
| Trial ended → cancelled | Trial expiry no convert | Email | Win-back attempt + feedback ask |

### 3. Activation (post-conversion)

| Touchpoint | Trigger | Channel(s) | Goal |
|---|---|---|---|
| First booking nudge | T+3d, no booking yet | Email + push | Activation milestone |
| First booking celebration | `booking.completed.v1` first time | Push + email | Positive feedback |
| Member-import help | T+7d, <5 members | Email | Scale assist |
| Feature discovery: AI assistant | T+10d | Email + in-app tour | Cross-sell adoption |
| Feature discovery: marketing campaigns | T+14d | Email | Marketing module adoption |

### 4. Engagement (active operator)

| Touchpoint | Trigger | Channel(s) | Goal |
|---|---|---|---|
| Weekly metrics digest | Mon 09:00 local time | Email | Habit formation; surface value |
| New feature announcement | Product release | Email + in-app | Adoption |
| Operator success story | Quarterly | Email | Inspire usage pattern emulation |
| Member-engagement insights | When churn signal detected for operator's members | In-app + email | Action prompt |

### 5. Reactivation (declining engagement)

| Touchpoint | Trigger | Channel(s) | Goal |
|---|---|---|---|
| Activity-drop signal | Operator's member-count active drops 20% week-over-week | Email | Awareness + suggested actions |
| Feature-not-used reminder | Key feature (campaigns / AI / analytics) unused 30d+ | Email + in-app | Re-engagement |
| 14-day inactivity (operator) | Operator no platform login 14d | Email + push | Concern + assist |

### 6. Retention / renewal

| Touchpoint | Trigger | Channel(s) | Goal |
|---|---|---|---|
| Annual renewal heads-up | T-30d before annual renewal | Email | Transparency; allow opt-out without surprise |
| Renewal confirmed | `subscription.renewed.v1` | Email | Receipt + thank-you |
| Anniversary celebration | 12 months on platform | Email + in-app | Loyalty signal |
| Plan upgrade suggestion | Active members near tier ceiling | Email + in-app | Expansion revenue |

### 7. Cancellation / win-back

| Touchpoint | Trigger | Channel(s) | Goal |
|---|---|---|---|
| Cancellation form | User-initiated | Web + email confirm | Feedback collection (mandatory exit survey) |
| Pause-not-cancel offer | Cancellation in form, before submit | In-app modal | Save attempt via [ADR-0106](../adr/0106-membership-freeze-pause.md) pause |
| Win-back at 30d | T+30d after cancellation | Email + offer | Re-engagement |
| Win-back at 90d | T+90d after cancellation | Email + bigger offer | Last chance |
| Cold (after 90d failed win-back) | T+90d | None | Stop contact; mark as cold |

## End-member-side lifecycle (delivered through operator's branding)

End members live in operator's brand space. The platform provides infrastructure for operators to run their own member lifecycles. Common operator templates the platform pre-builds:

- **Member welcome** on signup
- **First booking confirmation**
- **Class reminder** 1h before
- **Post-class thank-you** with rating ask
- **Membership renewal** 7d before
- **Inactivity nudge** 14d, 30d
- **Birthday wish** (if DOB collected per [ADR-0097](../adr/0097-universal-18-plus-age-gate.md))
- **Re-engagement** 60d inactive
- **Win-back** 90d inactive

These templates are starting points; operators customise per their brand.

## Channel selection in lifecycle

Per [channel-matrix.md](channel-matrix.md):

- US/EU activation/engagement: email-led, push-supported
- IN activation/engagement: WhatsApp-led, push/SMS-supported
- All regions transactional: push primary → SMS/WhatsApp/voice fallback per [ADR-0096](../adr/0096-push-notification-fallback.md)

## Frequency capping in lifecycle

- Operator-side marketing class: max 3 (US/EU) / 4 (IN) per week
- Member-side: per-operator-configured frequency cap
- Critical/transactional: uncapped (booking confirmations always go through)
- Quiet hours per [ADR-0104](../adr/0104-timezone-handling-invariant.md): 22:00-08:00 user-local time, marketing-class deferred

## Automation rules format

Lifecycle rules in `sportlegion_marketing` are declarative YAML per [ADR-0107](../adr/0107-marketing-service-bounded-context.md):

```yaml
rule: trial_expiry_warning
trigger:
  event: subscription.trial_end_approaching
  offset_days: -3
target_audience:
  segment: trial_active
campaign:
  template: trial_expiry_warning_v1
  channels:
    - email
    - push
    - whatsapp_utility  # IN-tenant operators
  cadence: parallel_send
limits:
  max_per_user_per_30_days: 1
```

Rules versioned, tested via dry-run before activation.

## See also

- [README.md](README.md) — overall marketing strategy
- [channel-matrix.md](channel-matrix.md) — per-region channel detail
- [ADR-0096: Push notification fallback](../adr/0096-push-notification-fallback.md)
- [ADR-0104: Timezone handling](../adr/0104-timezone-handling-invariant.md)
- [ADR-0106: Membership freeze/pause](../adr/0106-membership-freeze-pause.md)
- [ADR-0107: Marketing service bounded context](../adr/0107-marketing-service-bounded-context.md)
