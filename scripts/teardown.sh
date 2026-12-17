#!/usr/bin/env bash
# One-command teardown: deletes and purges only what setup.sh created.
set -euo pipefail
cd "$(dirname "$0")/.."

[ -e .finops.env ] || { echo "No .finops.env: nothing recorded to tear down."; exit 0; }
# shellcheck disable=SC1091
source .finops.env

if [ "$(az group exists --subscription "$FINOPS_SUBSCRIPTION" -n "$FINOPS_RG")" = true ]; then
  tag=$(az group show --subscription "$FINOPS_SUBSCRIPTION" -n "$FINOPS_RG" --query 'tags."created-by"' -o tsv)
  [ "$tag" = ai-finops-agent ] || { echo "$FINOPS_RG was not created by this tool. Not deleting." >&2; exit 1; }
  if [ "${1:-}" != --yes ]; then
    read -r -p "Delete resource group $FINOPS_RG and purge $FINOPS_ACCOUNT? [y/N] " answer
    [ "$answer" = y ] || { echo "Cancelled."; exit 1; }
  fi
  az group delete --subscription "$FINOPS_SUBSCRIPTION" -n "$FINOPS_RG" --yes
fi
# A deleted AI account is only soft-deleted until purged.
if az cognitiveservices account show-deleted --subscription "$FINOPS_SUBSCRIPTION" \
     -g "$FINOPS_RG" -n "$FINOPS_ACCOUNT" -l "$FINOPS_LOCATION" -o none 2>/dev/null; then
  az cognitiveservices account purge --subscription "$FINOPS_SUBSCRIPTION" \
    -g "$FINOPS_RG" -n "$FINOPS_ACCOUNT" -l "$FINOPS_LOCATION"
fi
rm .finops.env
echo "Removed. Local run results in runs/ were kept."
