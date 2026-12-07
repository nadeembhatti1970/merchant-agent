#!/usr/bin/env bash
set -euo pipefail

# Create or update the Kubernetes Secret used by the merchant-agent Helm chart.
# Only runtime credentials are copied from .env; non-secret MERCHANT_AGENT_*
# settings belong in the chart values. Docker Hub and GitHub tokens are NOT
# runtime credentials: they are GitHub repository secrets consumed by Actions,
# and are deliberately not accepted by this script. This mirrors the
# TradingAgents secret script.
#
# Expected keys in .env (all optional, at least one non-empty):
#   MERCHANT_AGENT_API_TOKEN   optional bearer token for /api/v1
#   API_TOKEN                  accepted alias for the same token
#   OPENROUTER_API_KEY         OpenRouter key (conventional name)
#   MERCHANT_AGENT_OPENROUTER_API_KEY  accepted prefixed alias
#   EBAY_*, AMAZON_*, ETSY_*, ALIEXPRESS_*, TEMU_*, ONBUY_*, STOCKX_*, REVERB_*,
#   MERCADOLIBRE_*, RAKUTEN_*, ALLEGRO_*  live adapter credentials, if enabled
#
# A value of the form ${OTHER_KEY} is replaced with OTHER_KEY's earlier value.

project_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
env_file="$project_dir/.env"
namespace="merchant-agent"
secret_name="merchant-agent-secrets"
context=""

usage() {
  cat <<'EOF'
Create or update the merchant-agent Kubernetes Secret from runtime credentials in .env.

Only runtime API/LLM and live-adapter credentials are copied. Docker Hub and
GitHub tokens must be set as GitHub repository secrets for Actions and are never
read by this script. At least
one runtime credential must have a value.

Usage: ./create-k8s-secret.sh [--context NAME] [--env-file PATH] [--namespace NAME] [--secret-name NAME]
Defaults: .env, namespace "merchant-agent", secret "merchant-agent-secrets".
EOF
}

while (($#)); do
  case "$1" in
    --context)
      (($# >= 2)) || { echo "Missing value for --context" >&2; exit 2; }
      context="$2"
      shift 2
      ;;
    --env-file)
      (($# >= 2)) || { echo "Missing value for --env-file" >&2; exit 2; }
      env_file="$2"
      shift 2
      ;;
    --namespace)
      (($# >= 2)) || { echo "Missing value for --namespace" >&2; exit 2; }
      namespace="$2"
      shift 2
      ;;
    --secret-name)
      (($# >= 2)) || { echo "Missing value for --secret-name" >&2; exit 2; }
      secret_name="$2"
      shift 2
      ;;
    --help|-h)
      usage
      exit 0
      ;;
    *)
      echo "Unknown argument: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

if [[ ! -f "$env_file" ]]; then
  echo "Environment file not found: $env_file" >&2
  exit 1
fi

if ! command -v kubectl >/dev/null 2>&1; then
  echo "kubectl is required but was not found in PATH." >&2
  exit 1
fi

umask 077
secret_env="$(mktemp)"
trap 'rm -f "$secret_env"' EXIT

awk '
  BEGIN {
    count = split("MERCHANT_AGENT_API_TOKEN API_TOKEN OPENROUTER_API_KEY MERCHANT_AGENT_OPENROUTER_API_KEY EBAY_CLIENT_ID EBAY_CLIENT_SECRET EBAY_REFRESH_TOKEN AMAZON_LWA_CLIENT_ID AMAZON_LWA_CLIENT_SECRET AMAZON_REFRESH_TOKEN AMAZON_SELLER_ID AMAZON_AWS_ACCESS_KEY_ID AMAZON_AWS_SECRET_ACCESS_KEY AMAZON_AWS_REGION ALIEXPRESS_APP_KEY ALIEXPRESS_APP_SECRET ALIEXPRESS_ACCESS_TOKEN TEMU_APP_KEY TEMU_APP_SECRET TEMU_ACCESS_TOKEN ONBUY_API_KEY ONBUY_API_SECRET ETSY_KEYSTRING ETSY_SHARED_SECRET ETSY_REFRESH_TOKEN ETSY_SHOP_ID STOCKX_API_KEY STOCKX_API_SECRET REVERB_ACCESS_TOKEN MERCADOLIBRE_CLIENT_ID MERCADOLIBRE_CLIENT_SECRET MERCADOLIBRE_REFRESH_TOKEN RAKUTEN_SERVICE_SECRET RAKUTEN_LICENSE_KEY ALLEGRO_CLIENT_ID ALLEGRO_CLIENT_SECRET ALLEGRO_REFRESH_TOKEN", keys, " ")
    for (i = 1; i <= count; i++) allowed[keys[i]] = 1
  }
  {
    line = $0
    sub(/\r$/, "", line)
    if (line ~ /^[[:space:]]*($|#)/) next

    separator = index(line, "=")
    if (!separator) next
    key = substr(line, 1, separator - 1)
    gsub(/^[[:space:]]+|[[:space:]]+$/, "", key)
    if (!(key in allowed)) next

    if (key in seen) {
      printf "Duplicate %s entry in environment file.\n", key > "/dev/stderr"
      failed = 1
      next
    }

    value = substr(line, separator + 1)
    raw[key] = value
    if (match(value, /^\$\{[A-Z_0-9]+\}$/)) {
      ref = substr(value, 3, length(value) - 3)
      if (!(ref in raw) || raw[ref] == "") {
        printf "%s references %s, which has no earlier value.\n", key, ref > "/dev/stderr"
        failed = 1
        next
      }
      value = raw[ref]
    }
    if (value == "") next
    if (value ~ /^["\047]/) {
      printf "%s must use an unquoted KEY=value entry for Kubernetes env-file format.\n", key > "/dev/stderr"
      failed = 1
      next
    }

    print key "=" value
    seen[key] = 1
    written++
  }
  END {
    if (!failed && !written) {
      print "No supported credentials with values found in the environment file." > "/dev/stderr"
      failed = 1
    }
    if (failed) exit 1
  }
' "$env_file" > "$secret_env"

kubectl_args=()
[[ -n "$context" ]] && kubectl_args+=(--context "$context")

kubectl "${kubectl_args[@]}" create namespace "$namespace" --dry-run=client -o yaml |
  kubectl "${kubectl_args[@]}" apply -f -

kubectl "${kubectl_args[@]}" -n "$namespace" create secret generic "$secret_name" \
  --from-env-file="$secret_env" \
  --dry-run=client -o yaml |
  kubectl "${kubectl_args[@]}" apply -f -

echo "Applied secret ${namespace}/${secret_name}."
