# INC-001 — TransitionProof API unavailable after configuration change (502 from proxy)

| Field | Value |
|---|---|
| Severity | SEV-2 (High) |
| Status | Resolved |
| Impact | All users: sign-in and every API call failed for 22 minutes |
| Detected by | Uptime probe (`TransitionProofApiDown`) at 09:12 |
| Resolved by | On-call infrastructure engineer |
| Time to detect / resolve | 2 min / 22 min |

## Symptoms

- Monitoring alert `TransitionProofApiDown`: `probe_success == 0` for the health URL.
- Users see HTTP 502 Bad Gateway from the reverse proxy; the browser console shows
  `GET /api/v1/health 502`.
- On the host, `curl -i http://localhost:8000/api/v1/health` fails immediately with
  `Connection refused` — the proxy is fine, nothing is listening on 8000.

## Investigation

```bash
# 1. Is the service process alive? (systemd unit in this example)
systemctl status transitionproof-api --no-pager
#   Active: activating (auto-restart) ...  Main PID: ... (code=exited, status=3/NOTIMPLEMENTED)

# 2. What did it print before exiting?
journalctl -u transitionproof-api -n 40 --no-pager
#   ValueError: SECRET_KEY is still the placeholder; production refuses to start
#   (or: RuntimeError: STORAGE_BACKEND=s3 requires S3_BUCKET)

# 3. Is anything listening on the port at all?
ss -ltnp 'sport = :8000'          # empty

# 4. Was something changed just before?
stat -c '%y %n' /etc/transitionproof/api.env
#   2026-12-28 09:09:41 ... /etc/transitionproof/api.env     <- 3 minutes before the alert

# 5. Compare the running configuration with what the app validates
cd /opt/transitionproof/backend && sudo -u app /opt/transitionproof/.venv/bin/python check_setup.py
#   [FAIL] .env / environment: SECRET_KEY is the placeholder
```

## Root cause

A configuration change replaced `api.env` with an older copy that still had the
development placeholder `SECRET_KEY`. The application is deliberately strict in
`ENVIRONMENT=production` (`Settings` validator) and refused to start. The unit is
configured with `Restart=on-failure`, so systemd had been restarting it every few seconds
and the proxy kept returning 502.

## Resolution

1. Restored the correct value in `/etc/transitionproof/api.env` (real 48-character key,
   kept in the secret store — not typed into the terminal history).
2. Ran the configuration check before restarting: `check_setup.py` → "No blocking problems".
3. `systemctl restart transitionproof-api` then `systemctl status transitionproof-api`.
4. No data was changed; the database was never reached during the outage.

## Verification

```bash
curl -i http://localhost:8000/api/v1/health          # HTTP/1.1 200 OK
ss -ltnp 'sport = :8000'                              # uvicorn listening on 0.0.0.0:8000
journalctl -u transitionproof-api -n 5 --no-pager     # "Application startup complete"
# Prometheus: probe_success returns to 1 within one scrape (15 s); alert clears after 1 min.
```

## Prevention

- The same checks run in CI (`check_setup.py` step in the backend job) and at container
  start; a configuration change should go through the pipeline, not a manual copy.
- Keep secrets in a secret store; a changed secret is a reviewed change.
- Monitoring caught it in 2 minutes because `probe_success` is a black-box check of what
  users experience, not a process check.
- Follow-up: add a deploy-time smoke test that hits `/api/v1/health` and rolls back on failure.
