#!/usr/bin/env bash
# Shared settings for deploy.sh, run_benchmark.sh and teardown.sh.
STACK_NAME="${STACK_NAME:-voice-latency-autopsy}"
AWS_REGION="${AWS_REGION:-us-east-1}"
ENABLE_PRIVATE_LINK="${ENABLE_PRIVATE_LINK:-false}"
PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export AWS_REGION AWS_DEFAULT_REGION="${AWS_REGION}"

log()  { printf '\033[1;34m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33mWARN\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[1;31mERROR\033[0m %s\n' "$*" >&2; exit 1; }

require_cmd() {
  command -v "$1" >/dev/null 2>&1 || die "'$1' is required but not installed."
}

stack_output() {
  aws cloudformation describe-stacks \
    --stack-name "${STACK_NAME}" \
    --region "${AWS_REGION}" \
    --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue | [0]" \
    --output text
}
