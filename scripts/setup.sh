#!/usr/bin/env bash
# One-command setup: a resource group, one Azure AI account and the model deployments.
# No Search service, no storage, no compute: nothing here bills while idle.
set -euo pipefail
cd "$(dirname "$0")/.."

LOCATION=eastus2 SUBSCRIPTION="" YES=0
while [ $# -gt 0 ]; do
  case "$1" in
    --subscription) SUBSCRIPTION="$2"; shift 2 ;;
    --location) LOCATION="$2"; shift 2 ;;
    --yes) YES=1; shift ;;
    *) echo "usage: setup.sh [--subscription ID_OR_NAME] [--location REGION] [--yes]" >&2; exit 2 ;;
  esac
done

[ -e .finops.env ] && { echo ".finops.env exists. Run scripts/teardown.sh first." >&2; exit 1; }
SUBSCRIPTION=$(az account show ${SUBSCRIPTION:+--subscription "$SUBSCRIPTION"} --query id -o tsv)
SUB_NAME=$(az account show --subscription "$SUBSCRIPTION" --query name -o tsv)
SUFFIX=$(python3 -c 'import secrets; print(secrets.token_hex(3))')
RG="rg-ai-finops-$SUFFIX"
ACCOUNT="ai-finops-$SUFFIX"
DEPLOYMENTS=$(python3 -m finops deployments)

cat <<PLAN
This will create, in subscription "$SUB_NAME", region $LOCATION:
  resource group  $RG
  AI account      $ACCOUNT (keys disabled)
  role            Cognitive Services OpenAI User, for you, on that account
  deployments     $(echo "$DEPLOYMENTS" | cut -f1 | tr '\n' ' ')(GlobalStandard, pay per token)
There is no standing charge. A run bills tokens, capped by max_cost_usd in workload.toml.
PLAN
if [ "$YES" != 1 ]; then
  read -r -p "Create these? [y/N] " answer
  [ "$answer" = y ] || { echo "Cancelled."; exit 1; }
fi

# Written first, so teardown works even if a later step fails.
cat > .finops.env <<ENV
FINOPS_SUBSCRIPTION=$SUBSCRIPTION
FINOPS_RG=$RG
FINOPS_ACCOUNT=$ACCOUNT
FINOPS_LOCATION=$LOCATION
FINOPS_ENDPOINT=https://$ACCOUNT.openai.azure.com
ENV

az group create --subscription "$SUBSCRIPTION" -n "$RG" -l "$LOCATION" --tags created-by=ai-finops-agent -o none
ACCOUNT_ID=$(az cognitiveservices account create --subscription "$SUBSCRIPTION" -g "$RG" -n "$ACCOUNT" \
  -l "$LOCATION" --kind AIServices --sku S0 --custom-domain "$ACCOUNT" --yes --query id -o tsv)
az resource update --ids "$ACCOUNT_ID" --set properties.disableLocalAuth=true -o none
az role assignment create --assignee-object-id "$(az ad signed-in-user show --query id -o tsv)" \
  --assignee-principal-type User --role "Cognitive Services OpenAI User" --scope "$ACCOUNT_ID" -o none

while IFS=$'\t' read -r deployment model version capacity; do
  echo "Deploying $deployment..."
  az cognitiveservices account deployment create --subscription "$SUBSCRIPTION" -g "$RG" -n "$ACCOUNT" \
    --deployment-name "$deployment" --model-name "$model" --model-version "$version" \
    --model-format OpenAI --sku-name GlobalStandard --sku-capacity "$capacity" -o none
done <<< "$DEPLOYMENTS"

echo "Done. Role assignments can take a few minutes to apply. Next: scripts/run.sh"
