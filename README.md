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
| 6 | Argo Rollouts canary with automatic rollback | ✅ Done |
| 7 | Chaos test, killing pods under load | ✅ Done |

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
 ├─ default        verify-api Rollout (4 pods) + Service + ServiceMonitor
 │                 AnalysisTemplate + in-cluster load generator
 │                 Grafana dashboard as a ConfigMap
 ├─ argocd         Argo CD
 ├─ argo-rollouts  Argo Rollouts controller
 └─ monitoring     kube-prometheus-stack (Prometheus, Grafana, operator)
                        │
                        ├──▶ SLO dashboard: success rate, p95 latency, request rate
                        └──▶ canary analysis: success rate per pod-template-hash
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

The ServiceMonitor also copies the pod label `rollouts-pod-template-hash` onto every series, so Prometheus can tell canary pods from stable pods.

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

## Canary releases

The chart deploys an Argo Rollouts `Rollout` instead of a `Deployment`. A new version goes through these steps.

```
setWeight 25 ──▶ analysis ──▶ pause 1m ──▶ setWeight 50 ──▶ pause 1m ──▶ 100 %
                    │
                    └── success rate < 99 % twice ──▶ abort, canary scaled down, stable keeps 100 %
```

The analysis waits one minute, then queries Prometheus four times, 30 seconds apart. It measures only the canary pods, selected by their pod-template-hash.

```promql
1 - (
  (sum(rate(requests_total{route="/verify", status=~"5..", rollouts_pod_template_hash="<canary>"}[1m])) or vector(0))
  /
  sum(rate(requests_total{route="/verify", rollouts_pod_template_hash="<canary>"}[1m]))
)
```

An in-cluster load generator sends about five requests per second to `/verify` through the Service, so the canary always has traffic to judge. It logs the HTTP status of every call, with a 2 second timeout, so it also measures what a client experiences.

### Test results

| Test | Change in Git | Analysis | Outcome |
| --- | --- | --- | --- |
| Good version | `failRate: "0.00"` | ✔ Successful, 4 of 4 | Rolled out to 100 % on its own |
| Bad version | `failRate: "0.3"` | ✖ Failed, 2 of 2 under 99 % | Aborted on its own. Stable kept serving, no human involved |

During the bad release the canary had about 25 % of traffic, and about 11 % of all `/verify` calls failed until the abort.

**Open observation.** The first run of the bad release ended in `Error` with no data, not `Failed`. It happened while a previous canary was replaced mid-rollout, and Prometheus data was lost in a lab restart before I could confirm the cause. Most likely a target discovery delay. A retry of the same revision measured correctly.

## Chaos test

**Hypothesis.** If pods die, the success rate stays above 99 %.

| Experiment | Server side, dashboard | Client side, load generator |
| --- | --- | --- |
| Delete 2 of 4 pods | 100 % | No errors. The Service dropped the dead pods and the other two took the traffic |
| Force delete all 4 pods | 100 % | 7 of 269 calls failed with no connection, 97.4 % success |

**Finding.** With all pods gone the service broke its SLO for that minute, but the dashboard stayed green. The metrics come from the app itself, and a dead app counts nothing. Calls that never reach the app are invisible to server-side metrics.

**What I would add next.**

- Synthetic monitoring from outside the app, for example Prometheus Blackbox Exporter, so the SLI measures what users see.
- A PodDisruptionBudget, so voluntary disruptions like node maintenance never take every pod at once.

Count what the client saw during the last minute.

```bash
kubectl logs -l app=verify-api-loadgen --since=1m --tail=-1 | sort | uniq -c
```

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

Watch a rollout.

```bash
kubectl argo rollouts get rollout verify-api --watch
```

Run the service locally without Kubernetes.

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

**Fail closed on missing data.** If the analysis gets no data, the rollout aborts. No data never counts as healthy.

**Measure the canary, not the average.** The query filters on the canary's pod-template-hash. An average over all pods would hide a broken canary behind three healthy stable pods.

**Synthetic traffic inside the cluster.** A port-forward pins one pod, so it can't reach the canary. A small curl loop in the cluster goes through the Service and spreads over every pod.

**Dashboards as code.** The Grafana dashboard lives in `charts/verify-api/dashboards/slo.json`. A ConfigMap with the label `grafana_dashboard: "1"` loads it through the Grafana sidecar. It survives restarts and is reviewed like any other code. The JSON is read with `.Files.Get`, so Helm doesn't try to template it.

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

**What it showed.** Readiness only checks `/health`, so a broken `/verify` was rolled out as healthy. Rolling back through Git waited on Argo CD's polling interval of up to three minutes.

**What changed.** Step 6 now catches this class of failure. A release that breaks `/verify` reaches one pod, fails the analysis and is rolled back in about two minutes, without waiting for a human or for Git.

## What I learned along the way

- `openssh-server` in WSL2 failed with `Result: resources`. Root cause was a port 22 conflict with Windows OpenSSH under mirrored networking. Moved the WSL sshd to port 2222.
- WSL shut down when the last session closed. A scheduled task now keeps it alive, and Windows Fast Startup had to be understood, because a shutdown isn't a real boot and startup triggers don't fire.
- A failure-injection bug returned 500 to the client but was never counted, which exposed a gap in the middleware. Fixed with `try`/`finally`.
- `helm template` renders without errors even when the YAML is invalid Kubernetes. `kubectl apply --dry-run=server` catches it.
- An Argo CD Application that points at a Helm repo doesn't read its own file from Git. Changing its values means applying the Application again. The fix is the app-of-apps pattern.
- The first canary analysis aborted with no data. `rate(...[1m])` needs at least two scrapes, so the analysis now waits one minute before its first measurement.
- A release with the same pod template as stable skips every canary step and goes straight to 100 %. Argo Rollouts treats it as a rollback to a known good version. Each test needed a unique value.
- Pushing a new version mid-canary throws the running canary away. One change through the pipeline at a time.
- A Grafana dashboard built in the UI vanished after a lab restart, because Grafana had no persistent storage. Dashboards belong in Git as code.
- After an automatic abort, Git still describes the bad version. The cluster is safe, but Git and reality disagree until someone reverts in Git.
- A ConfigMap with empty data passed `kubectl apply --dry-run=server`. The folder was named `dashboard`, the template read `dashboards`, and `.Files.Get` returns an empty string without an error. Valid is not the same as correct.
- Grafana 12 exports dashboards in a new v2 resource format by default. The provisioning sidecar needs the classic JSON model.
- `kubectl logs -l <selector>` shows only the last 10 lines per pod unless you pass `--tail=-1`. It made a test look like the load generator had stalled.
- My load generator used `curl -s` and logged nothing, so my first chaos test was blind. A test that can't see failure will always pass.

## Use of AI tools

I used Claude as a mentor for explanations, hints and code review. I wrote and ran the code myself. Where a suggestion was wrong or incomplete, I note what I changed in the commit history.
