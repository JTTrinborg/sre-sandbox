#!/usr/bin/env bash
# Stopper hele labben, så den ikke bruker ressurser.
set -euo pipefail

echo "=== STOPPING PORT FORWARDING ==="
pkill -f "kubectl port-forward" || true

echo "=== STOPPING CLUSTER ==="
k3d cluster stop sre

echo "=== STOPPING DOCKER ==="
sudo systemctl stop docker docker.socket

echo "Lab is shut down."