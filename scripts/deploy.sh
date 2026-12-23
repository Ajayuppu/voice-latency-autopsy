#!/usr/bin/env bash
# Deploy the benchmark infrastructure and prepare the Python environment.
#
#   bash scripts/deploy.sh                         # KMS key, S3 bucket, IAM policy
#   ENABLE_PRIVATE_LINK=true bash scripts/deploy.sh # also the optional private VPC + endpoints
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"

log "Checking prerequisites"
require_cmd aws
require_cmd python3

PY_MINOR="$(python3 -c 'import sys; print(sys.version_info[0] * 100 + sys.version_info[1])')"
if [ "${PY_MINOR}" -lt 312 ]; then
  die "Python 3.12 or newer is required (aws-sdk-bedrock-runtime needs it). Found $(python3 --version)."
fi

aws sts get-caller-identity --query Arn --output text >/dev/null \
  || die "AWS credentials are not configured. Run 'aws configure' or set AWS_PROFILE."
ACCOUNT_ID="$(aws sts get-caller-identity --query Account --output text)"
log "Account ${ACCOUNT_ID}, Region ${AWS_REGION}, Stack ${STACK_NAME}, PrivateLink ${ENABLE_PRIVATE_LINK}"

log "Validating the CloudFormation template"
aws cloudformation validate-template \
  --template-body "file://${PROJECT_ROOT}/infra/private-voice-benchmark.yaml" >/dev/null

log "Deploying CloudFormation stack"
aws cloudformation deploy \
  --stack-name "${STACK_NAME}" \
  --template-file "${PROJECT_ROOT}/infra/private-voice-benchmark.yaml" \
  --capabilities CAPABILITY_NAMED_IAM \
  --parameter-overrides "EnablePrivateLink=${ENABLE_PRIVATE_LINK}" \
  --tags Project=voice-latency-autopsy \
  --no-fail-on-empty-changeset

BUCKET="$(stack_output ResultsBucketName)"
KMS_KEY_ARN="$(stack_output KmsKeyArn)"
POLICY_ARN="$(stack_output BenchmarkPolicyArn)"

log "Writing ${PROJECT_ROOT}/.env"
cat > "${PROJECT_ROOT}/.env" <<ENV
AWS_REGION=${AWS_REGION}
RESULTS_BUCKET=${BUCKET}
KMS_KEY_ARN=${KMS_KEY_ARN}
S3_PREFIX=voice-latency-autopsy
ERGO_MODEL_ID=us.amazon.ergo-1.0
NOVA_SONIC_MODEL_ID=amazon.nova-2-5-sonic
NOVA_ENDPOINTING=HIGH
POLLY_ENGINE=neural
ENV

log "Creating Python virtual environment"
cd "${PROJECT_ROOT}"
python3 -m venv .venv
# shellcheck disable=SC1091
source .venv/bin/activate
python -m pip install --quiet --upgrade pip
python -m pip install --quiet -r requirements.txt
# amazon-transcribe pins awscrt~=0.26.1, which conflicts with the HTTP/2 CRT transport
# required by aws-sdk-bedrock-runtime. Install it without dependencies; it works on awscrt 0.38.x.
python -m pip install --quiet --no-deps "amazon-transcribe==0.6.4"
python - <<'PY'
import boto3, amazon_transcribe, matplotlib  # noqa: F401
from aws_sdk_bedrock_runtime.aio.client import AsyncBedrockRuntimeClient  # noqa: F401
from smithy_http.aio.crt import AWSCRTHTTPClient  # noqa: F401
print("Python dependencies import cleanly.")
PY

log "Stack outputs"
aws cloudformation describe-stacks --stack-name "${STACK_NAME}" \
  --query "Stacks[0].Outputs[].{Key:OutputKey,Value:OutputValue}" --output table

cat <<NEXT

Next steps:
  1. If you are not an administrator, attach the benchmark policy to your IAM user or role:
       ${POLICY_ARN}
  2. Make sure Amazon Nova 2.5 Sonic and Amazon Ergo are available in Amazon Bedrock (us-east-1).
  3. Run the benchmark:
       bash scripts/run_benchmark.sh
  4. Clean up when you are done:
       bash scripts/teardown.sh
NEXT
