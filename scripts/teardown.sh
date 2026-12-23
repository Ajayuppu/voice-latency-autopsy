#!/usr/bin/env bash
# Delete every resource created by deploy.sh, in the right order.
#
#   bash scripts/teardown.sh
#   KEEP_KEY=true bash scripts/teardown.sh   # keep the KMS key (it is still scheduled for deletion by the stack)
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"

require_cmd aws

if ! aws cloudformation describe-stacks --stack-name "${STACK_NAME}" >/dev/null 2>&1; then
  log "Stack ${STACK_NAME} does not exist. Nothing to delete."
  exit 0
fi

BUCKET="$(stack_output ResultsBucketName || true)"
if [ -n "${BUCKET}" ] && [ "${BUCKET}" != "None" ]; then
  log "Emptying s3://${BUCKET} (current objects, versions and delete markers)"
  aws s3 rm "s3://${BUCKET}" --recursive >/dev/null || true
  # Harmless when versioning was never enabled.
  python3 - "${BUCKET}" "${AWS_REGION}" <<'PY' || true
import json, subprocess, sys
bucket, region = sys.argv[1], sys.argv[2]
out = subprocess.run(
    ["aws", "s3api", "list-object-versions", "--bucket", bucket, "--region", region, "--output", "json"],
    capture_output=True, text=True, check=False,
).stdout
data = json.loads(out or "{}")
objs = [{"Key": o["Key"], "VersionId": o["VersionId"]} for k in ("Versions", "DeleteMarkers") for o in data.get(k, [])]
for i in range(0, len(objs), 1000):
    subprocess.run(
        ["aws", "s3api", "delete-objects", "--bucket", bucket, "--region", region,
         "--delete", json.dumps({"Objects": objs[i:i + 1000], "Quiet": True})],
        check=False,
    )
print(f"Removed {len(objs)} object versions/delete markers.")
PY
  aws s3 rm "s3://${BUCKET}" --recursive >/dev/null || true
fi

log "Deleting CloudFormation stack ${STACK_NAME}"
aws cloudformation delete-stack --stack-name "${STACK_NAME}"
aws cloudformation wait stack-delete-complete --stack-name "${STACK_NAME}" \
  || die "Stack deletion failed. Check the CloudFormation console Events tab."

log "Verifying that nothing is left"
LEFT=0
if aws cloudformation describe-stacks --stack-name "${STACK_NAME}" >/dev/null 2>&1; then
  warn "Stack ${STACK_NAME} still exists."; LEFT=1
fi
if [ -n "${BUCKET}" ] && [ "${BUCKET}" != "None" ] && aws s3api head-bucket --bucket "${BUCKET}" >/dev/null 2>&1; then
  warn "Bucket ${BUCKET} still exists."; LEFT=1
fi
if aws ec2 describe-vpc-endpoints --filters "Name=tag:aws:cloudformation:stack-name,Values=${STACK_NAME}" \
  --query "VpcEndpoints[?State!='deleted'].VpcEndpointId" --output text | grep -q vpce-; then
  warn "VPC endpoints from the stack still exist."; LEFT=1
fi

cd "${PROJECT_ROOT}"
rm -f .env
if [ "${LEFT}" -eq 0 ]; then
  log "Teardown complete. The KMS key is scheduled for deletion (7-day pending window)."
else
  die "Some resources remain. Review the warnings above."
fi
