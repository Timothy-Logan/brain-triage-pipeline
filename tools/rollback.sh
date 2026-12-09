#!/usr/bin/env bash
# Roll a Cloud Run service back to an earlier revision in seconds (traffic switch, no rebuild).
#
#   tools/rollback.sh triage-model              # back to the revision before the one serving now
#   tools/rollback.sh triage-model <revision>   # to a specific revision
#   tools/rollback.sh triage-model --latest     # undo: send traffic to the newest revision again
#   tools/rollback.sh triage-model --list       # show revisions and which one is serving
set -euo pipefail

SERVICE="${1:?usage: tools/rollback.sh <service> [revision|--latest|--list]}"
TARGET="${2:-}"
REGION="${REGION:-us-central1}"

serving() {
  gcloud run services describe "$SERVICE" --region "$REGION" \
    --format='value(status.traffic[0].revisionName)'
}

revisions() {  # newest first
  gcloud run revisions list --service "$SERVICE" --region "$REGION" \
    --sort-by='~metadata.creationTimestamp' --format='value(metadata.name)'
}

show_version() {
  local url
  url=$(gcloud run services describe "$SERVICE" --region "$REGION" --format='value(status.url)')
  printf 'Serving: %s · checking /health (first request may include a ~20 s cold start)...\n' "$(serving)"
  curl -s --max-time 90 -w '  (HTTP %{http_code} in %{time_total} s)\n' \
    -H "Authorization: Bearer $(gcloud auth print-identity-token)" "$url/health"
}

if [ "$TARGET" = "--list" ]; then
  current=$(serving)
  revisions | head -10 | while read -r rev; do
    [ "$rev" = "$current" ] && echo "* $rev  (serving)" || echo "  $rev"
  done
  exit 0
fi

start=$(date +%s)
if [ "$TARGET" = "--latest" ]; then
  echo "Routing 100% of $SERVICE traffic to the latest revision..."
  gcloud run services update-traffic "$SERVICE" --region "$REGION" --to-latest --quiet >/dev/null
else
  if [ -z "$TARGET" ]; then
    current=$(serving)
    TARGET=$(revisions | awk -v cur="$current" 'found { print; exit } $0 == cur { found = 1 }')
    [ -n "$TARGET" ] || { echo "No revision older than $current"; exit 1; }
    echo "Currently serving: $current"
  fi
  echo "Rolling $SERVICE back to ${TARGET}..."
  gcloud run services update-traffic "$SERVICE" --region "$REGION" --to-revisions "$TARGET=100" --quiet >/dev/null
fi
echo "Done in $(( $(date +%s) - start )) s"
show_version
