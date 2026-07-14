#!/bin/bash
# Push the local (working) Oura token from ../oura_token.json into the worker's
# TOKENS KV namespace, adding the expires_at field the worker expects.
# Requires: npx wrangler login (once) before running.
set -e
cd "$(dirname "$0")"

TOKEN_JSON=$(python3 - <<'EOF'
import json, time
t = json.load(open('../oura_token.json'))
# Conservative expiry so the worker refreshes soon and owns rotation from then on
t['expires_at'] = time.time() + 3600
print(json.dumps(t))
EOF
)

npx wrangler kv key put oura_token "$TOKEN_JSON" \
  --namespace-id c32faee297324dd9a873dcef3a02a5ea --remote

echo "Done - verify with: curl -s https://oura-webhook.abdur-raheem.com/debug"
