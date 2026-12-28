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

# Wait for kubeconfig to appear — k3s writes it as k3s.yaml, NOT kubeconfig.yaml
for i in $(seq 1 60); do
  if [ -f /etc/rancher/k3s/k3s.yaml ]; then
    break
  fi
  sleep 5
done

if [ ! -f /etc/rancher/k3s/k3s.yaml ]; then
  echo "ERROR: k3s did not finish starting — kubeconfig never appeared."
  exit 1
fi

# k3s.yaml points at 127.0.0.1, but the deploy workflow runs on the runner
# instance — publish a copy with this node's private IP substituted instead.
IMDS_TOKEN=$(curl -s -X PUT "http://169.254.169.254/latest/api/token" \
  -H "X-aws-ec2-metadata-token-ttl-seconds: 300")
NODE_IP=$(curl -s -H "X-aws-ec2-metadata-token: $${IMDS_TOKEN}" \
  http://169.254.169.254/latest/meta-data/local-ipv4)
sed "s/127.0.0.1/$${NODE_IP}/" /etc/rancher/k3s/k3s.yaml > /tmp/kubeconfig.published.yaml

# Publish kubeconfig to SSM Parameter Store so the deploy pipeline can consume it
aws ssm put-parameter \
  --name "${kubeconfig_ssm}" \
  --type "SecureString" \
  --value "file:///tmp/kubeconfig.published.yaml" \
  --overwrite \
  --region "${region}"

# ---------------------------------------------------------------------------
# Airgap app-image importer (no container registry).
#
# The Deploy workflow builds the app image on the GitHub runner, uploads the
# docker-save tar to s3://<documents bucket>/images/<key>, and points the SSM
# parameter /ai-lab/app-image/latest at that key. The systemd timer below
# polls the parameter; when it changes, the tar is downloaded and imported
# into the k3s containerd. Pods reference the image with imagePullPolicy:
# Never, so the cluster never talks to a registry.
#
# The script is written with __REGION__/__BUCKET__ placeholders in a quoted
# heredoc (so nothing else is interpolated) and substituted afterwards.
# ---------------------------------------------------------------------------

cat > /usr/local/bin/import-app-image.sh <<'SCRIPT_EOF'
#!/bin/bash
set -euo pipefail

REGION="__REGION__"
BUCKET="__BUCKET__"
LATEST_SSM="/ai-lab/app-image/latest"
IMPORTED_SSM="/ai-lab/app-image/imported"
MARKER=/var/lib/ai-lab/imported-image

LATEST=$(aws ssm get-parameter --name "$LATEST_SSM" --query Parameter.Value --output text --region "$REGION" 2>/dev/null) || exit 0
[ -n "$LATEST" ] || exit 0
[ -f "$MARKER" ] && [ "$(cat "$MARKER")" = "$LATEST" ] && exit 0

echo "import-app-image: new image tar $LATEST"
TMP=$(mktemp /var/tmp/app-image.XXXXXXXX.tar)
trap 'rm -f "$TMP"' EXIT
aws s3 cp "s3://$BUCKET/$LATEST" "$TMP" --region "$REGION"
k3s ctr --namespace k8s.io images import "$TMP"

mkdir -p /var/lib/ai-lab
printf '%s' "$LATEST" > "$MARKER"
aws ssm put-parameter --name "$IMPORTED_SSM" --type String --value "$LATEST" \
  --overwrite --region "$REGION"
echo "import-app-image: imported $LATEST"
SCRIPT_EOF
sed -i "s/__REGION__/${region}/; s/__BUCKET__/${documents_bucket}/" /usr/local/bin/import-app-image.sh
chmod +x /usr/local/bin/import-app-image.sh

cat > /etc/systemd/system/import-app-image.service <<'SERVICE_EOF'
[Unit]
Description=Import the airgap app image from S3 into the k3s containerd
After=network-online.target k3s.service

[Service]
Type=oneshot
ExecStart=/usr/local/bin/import-app-image.sh
SERVICE_EOF

cat > /etc/systemd/system/import-app-image.timer <<'TIMER_EOF'
[Unit]
Description=Poll every 30s for a new app image tar on S3

[Timer]
OnBootSec=30s
OnUnitActiveSec=30s
AccuracySec=5s

[Install]
WantedBy=timers.target
TIMER_EOF
systemctl daemon-reload
systemctl enable --now import-app-image.timer
