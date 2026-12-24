#!/bin/bash
set -e

# Install k3s (lightweight Kubernetes) — single node cluster
yum update -y
curl -sfL https://get.k3s.io | sh -

# Wait for kubeconfig to appear
for i in $(seq 1 60); do
  if [ -f /etc/rancher/k3s/kubeconfig.yaml ]; then
    break
  fi
  sleep 5
done

# Publish kubeconfig to SSM Parameter Store so the deploy pipeline can consume it
aws ssm put-parameter \
  --name "${kubeconfig_ssm}" \
  --type "SecureString" \
  --value "file:///etc/rancher/k3s/kubeconfig.yaml" \
  --overwrite \
  --region "${region}"
