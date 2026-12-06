#!/usr/bin/env bash
# Starter hele labben: Docker, cluster, og tunnelene til UI-ene.
set -euo pipefail

echo "==== STARTING DOCKER ===="
sudo systemctl start docker

echo "=== STARTING CLUSTER ==="
k3d cluster start sre
kubectl wait --for=condition=Ready node --all --timeout=120s

echo "=== WAITING FOR PODS ==="
for ns in kube-system argocd monitoring default; do
  kubectl wait --for=condition=Ready pods --all -n "$ns" \
    --field-selector=status.phase!=Succeeded --timeout=300s
done

echo "=== STARTING PORT FORWARDING ==="
pkill -f "kubectl port-forward" || true

start_pf() {
  local name=$1; shift
  nohup kubectl port-forward "$@" > "/tmp/pf-$name.log" 2>&1 &
}

start_pf argocd     -n argocd     svc/argocd-server                    18443:443
start_pf prometheus -n monitoring svc/kube-prometheus-stack-prometheus 18090:9090
start_pf grafana    -n monitoring svc/kube-prometheus-stack-grafana    18300:80
sleep 2

echo
echo "LAB IS UP!!"
echo "  Argo CD     https://localhost:18443"
echo "  Prometheus  http://localhost:18090"
echo "  Grafana     http://localhost:18300"
echo "Logs can be found /tmp/pf-*.log"