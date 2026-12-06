# sre-sandbox

A hands-on SRE learning project. I'm building a small MFA-style verification service and running it the way an SRE team would, with Kubernetes, GitOps, SLO-based monitoring and canary releases that roll back automatically when the error rate passes 1%.

I built this to close my Kubernetes gap. It is a learning project, not production experience.

## Status

| Step | What | Status |
| --- | --- | --- |
| 1 | `verify-api` in FastAPI with TOTP, health check and Prometheus metrics | ✅ Done |
| 2 | Multi-stage Docker image, non-root, built by GitHub Actions and pushed to GHCR | ✅ Done |
| 3 | k3d cluster, Helm chart with probes and resource limits | ✅ Done |
| 4 | Argo CD syncing the chart from this repo, with self-heal | ✅ Done |
| 5 | Prometheus, Grafana and an SLO dashboard | ✅ Done |
| 6 | Argo Rollouts canary with automatic rollback | ⏳ Next |
| 7 | Chaos test with a deliberately broken release | ⬜ |
| 8 | Blameless postmortem | ⬜ |

## Architecture

```
git push ──▶ GitHub Actions ──▶ ghcr.io/jttrinborg/verify-api:<commit-sha>
   │
   │ values.yaml (image tag, replicas, failRate)
   ▼
Argo CD (in cluster) ──pulls──▶ charts/verify-api
   │
   ▼
k3d cluster "sre"
 ├─ default      verify-api Deployment (2 pods) + Service + ServiceMonitor
 ├─ argocd       Argo CD
 └─ monitoring   kube-prometheus-stack (Prometheus, Grafana, operator)
                      │
                      ▼
                 SLO dashboard: success rate, p95 latency, request rate
```

The cluster runs locally in k3d inside WSL2 on my desktop. I work on it remotely from a Mac over Tailscale and VS Code Remote SSH.

## verify-api

| Endpoint | Purpose |
| --- | --- |
| `POST /verify` | Checks a 6-digit TOTP code. 200 if valid, 401 if not |
| `GET /health` | Liveness and readiness check for Kubernetes |
| `GET /metrics/` | Prometheus metrics |

### Metrics

| Metric | Type | Labels |
| --- | --- | --- |
| `requests_total` | Counter | `route`, `status` |
| `request_latency_seconds` | Histogram | `route` |

### Configuration

| Variable | Required | Default | Purpose |
| --- | --- | --- | --- |
| `TOTP_SECRET` | Yes | none | Shared TOTP secret. The app refuses to start without it. In the cluster it comes from a Kubernetes Secret |
| `FAIL_RATE` | No | `0.0` | Share of `/verify` calls that return 500. Set through `failRate` in `values.yaml` for failure injection |

## SLO

| SLI | Query | Target |
| --- | --- | --- |
| Success rate on `/verify` | Share of requests that are not 5xx, over 5 minutes | 99% |
| p95 latency on `/verify` | `histogram_quantile(0.95, ...)` over 5 minutes | Under 200 ms |

A 401 is a user typing the wrong code, so it counts as success. Only 5xx means the service failed.

The dashboard also shows request rate. 100% success on zero requests means nobody is reaching the service, not that it works.

Setting `failRate: "0.3"` in Git turns the success rate panel red within a minute, without touching kubectl or the code.

## Run it

```bash
./scripts/lab-up.sh     # Docker, cluster, waits for pods, starts port-forwards
./scripts/lab-down.sh   # stops everything so it uses no resources
```

| URL | What |
| --- | --- |
| `https://localhost:18443` | Argo CD |
| `http://localhost:18090` | Prometheus |
| `http://localhost:18300` | Grafana |

Run the service locally without Kubernetes:

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export TOTP_SECRET=$(python -c "import pyotp; print(pyotp.random_base32())")
uvicorn app.main:app --reload --port 18080
```

## Design decisions

**Fail fast on missing config.** `TOTP_SECRET` is read with `os.environ[...]`. A pod without its secret crashes at startup, so Kubernetes never sends it traffic and the old version keeps running.

**Count in middleware, with `try`/`finally`.** Middleware sees every response, including 422 from validation. The `finally` block with a default status of 500 means a real crash is counted too, instead of being invisible while users get errors.

**Bounded label cardinality.** Unknown paths are grouped as `route="other"`, so a scanner can't create thousands of time series.

**Label named `route`, not `endpoint`.** Prometheus adds its own `endpoint` label from the ServiceMonitor. Mine was silently renamed to `exported_endpoint`, and every query returned nothing. Renaming it avoids the collision for good.

**Don't count the scraper.** Requests to `/metrics` are excluded, so Prometheus scraping doesn't dilute the error rate.

**Image tagged with commit SHA.** Every image points to exactly one commit, so a rollback always has something to roll back to.

**Non-root, multi-stage image.** The container runs as UID 10001. Multi-stage gave no size win today, because all dependencies are prebuilt wheels. I kept it for when a dependency needs compiling, and measured instead of assuming.

**Pull-based GitOps.** Argo CD runs inside the cluster and pulls from Git. No credentials to the cluster live outside it. Manual changes with kubectl are reverted by self-heal.

**Ports in the 18000 range.** Docker Desktop on the same machine holds 3000, 8000, 8080, 9090 and more. Everything this lab starts uses 18xxx to avoid collisions.

## Incidents

### 6 December. /verify returned 500 after a deploy

A metrics change accidentally deleted the line defining `FAIL_RATE`. I tested `/health` and `/metrics/` locally, but not `/verify`. After the deploy every `/verify` call returned 500.

| Time | What happened |
| --- | --- |
| 17:29 | Deploy rolled out. Pods passed readiness and went Ready |
| 17:32 | The success rate SLI showed only 500 on `/verify` |
| 17:33 | Pod logs showed `NameError: name 'FAIL_RATE' is not defined` |
| 17:37 | `git revert` of the deploy commit pushed |
| 17:40 | Argo CD hadn't picked up the revert. A hard refresh forced the rollback |

**What it showed.** Readiness only checks `/health`, so a broken `/verify` was rolled out as healthy. Rolling back through Git waited on Argo CD's polling interval of up to three minutes. Both point at step 6, where the canary watches the error rate and rolls back on its own.

## What I learned along the way

- `openssh-server` in WSL2 failed with `Result: resources`. Root cause was a port 22 conflict with Windows OpenSSH under mirrored networking. Moved the WSL sshd to port 2222.
- WSL shut down when the last session closed. A scheduled task now keeps it alive, and Windows Fast Startup had to be understood, because a shutdown isn't a real boot and startup triggers don't fire.
- A failure-injection bug returned 500 to the client but was never counted, which exposed a gap in the middleware. Fixed with `try`/`finally`.
- `helm template` renders without errors even when the YAML is invalid Kubernetes. `kubectl apply --dry-run=server` catches it.
- An Argo CD Application that points at a Helm repo doesn't read its own file from Git. Changing its values means applying the Application again. The fix is the app-of-apps pattern.

## Use of AI tools

I used Claude as a mentor for explanations, hints and code review. I wrote and ran the code myself. Where a suggestion was wrong or incomplete, I note what I changed in the commit history.
