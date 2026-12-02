# sre-sandbox

A hands-on SRE learning project. I'm building a small MFA-style verification service and running it the way an SRE team would, with Kubernetes, GitOps, SLO-based monitoring and canary releases that roll back automatically when the error rate passes 1%.

I built this to close my Kubernetes gap. It is a learning project, not production experience.

## Status

| Step | What | Status |
| --- | --- | --- |
| 1 | `verify-api` in FastAPI with TOTP, health check and Prometheus metrics | ✅ Done |
| 2 | Docker image and GitHub Actions pushing to GHCR | ⏳ Next |
| 3 | k3d cluster and Helm chart | ⬜ |
| 4 | Argo CD syncing from this repo | ⬜ |
| 5 | Prometheus, Grafana and an SLO dashboard | ⬜ |
| 6 | Argo Rollouts canary with automatic rollback | ⬜ |
| 7 | Chaos test with a deliberately broken release | ⬜ |
| 8 | Blameless postmortem | ⬜ |

## Architecture (target)

```
git push ──▶ GitHub Actions ──▶ image in GHCR
                                     │
Argo CD ◀── watches this repo ───────┘
   │
   ▼
k3d cluster ──▶ verify-api (Argo Rollouts canary)
                     │ /metrics
                     ▼
                Prometheus ──▶ error rate > 1% ? ──▶ automatic rollback
                     │
                     ▼
                  Grafana (SLO dashboard)
```

## verify-api

| Endpoint | Purpose |
| --- | --- |
| `POST /verify` | Checks a 6-digit TOTP code. 200 if valid, 401 if not |
| `GET /health` | Liveness check for Kubernetes. Never calls external dependencies |
| `GET /metrics` | Prometheus metrics |

### Metrics

| Metric | Type | Labels |
| --- | --- | --- |
| `requests_total` | Counter | `endpoint`, `status` |
| `request_latency_seconds` | Histogram | `endpoint` |

### Configuration

| Variable | Required | Default | Purpose |
| --- | --- | --- | --- |
| `TOTP_SECRET` | Yes | none | Shared TOTP secret. The app refuses to start without it |
| `FAIL_RATE` | No | `0.0` | Share of `/verify` calls that return 500. Used for failure injection |

## Run locally

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

export TOTP_SECRET=$(python -c "import pyotp; print(pyotp.random_base32())")
uvicorn app.main:app --reload --port 18080
```

Test it.

```bash
CODE=$(python -c "import pyotp, os; print(pyotp.TOTP(os.environ['TOTP_SECRET']).now())")
curl -i -X POST localhost:18080/verify -H "Content-Type: application/json" \
  -d "{\"user_id\": \"demo\", \"code\": \"$CODE\"}"
curl -s localhost:18080/metrics/ | grep requests_total
```

## Design decisions

**Fail fast on missing config.** `TOTP_SECRET` is read with `os.environ[...]`, not `os.getenv`. A pod without its secret crashes at startup instead of serving 500s to users, so the old version keeps running.

**Count in middleware, not in each endpoint.** Middleware sees every response, including 401, 422 from validation and unhandled exceptions. Counting inside endpoints would miss exactly the failures an SLO needs to see.

**Count crashes too.** The counter runs in a `finally` block with a default status of 500. A real bug that raises an exception is still counted, instead of being invisible while users get errors.

**Bounded label cardinality.** Unknown paths are grouped as `endpoint="other"`. Using the raw path would let any scanner create thousands of time series.

**Don't count the scraper.** Requests to `/metrics` are excluded, so Prometheus scraping every 15 seconds doesn't dilute the error rate.

**TOTP code as a string.** Codes like `012345` lose their leading zero as integers and would fail about one in ten logins.

## What I learned along the way

Real issues I hit and debugged while building this.

- `openssh-server` in WSL2 failed with `Result: resources`. Root cause was a port 22 conflict with Windows OpenSSH under mirrored networking. Fixed by moving the WSL sshd to port 2222.
- WSL shut down after the last session closed, taking the SSH server with it. Fixed with a scheduled task that keeps one WSL process alive from boot.
- A failure-injection bug returned 500 to the client but was never counted in metrics. That exposed a real gap in the middleware, now fixed with `try`/`finally`.

## Use of AI tools

I used Claude as a mentor for explanations, hints and code review. I wrote the code myself. Where AI suggestions were wrong or incomplete, I note what I changed in the commit history.
