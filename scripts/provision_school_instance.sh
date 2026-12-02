#!/usr/bin/env bash
# Provision a new per-school AssessApp Docker project (MAT multi-instance).
# Usage: ./scripts/provision_school_instance.sh <slug> "<School Name>"
set -euo pipefail

SLUG="${1:-}"
SCHOOL_NAME="${2:-}"

if [[ -z "$SLUG" || -z "$SCHOOL_NAME" ]]; then
  echo "Usage: $0 <instance-slug> \"<School Name>\""
  echo "Example: $0 academy-c \"Academy C School\""
  exit 1
fi

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TARGET="${ROOT}/instances/${SLUG}"

if [[ -d "$TARGET" ]]; then
  echo "Instance directory already exists: $TARGET"
  exit 1
fi

mkdir -p "$TARGET"
cat > "${TARGET}/.env.example" <<EOF
# Copy to .env and fill secrets before docker compose up
COMPOSE_PROJECT_NAME=assessapp-${SLUG}
POSTGRES_DB=assessapp_${SLUG//-/_}
POSTGRES_USER=assessapp
POSTGRES_PASSWORD=CHANGE_ME
DJANGO_SECRET_KEY=CHANGE_ME
ALLOWED_HOSTS=${SLUG}.assess.example
CSRF_TRUSTED_ORIGINS=https://${SLUG}.assess.example
ASSESSAPP_INSTANCE_SLUG=${SLUG}
ASSESSAPP_SCHOOL_NAME=${SCHOOL_NAME}
EOF

cat > "${TARGET}/README.md" <<EOF
# AssessApp instance: ${SLUG}

School: **${SCHOOL_NAME}**

1. Copy \`.env.example\` → \`.env\` and set secrets / hostnames.
2. From the repo root, point compose at this env (or symlink):

   \`\`\`bash
   export COMPOSE_PROJECT_NAME=assessapp-${SLUG}
   cp instances/${SLUG}/.env .env   # or merge carefully if sharing a host
   docker compose up -d --build
   \`\`\`

3. Create an SLT user, then open Setup → School settings:
   - Organisation name: ${SCHOOL_NAME}
   - Instance slug: ${SLUG}
4. Follow \`docs/ONBOARDING.md\`.
5. For MAT roll-up: \`docker compose exec web python manage.py export_trust_snapshot\`

See \`docs/MAT_DEPLOYMENT.md\` and \`docs/COMMERCIAL.md\`.
EOF

echo "Created ${TARGET}"
echo "Next: edit ${TARGET}/.env.example → .env, deploy, set School settings."
