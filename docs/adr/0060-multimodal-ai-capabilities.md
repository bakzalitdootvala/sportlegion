# 0060. Multimodal AI capabilities — voice transcription, vision input, image generation deferred

- **Status:** Proposed
- **Date:** 2026-04-24
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-24 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

Users on messenger platforms send voice notes, photos, and occasionally short videos. Treating "AI assistant" as text-only leaves user-experience value on the table that's already paid for — we have an OpenAI key, the providers in our routing matrix ([ADR-0024](0024-multi-provider-chat-model-router.md)) all support vision (GPT-5.6 Sol / Terra, Claude Sonnet 5 / Opus 5, Gemini 3.1 Pro), and audio transcription via OpenAI is commodity-priced.

Three capabilities, three different decisions:

1. **Voice transcription (input)** — Telegram voice notes, WhatsApp Business voice, Messenger audio. Strong UX win, low risk, narrow security surface.
2. **Vision (input)** — "оцени мою форму в squat'е по этому видео" / "что я сейчас делаю на этом фото?" Strong UX win, moderate risk (PII in faces, biometric considerations), well-understood pattern.
3. **Image generation (output)** — "сгенерируй preview этого упражнения с моей фигурой." Useful in principle, but laden: IP, brand approval, cost, safety (Image Moderation API + provider safety filters), expectations management ("the AI promised this exercise would look like that").

This ADR commits to **voice transcription + Vision input** for launch and **defers image generation** with explicit reopen criteria.

## Decision

### 1. Voice transcription — IN scope

#### Provider and model

