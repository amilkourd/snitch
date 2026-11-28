#!/usr/bin/env bash
# Wait for a distil job (distil-cli references/execution/cli.md § Wait for a job).
# Usage: bash model/poll.sh <dataset|teacher-evaluation|slm|deployment> <id> [minutes]
group=$1
id=$2
minutes=${3:-8}
field=status
if [ "$group" = deployment ]; then
  field=deployment_status
fi
for attempt in $(seq 1 "$minutes"); do
  status=$(distil "$group" status --output json "$id" 2>/dev/null | jq -r ".$field // empty" 2>/dev/null)
  case "$status" in
    JOB_SUCCESS) echo "$status"; exit 0 ;;
    JOB_FAILURE|JOB_STOPPED) echo "$status"; exit 1 ;;
  esac
  sleep 60
done
echo "${status:-no status read}: still running after $minutes minutes"
exit 2
