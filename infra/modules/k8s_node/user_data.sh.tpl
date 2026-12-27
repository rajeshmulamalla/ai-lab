#!/bin/bash
set -e

# 2 GB swap file to absorb memory spikes (RAG parsing/embedding)
if ! swapon --show | grep -q /swapfile; then
  dd if=/dev/zero of=/swapfile bs=1M count=2048
  chmod 600 /swapfile
  mkswap /swapfile
  swapon /swapfile
  echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

# Install k3s (lightweight Kubernetes) — single node cluster.
# SKIP_SELINUX_RPM: the k3s-selinux RPM has unresolvable dependencies on
# Amazon Linux 2, and SELinux is permissive on AL2023 — the policy package
# is only required when SELinux is enforcing.
yum update -y
curl -sfL https://get.k3s.io | INSTALL_K3S_SKIP_SELINUX_RPM=true sh -

# Wait for kubeconfig to appear
for i in $(seq 1 60); do
  if [ -f /etc/rancher/k3s/kubeconfig.yaml ]; then
    break
  fi
  sleep 5
done

if [ ! -f /etc/rancher/k3s/kubeconfig.yaml ]; then
  echo "ERROR: k3s did not finish starting — kubeconfig never appeared."
  exit 1
fi

# Publish kubeconfig to SSM Parameter Store so the deploy pipeline can consume it
aws ssm put-parameter \
  --name "${kubeconfig_ssm}" \
  --type "SecureString" \
  --value "file:///etc/rancher/k3s/kubeconfig.yaml" \
  --overwrite \
  --region "${region}"
