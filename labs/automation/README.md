# Infrastructure Automation Review

A short, evidence-based review of the automation that already existed in TransitionProof,
what was added for the Infrastructure Operations labs, and what was deliberately left alone.

## What already existed (reviewed, not changed)

| Area | Control | Where |
|---|---|---|
| Backend image | Multi-stage `python:3.12-slim`, wheels built then installed `--no-index`, non-root user `app` (uid 10001), `HEALTHCHECK` on `/api/v1/health`, `CMD` runs `alembic upgrade head` then uvicorn | `backend/Dockerfile` |
| Frontend image | `node:22-alpine` build → `nginx-unprivileged:1.27-alpine` on 8080, `HEALTHCHECK` | `frontend/Dockerfile`, `frontend/nginx.conf` |
| Local stack | `docker-compose.yml`: backend + frontend, named volume, healthcheck with `depends_on: condition: service_healthy` | repository root |
| Cloud infrastructure | Terraform modules (network, security/KMS, storage, database, compute, monitoring, edge, dns, alerts, ecr, app_secrets); `fmt`, `validate` and offline two-variant `plan` gate every push | `terraform/`, CI `terraform` job |
| CI | 7 read-only jobs (backend with real PostgreSQL, frontend coverage gate, Playwright, security audits + secret scan, labs, terraform, docker build) and an opt-in `publish` job that requires `workflow_dispatch` or a `v*` tag | `.github/workflows/ci.yml` |
| Security checks | `pip-audit` (one documented Pillow ignore), `npm audit --omit=dev --audit-level=high`, `scripts/secret_scan.py` over tracked files | CI `security` job |
| Config guard | `check_setup.py` fails a misconfigured deployment before it starts | CI `backend` job, INC-001 |

## What was added for the labs

| Change | Why |
|---|---|
| `labs` job in `ci.yml` | `bash -n` + `shellcheck --severity=warning` on `labs/linux-ops/*.sh`; `pytest labs/tests -q` for monitoring configs, alert rules ↔ runbook anchors, incident completeness, networking coverage and the real backup/restore drill |
| `healthcheck` on Prometheus, Grafana, blackbox_exporter in `labs/monitoring/docker-compose.yml`; Grafana waits for Prometheus `service_healthy` | the monitoring stack itself should be observable; a down dependency is visible in `docker compose ps` |
| `pyyaml` in `backend/requirements-dev.txt` | the lab tests parse the monitoring YAML; dev-only, never in the runtime image |
| `shellcheck-py` installed by the `labs` CI job | static analysis of shell scripts without depending on the runner image's tool set |

## What was deliberately not changed

- `terraform/` — no `apply`, no new resources, no edits. The AWS reference stays as reviewed
  in guide §12.6/§14.
- Application code and the existing six read-only jobs — behaviour preserved; backend,
  frontend and Playwright tests re-run unchanged.
- `publish` job — still opt-in only; nothing was published.

## What is not verified yet

- The `labs` job was validated locally with the same commands (`bash -n`, `shellcheck 0.12.0`,
  `pytest labs/tests`: 22 passed) and the workflow passes `actionlint 1.7.7`, but it has
  **not run on GitHub** because this phase was not pushed (approval gate). The first push
  is its first CI execution.
- Docker-based monitoring is not started in CI (it is a manual local demo); the lab tests
  validate its configuration files, not a running Prometheus.
