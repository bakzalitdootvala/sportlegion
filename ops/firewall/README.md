# Host firewall (nftables)

> Per-host firewall config — enforces deny-by-default with explicit allow-lists per port + per source IP set. Per [ADR-0112](../../docs/adr/0112-host-hardening-firewall-docker.md).

## Files

- `nftables.conf.j2` — main nftables ruleset (Jinja-templated)
- `cloudflare-ips-update.sh` — cron-driven script that refreshes Cloudflare IP set daily
- `nftables.service.override` — systemd unit override for log rotation

## Apply

Via Ansible playbook in `ops/host/ansible/playbook.yml` — renders `nftables.conf.j2` per host, atomically reloads via `nft -f`.

## Validation

```bash
nft -c -f /etc/nftables.conf       # syntax check
nft list ruleset                   # current state
journalctl -u nftables.service     # logs
```

## Audit

Quarterly `lynis audit system` includes nftables review. Drift detected by Ansible `--check` mode (run weekly via cron).
