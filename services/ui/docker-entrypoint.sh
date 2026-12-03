#!/bin/sh
set -eu

cat <<EOF > /usr/share/nginx/html/env-config.js
window.__ENV__ = {
  GATEWAY_URL: "${GATEWAY_URL:-}",
  ORCHESTRATOR_URL: "${ORCHESTRATOR_URL:-}",
  AGENTOPS_URL: "${AGENTOPS_URL:-}",
  CRITIC_URL: "${CRITIC_URL:-}"
};
EOF

exec nginx -g "daemon off;"
