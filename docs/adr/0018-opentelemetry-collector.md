# 0018. OpenTelemetry Collector as the single telemetry backbone

- **Status:** Proposed
- **Date:** 2026-04-09
- **Deciders:** @bakzalitdootvala
- **Revision history:** 2026-04-09 — Proposed (design pass ahead of implementation; rationale drawn from documented failure modes of the referenced systems, not from load-test data on this one).

## Context

Every service emits three kinds of telemetry: metrics, logs, and traces. Each signal has a mature backend (Prometheus, Loki, Jaeger), each backend has its own wire format, and each service could connect directly to each backend in turn. That naive setup produces one independent transport path per service per signal — **27 of them** at the nine-service decomposition of [ADR-0071](0071-service-decomposition-nine-services.md), and it was already nine when this ADR was written against three services — with no shared format, no shared retry logic, and no ability to swap a backend without changing application code. The count grows with the service count, which is precisely the property that makes the direct-wiring approach untenable.

The observability posture this platform targets has one load-bearing property: an on-call operator looking at a latency spike in Grafana can pivot to the offending log line and then to the full distributed trace in three clicks. That pivot requires a shared `trace_id` carried across all three signals and a consistent instrumentation API that emits them all in a way the backends can correlate.

The alternative is ad-hoc integration — `prometheus_client` for metrics, stdlib `logging` for logs, `opentelemetry-sdk` for traces, each with its own initialisation and its own trace id propagation. Three code paths, three testing strategies, three migrations every time a backend changes.

## Decision

Every service uses the **OpenTelemetry SDK** as its single instrumentation API for all three signals, and emits them via **OTLP** to an **OpenTelemetry Collector** running on each host. The Collector fans out to Prometheus (metrics), Loki (logs), and Jaeger (traces). Application code never speaks to a signal backend directly.

### Instrumentation

- **Auto-instrumentation** is installed for every library in the hot path: `opentelemetry-instrumentation-fastapi`, `sqlalchemy`, `redis`, `httpx`, `aio-pika`. This gives every HTTP request, every database query, every cache call, and every AMQP publish a span and a correlated log entry with no per-call-site code.
- **Manual spans** mark business-meaningful boundaries: `booking.created`, `payment.confirmed`, `ai.query`, each with domain attributes (`booking.status`, `payment.amount_cents`, `ai.intent_category`). These are the spans that matter on a business dashboard; they are explicit rather than auto-generated.
- **`trace_id` propagation** is through the W3C Trace Context header (`traceparent`) across all service-to-service HTTP calls and as a message property on AMQP publishes.
- **`structlog`** is configured with a processor that reads the active trace context and injects `trace_id` into every log record. A log line produced inside an HTTP handler always carries the request's trace id, without the handler having to remember to add it.
- **Prometheus metrics** go through the OpenTelemetry metrics API. Application code calls `meter.create_counter("bookings_confirmed_total")`; the Collector exposes it on Prometheus's expected scrape endpoint. No `prometheus_client` import in application code.

### Collector layout

Each host runs a local OTel Collector as a sidecar container. The application's OTLP endpoint is `localhost:4317` — the Collector absorbs the volume, batches, and retries to the central backends. Three benefits:

1. **Decoupling from backend outages.** If Jaeger is momentarily down, the Collector's queue absorbs the spans; the application does not block or lose data for small outages.
2. **Single point to swap backends.** Replacing Jaeger with Tempo is a Collector config change, not an application code change. The same applies to Prometheus → Mimir, Loki → any Loki-compatible store.
3. **One format.** Every signal travels in OTLP protobuf on the wire. Backend-specific encoding happens at the Collector edge.

The Collector configuration lives in `ops/otel-collector/config.yaml`, versioned in git. Receivers are OTLP gRPC and HTTP; processors are batch + memory_limiter + resource attribution; exporters are Prometheus remote write, Loki HTTP, and Jaeger OTLP.

### Correlation and exemplars

- Prometheus histograms are emitted with **exemplars** — a sample histogram observation tagged with the trace id of the request that produced it. Grafana renders exemplars as clickable dots on the histogram panel; a click opens Jaeger with that trace.
- Loki receives log entries with `trace_id` as a structured label. A Grafana "Logs" panel scoped to a trace id shows exactly the log lines that belong to that request.
- Jaeger, Loki, and Prometheus share the same `trace_id`. No adapter, no id rewriting.

### LLM observability sits alongside

Langfuse (ADR-0016's mention, detailed in ARCHITECTURE.md) is a fourth observability surface specific to LLM generations. It runs in parallel — not behind the Collector — because its per-generation detail (full prompt, full response, tokens, cost) is a different signal than the others. Langfuse traces share the same `trace_id` with the OpenTelemetry spans, so a Jaeger investigation of an AI request can jump to the corresponding Langfuse generation.

## Consequences

**Easier:**

- One API to learn for instrumentation. A contributor who knows OpenTelemetry can make any service observable without reading the monitoring-stack docs.
- Three signals always correlate. No hand-rolled id propagation.
- Backend swaps are Collector-config changes. Evaluating Tempo over Jaeger does not require an application redeploy.
- The Collector absorbs backpressure and retries; backend hiccups do not become application errors.

**Harder:**

- One more process per host (the Collector). Small, but non-zero — memory and disk for batch buffers, a health check, its own version to manage.
- The OpenTelemetry APIs are wider than the signal-specific ones and evolve faster. A contributor instrumenting something new has to pick from tracer, meter, and logger APIs rather than typing `prometheus_client.Counter`.
- Auto-instrumentation can over-produce. A Redis call cached with a 1-second TTL creates a Redis span on every request; at scale, the span volume dominates. We keep span limits aggressive and sample traces at 10% by default, 100% for known-interesting routes (`/v1/bookings/*`).

## Alternatives considered

### Direct backend integration per signal

The naive path: `prometheus_client` for metrics, `logging` handlers for logs, an `opentelemetry` SDK tracer for traces. Simpler for each individual signal; expensive in correlation glue and backend-swap cost. Every service ends up with its own mini-framework; every new service repeats the setup.

### Dapr or a service-mesh sidecar

Correct at a larger scale where cross-cutting concerns include not only observability but also retries, circuit breaking, and service-to-service auth in a single sidecar. At our three-service scale this is a lot of Kubernetes-shaped infrastructure for a system that runs on docker-compose.

### Commercial APM (Datadog, Honeycomb, New Relic)

One managed product that covers all three signals and correlation. Works beautifully, costs money, and ties telemetry — the one thing needed most during an incident — to a vendor's billing and retention policy. The self-hosted stack keeps retention, cardinality, and cost decisions local; for a commercial deployment the same OpenTelemetry Collector forwards to Datadog via an OTLP exporter, and the instrumentation does not change.

### `structlog` with a local `logger.info` and no central collection

Good for development. Invisible in production. Pivoting from a metric spike straight to the correlated logs is the whole point of central collection; with local-only logging that pivot means SSH-ing to three hosts and grepping.
