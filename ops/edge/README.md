# Edge stack — Nginx + HAProxy + keepalived

> Per-host edge layer. Templated config files, rendered by Ansible (per [ADR-0112](../../docs/adr/0112-host-hardening-firewall-docker.md)) with host-specific values.

**Architecture per [ADR-0090](../../docs/adr/0090-edge-load-balancing-nginx-haproxy.md)**:

```text
Cloudflare PoP → Nginx (HTTPS edge :443) → HAProxy (app LB :8080) → Uvicorn workers :8001-8009
                                        ↘ HAProxy DB-front (:5000 writes, :5001 reads) → PgBouncer → Postgres
                                        ↗ keepalived/VIP for HAProxy HA
```

## Files in this directory

| File | Purpose | Source ADR |
|---|---|---|
| `nginx.conf.j2` | Main Nginx config (TLS termination, rate limits, routing) | [ADR-0076](../../docs/adr/0076-edge-architecture-nginx-sidecar.md), [ADR-0090](../../docs/adr/0090-edge-load-balancing-nginx-haproxy.md), [ADR-0113](../../docs/adr/0113-multi-layer-ddos-protection.md) |
| `nginx-sites/` | Per-service site configs included from main | [ADR-0076](../../docs/adr/0076-edge-architecture-nginx-sidecar.md) |
| `haproxy-app.cfg.j2` | App load balancer (round-robin to Uvicorn workers) | [ADR-0090](../../docs/adr/0090-edge-load-balancing-nginx-haproxy.md), [ADR-0113](../../docs/adr/0113-multi-layer-ddos-protection.md) |
| `haproxy-db.cfg.j2` | DB-front (Patroni-aware writes/reads routing) | [ADR-0019](../../docs/adr/0019-postgres-ha-patroni-etcd.md), [ADR-0090](../../docs/adr/0090-edge-load-balancing-nginx-haproxy.md) |
| `keepalived.conf.j2` | VIP failover for HAProxy HA | [ADR-0090](../../docs/adr/0090-edge-load-balancing-nginx-haproxy.md) |

## Templating

All `.j2` files are Jinja2 templates rendered by Ansible playbook in `ops/host/ansible/playbook.yml`. Per-host variables live in `ops/host/ansible/inventory.yml.example`.

Variables used:

- `host_id` — `eu` / `us` / `in`
- `wireguard_ip` — host's WireGuard overlay IP (`10.0.0.1` / `10.0.0.2` / `10.0.0.3`)
- `peer_ips` — list of all WireGuard peer IPs
- `cloudflare_origin_cert_path` — path to mTLS cert for Authenticated Origin Pulls
- `vip_address` — keepalived virtual IP for HAProxy HA