- **Primary**: OpenAI **GPT-Transcribe** (released 2026-07-28; $0.0045/min, 25% cheaper than `whisper-1` and `gpt-4o-transcribe` at $0.006/min, and materially more accurate — word error rate 19.27% against `whisper-1`'s 40.37% on Common Voice across 22 languages, which matters directly for our `hi-IN` and `ru-RU` locales). Pinned snapshot per [ADR-0049](0049-ai-model-version-pinning.md).
- **Fallback**: OpenAI `gpt-4o-mini-transcribe` ($0.003/min, the cheapest model in the lineage) — used when GPT-Transcribe returns a WER-suspect result or 5xx. `whisper-1` is deliberately *not* the fallback: it is still served and not deprecated, but it is both more expensive ($0.006/min) and materially less accurate than the model it would be backing up, which makes it the wrong direction to degrade in.
- Decision to NOT include a self-hosted Whisper instance: GPU cost + ops overhead exceeds the API cost at our volume. Revisit if monthly transcription cost passes $200/mo or compliance requires on-prem audio handling.

#### Pipeline

```
inbound voice (Telegram / WhatsApp Business / Messenger / iMessage)
  → adapter streams audio to MinIO uploads bucket (ADR-0045)
  → AsyncTask: transcribe(s3_key, locale_hint)
       → audio.duration > 60s? → reject with canned "voice messages must be under 60 seconds"
       → POST to GPT-Transcribe, language=locale_hint
       → on failure (5xx, rate limit), fallback to gpt-4o-mini-transcribe
       → on persistent failure, post canned "I couldn't transcribe; please type your message"
  → resulting text becomes the user_message slot of the standard RAG pipeline
```

- **Audio retention**: voice file in MinIO `uploads` bucket retained 30 days (transcript retention separate, governed by [ADR-0011](0011-interaction-log-vs-audit-log.md)).
- **Transcript retention**: same as text messages — 90 days in `interactions`, deletable via [ADR-0021](0021-compliance-posture.md) `DELETE /v1/me`.
- **Privacy**: voice is biometric-sensitive in some jurisdictions; we treat it conservatively. Transcripts go through the same log-sanitiser as text ([ADR-0012](0012-log-payload-sanitisation.md)).
- **Locale hint**: passed from [ADR-0057](0057-multi-messenger-ingress.md) `ConversationEvent.locale_hint`. GPT-Transcribe's auto-detect is the fallback.

#### Cost

- `gpt-4o-mini-transcribe` is priced ~$0.003/min input as of model launch.
- Average voice note ~25s → ~$0.001 per voice message.
- Budget: capped per user via [ADR-0033](0033-cost-model-methodology.md) — abuse circuit is "more than 100 transcriptions in a day from one user".

#### Observability

- `ai_voice_transcription_total{model, outcome, locale}` — counter.
- `ai_voice_transcription_duration_seconds{model}` — histogram (wall clock).
- `ai_voice_transcription_audio_seconds{model}` — histogram (audio duration; cost driver).
- `ai_voice_transcription_cost_usd_total{model}` — counter.

### 2. Vision (image input) — IN scope

#### Provider and model

- Multi-provider per [ADR-0024](0024-multi-provider-chat-model-router.md), with vision capability flagged per model. Primary: `gpt-5.6-sol-2026-07-09` (1.05M context) and `claude-sonnet-5` (1M context). Secondary: `gemini-3.1-pro-001` (1M context) for long-context vision tasks. `claude-opus-5` for highest-stakes form-check / safety-tier-3 vision queries.
- Routing decision factors in image presence: `intent_router` sets `requires_vision=true` when any attachment is an image; `model_router` ([ADR-0024](0024-multi-provider-chat-model-router.md)) selects a vision-capable model.

#### Use cases at launch

| Use case | Skill | Pipeline |
| --- | --- | --- |
| "Find me a service that produces this workout" | `match_service_by_image` | vision → service-catalogue retrieval → recommendation |
| "Could you check my form on this exercise?" | `recommend_trainer_by_image` | vision → trainer work-sample match (carefully scoped, see safety below) |
| "Is this a procedure you offer?" | `lookup_service` (vision-augmented variant) | vision → catalogue lookup |

Use cases explicitly **out of scope** at launch:
- Medical assessment of any kind ("is my medical condition X?"). Hard refuse, route to handoff.
- Identity verification.
- Face matching across users.

#### Pipeline

```
inbound message + image (max 4 images per message, max 4MB each)
  → adapter streams image bytes to MinIO uploads bucket (ADR-0045)
  → image moderation pass (OpenAI Image Moderation or provider-native)
       → flagged → canned response "I can't process this image"
  → vision-capable model invocation with image as content block + user query
  → DraftAnswer (ADR-0028) flows through Safety Reviewer as usual
```

#### Privacy and biometric safeguards

- We do **not** store raw face images beyond MinIO `uploads` bucket retention (30 days).
- We do **not** generate face embeddings, run face recognition, or attempt to identify individuals.
- We do **not** persist any biometric-derived feature vectors. The vision model's internal processing is the provider's responsibility per their respective DPAs.
- The first time a user attaches a face image, we surface a one-time disclosure: "your image is sent to an AI provider for one-time analysis and discarded; we do not perform face recognition." Acknowledgment recorded in `users.consent_flags`.
- A user's `DELETE /v1/me` purges all uploaded images and references.

#### Cost

Vision calls are ~2-4× a text-only call on the same model. Budget per [ADR-0033](0033-cost-model-methodology.md). Per-user image-attachment rate-limit: ≤ 20 images per day.

#### Observability

- `ai_vision_invocation_total{model, intent, outcome}` — counter.
- `ai_vision_image_size_bytes` — histogram.
- `ai_vision_moderation_blocked_total{reason}` — counter.
- `ai_vision_cost_usd_total{model}` — counter.

### 3. Image generation — DEFERRED

We deliberately do not enable image generation at launch. Reopen criteria below. The deferred posture is documented here so a contributor doesn't add image generation as an "obvious next step" without re-engaging the trade-offs.

#### Why deferred, specifically

- **IP / brand consistency**: a generated "workout preview" is implicitly a marketing asset; the brand-and-marketing function will rightfully insist that user-facing imagery match approved style guides. AI-generated imagery does not.
- **Promise / liability**: showing a user a generated preview of "this is what your workout will look like" sets an expectation that the human gym experience may not match. The dispute path is bad.
- **Cost**: `gpt-image-1` at the quality tier we'd want is ~$0.04/image; multiple variants per request multiplies. Easy to drift into a $50-$200/mo line item with low conversion lift.
- **Safety**: image generation moderation (Image Moderation, provider-native filters) is necessary but not sufficient against adversarial use ("draw me X using my photo as base"). Variant generation on user-supplied images opens deepfake-adjacent risks we don't want to operate without dedicated review.
- **Vendor surface**: gpt-image-1, Stable Diffusion variants, Imagen, Flux — different policies, different costs, different output styles. Picking one is a long-lived commitment: output style leaks into the brand, and switching later means re-generating every asset already shipped.

#### Reopen criteria

Image generation moves from deferred to designed-and-implemented when **all** the following hold:

- A specific, narrow use case is articulated by product (not engineering) — e.g., "show three pre-curated form-correction overlays on the user's exercise photo."
- Brand and legal sign off on a content policy for generated imagery.
- Cost projection at expected usage stays within the [ADR-0033](0033-cost-model-methodology.md) Launch-tier AI budget.
- A safety review covers: input-image misuse, output-image misuse, watermarking strategy (provider-native + our own), and a blocklist for known jailbreak prompts.

When triggered, a new ADR (`ADR-NNNN: Image generation — scope and safety`) opens that work; this ADR is then superseded by it.

#### What we accept doing without

- No "preview your new look."
- No marketing-copy image generation by the AI assistant.
- No generative avatars.

The catalogue uses pre-curated photography. Style discovery (Use case 1 above) is retrieval, not generation.

### Skill enrolment

Voice transcription is not a user-facing skill — it's an ingress preprocessor. Vision input becomes part of skills explicitly enrolled for it ([ADR-0052](0052-ai-skills-above-tools.md)):

- `match_service_by_image` (new skill, vision-required)
- `recommend_trainer_by_image` (new skill, vision-required, biometric scope explicit)
- `explain_service_with_safety` may opt-in to vision when a user attaches a procedure-related image — covered by skill enrolment.

Each new vision-using skill ships its own eval set per [ADR-0040](0040-fine-tuning-strategy.md) discipline, including adversarial cases (face-only images of strangers, unsafe-content images, ambiguous content).

### Failure posture

- Transcription provider down → fallback to second model → user-visible message after persistent failure.
- Vision model down → router re-route to alternative vision-capable provider; if all down, canned "image processing is temporarily unavailable; please describe."
- Moderation service down → fail-closed for vision (do not process unmoderated images), fail-open for text per [ADR-0006](0006-fail-open-for-auxiliary-systems.md). The asymmetry is deliberate: moderation failure on text is recoverable downstream by Safety Reviewer; on images it is not.

## Consequences

**Easier:**
- Voice notes are first-class user input; users on the move type less.
- Vision unlocks intent classes (style discovery, "is this a service you offer") that are awkward to reach via text.
- Multi-provider vision routing means no single-provider lock-in for the modality.
- Image-generation deferral is on record with reopen criteria — future contributors don't relitigate.

**Harder:**
- Per-modality cost line items in [ADR-0033](0033-cost-model-methodology.md) need monthly attention.
- Privacy disclosure UX for face images requires one-time-consent flow in each messenger adapter.
- Vision quality varies across providers; per-skill eval has to cover the routing matrix, not just the primary model.
- Transcription models turn over roughly twice a year and the lineage is additive, not replacing: `whisper-1` (2023) is still served and not deprecated, `gpt-4o-transcribe` / `gpt-4o-mini-transcribe` landed March 2025, GPT-Transcribe July 2026. Individual dated snapshots *are* retired on ~6-month notice, so the registry needs the `voice` capability flag per [ADR-0049](0049-ai-model-version-pinning.md).

## Alternatives considered

### Self-host Whisper (open-source)

Removes API cost; adds GPU + ops cost. Useful at high volume or compliance-bound. **Deferred** with cost trigger ($200/mo or compliance ask).

### Skip voice; text-only

Misses a meaningful UX win on Telegram / WhatsApp Business / Messenger where voice notes are common. **Rejected.**

### Enable image generation now with strict moderation

Tempting as a headline feature. Trade-off lands on the wrong side of risk vs. value at launch — the cost of a bad output is high (brand, trust), the marginal product value is unclear without a specific use case product hasn't yet defined. **Rejected**, with reopen criteria.

### Use Google Gemini Live (multimodal streaming) for voice + vision in real time

Genuinely interesting; live voice would be a strong UX move. Gemini Live is provider-locked and our routing principle is multi-provider ([ADR-0024](0024-multi-provider-chat-model-router.md)). **Deferred** as a future Gemini-specific specialised path if the volume justifies the lock-in.

### Run vision through a single provider (lock to one)

Simplest. Loses the routing-quality lift across providers. Inconsistent with [ADR-0024](0024-multi-provider-chat-model-router.md). **Rejected.**

### Skip vision; lean on text descriptions only

The catalogue is image-heavy by domain. Asking users to describe their form when they have a photo is friction we're paying to avoid. **Rejected.**
