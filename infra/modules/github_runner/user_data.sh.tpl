#!/bin/bash
set -e

# System packages (aws-cli: not preinstalled on Amazon Linux 2023)
yum update -y
yum install -y git docker aws-cli
usermod -aG docker ec2-user

# Install GitHub Actions self-hosted runner
mkdir -p "${runner_dir}"
cd "${runner_dir}"

curl -o actions-runner-linux-x64-${runner_version}.tar.gz \
  -L "https://github.com/actions/runner/releases/download/v${runner_version}/actions-runner-linux-x64-${runner_version}.tar.gz"

tar xzf ./actions-runner-linux-x64-${runner_version}.tar.gz

# Install the runner's .NET dependencies (libicu etc.) — NOT preinstalled
# on Amazon Linux 2023 (it is on AL2). Runs as root via the system package
# manager; without this config.sh fails with "Libicu's dependencies is
# missing for Dotnet Core 6.0".
./bin/installdependencies.sh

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

# Install and start the runner as a system service
./svc.sh install ec2-user
./svc.sh start
