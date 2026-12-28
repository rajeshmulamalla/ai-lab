#!/bin/bash
set -e

# 2 GB swap file: the Deploy workflow builds the app image with docker
# (chromadb's dependency tree peaks well above the 1 GB of a t3.micro) —
# without swap the kernel OOM-killer kills the runner mid-build and GitHub
# marks it offline. Same setup as the k8s node module.
if ! swapon --show | grep -q /swapfile; then
  dd if=/dev/zero of=/swapfile bs=1M count=2048
  chmod 600 /swapfile
  mkswap /swapfile
  swapon /swapfile
  echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

# System packages (aws-cli: not preinstalled on Amazon Linux 2023)
yum update -y
yum install -y git docker aws-cli python3.11 python3.11-pip
usermod -aG docker ec2-user
# Docker daemon is needed by the Deploy workflow (builds the app image and
# stages the tar on S3 for the k8s node — no registry is involved)
systemctl enable --now docker

# Install GitHub Actions self-hosted runner
mkdir -p "${runner_dir}"
cd "${runner_dir}"

curl -o actions-runner-linux-x64-${runner_version}.tar.gz \
  -L "https://github.com/actions/runner/releases/download/v${runner_version}/actions-runner-linux-x64-${runner_version}.tar.gz"

tar xzf ./actions-runner-linux-x64-${runner_version}.tar.gz

# Install libicu for the runner's .NET runtime — NOT preinstalled on
# Amazon Linux 2023. (The runner's own installdependencies.sh does not
# recognize AL2023 and exits 1, so install the package directly.)
yum install -y libicu

# config.sh refuses to run as root ("Must not run with sudo"), and the
# runner files must be owned by the service user before configuration.
chown -R ec2-user:ec2-user "${runner_dir}"

# Fetch registration token from SSM Parameter Store.
# Retry in case the parameter was created shortly after this instance booted.
REG_TOKEN=""
for i in $(seq 1 12); do
  REG_TOKEN=$(aws ssm get-parameter \
    --name "${runner_registration_token_ssm}" \
    --with-decryption \
    --query "Parameter.Value" \
    --output text \
    --region "${region}" 2>/dev/null) && break
  echo "SSM parameter not available yet, retrying in 10s..."
  sleep 10
done

if [ -z "$${REG_TOKEN}" ]; then
  echo "ERROR: could not fetch runner registration token from SSM."
  exit 1
fi

# Register the runner AS EC2-USER — config.sh exits with "Must not run
# with sudo" when invoked as root. svc.sh install/start must run as root.
su ec2-user -c "cd '${runner_dir}' && ./config.sh \
  --url 'https://github.com/${github_owner}/${github_repo}' \
  --token '$${REG_TOKEN}' \
  --unattended \
  --labels 'self-hosted,linux,k8s-runner' \
  --replace"

# This repository uses the SHA-256 object format. Plain `git init` defaults to
# sha1, which makes every fetch from this repo fail inside actions/checkout
# with "couldn't find remote ref <sha>" (client-side, before any network).
# Default the runner's git to sha256: the .env file is sourced by the runner
# service and inherited by jobs (survives checkout@v4's temporary HOME
# override), and the gitconfig covers any git run with the real HOME.
echo "GIT_DEFAULT_HASH=sha256" >> "${runner_dir}/.env"
su ec2-user -c "git config --global init.defaultObjectFormat sha256"

# Install and start the runner as a system service
./svc.sh install ec2-user
./svc.sh start
