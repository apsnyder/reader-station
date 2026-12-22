#!/bin/sh
# Run at the repository root. No cluster or real credentials needed.
set -eu
chart=deploy/helm/reader-station
base=image=reader-station:local,database.existingSecret=reader-db
render() {
  helm template reader "$chart" --set-string "$base" "$@"
}
reject() {
  if render "$@" >/dev/null 2>&1; then
    echo "Unexpectedly accepted $*" >&2
    exit 1
  fi
}
both_pods() {
  count=$(printf '%s\n' "$manifest" | grep -Fc "$1" || true)
  if [ "$count" -ne 2 ]; then
    echo "Expected '$1' in both deployments, found $count" >&2
    exit 1
  fi
}

helm lint --strict "$chart" --set-string "$base,documents.existingClaim=reader-files"
manifest=$(render --set-string documents.existingClaim=reader-files)
both_pods 'claimName: "reader-files"'
both_pods 'mountPath: /var/lib/reader-station/documents'
both_pods 'name: "reader-db"'
if printf '%s\n' "$manifest" | grep -q 'DOCUMENT_S3_BUCKET'; then exit 1; fi

manifest=$(render --set-string documents.s3Bucket=private,documents.existingSecret=reader-store \
  --set-string auth.mode=oidc,auth.clientId=reader,auth.existingSecret=reader-auth \
  --set-string auth.issuer=https://identity.example.org,publicUrl=https://reader.example.org)
both_pods 'name: DOCUMENT_S3_BUCKET'
both_pods 'name: AWS_SECRET_ACCESS_KEY'
if printf '%s\n' "$manifest" | grep -q 'persistentVolumeClaim'; then exit 1; fi
printf '%s\n' "$manifest" | grep -q 'key: client-secret'

manifest=$(render --set-string documents.s3Bucket=private,serviceAccountName=reader-storage)
both_pods 'serviceAccountName: "reader-storage"'
reject
reject --set-string documents.existingClaim=reader-files,documents.s3Bucket=private
reject --set-string documents.existingClaim=reader-files,documents.existingSecret=reader-store
reject --set-string documents.s3Bucket=private,auth.mode=oidc
echo "Helm rendering checks passed"
