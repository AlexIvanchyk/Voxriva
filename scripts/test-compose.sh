#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

export VOXRIVA_TEST_PROJECT="voxriva-test-$$"
export VOXRIVA_MAILPIT_PORT="${VOXRIVA_TEST_MAILPIT_PORT:-18025}"
export VOXRIVA_PORT="${VOXRIVA_TEST_PORT:-18080}"
export VOXRIVA_TEST_EMAIL="admin@example.test"
VOXRIVA_TEST_PASSWORD="$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')"
export VOXRIVA_TEST_PASSWORD
export VOXRIVA_TEST_URL="http://127.0.0.1:$VOXRIVA_PORT"

compose=(docker compose -p "$VOXRIVA_TEST_PROJECT")
docker version --format '{{.Server.Version}}' >/dev/null
build_mode=--build
if [[ -n ${VOXRIVA_TEST_APP_IMAGE:-} ]]; then
    docker image inspect "$VOXRIVA_TEST_APP_IMAGE" >/dev/null
    separator=${COMPOSE_PATH_SEPARATOR:-:}
    export COMPOSE_FILE="${COMPOSE_FILE:-$PWD/compose.yaml}$separator$PWD/.github/compose.e2e-image.yaml"
    build_mode=--no-build
fi
timing() {
    printf -- '- %s — %ss\n' "$1" "$2" | tee -a "${GITHUB_STEP_SUMMARY:-/dev/null}"
}
# shellcheck disable=SC2317,SC2329 # Invoked by the EXIT trap.
cleanup() {
    result=$?
    if (( result != 0 )); then
        "${compose[@]}" ps -a >&2 || true
        "${compose[@]}" logs --tail=50 >&2 || true
    fi
    "${compose[@]}" down --volumes --remove-orphans
}
trap cleanup EXIT
start=$SECONDS
"${compose[@]}" up "$build_mode" --detach --wait --wait-timeout 120

for (( attempt=0; attempt<45; attempt++ )); do
    if curl --silent --fail --output /dev/null "$VOXRIVA_TEST_URL/health/ready"; then
        python3 -c 'import json, os; print(json.dumps({"email": os.environ["VOXRIVA_TEST_EMAIL"], "password": os.environ["VOXRIVA_TEST_PASSWORD"]}))' |
            "${compose[@]}" exec -T api python -c 'import asyncio, sys; from backend.app.features.identity.bootstrap import bootstrap; from backend.app.features.identity.schemas import NewAccount; from backend.app.infrastructure.settings import Settings; asyncio.run(bootstrap(Settings().database_url, NewAccount.model_validate_json(sys.stdin.read())))'
        timing 'Compose and administrator startup' "$((SECONDS - start))"
        start=$SECONDS
        result=0
        npm --prefix frontend run test:e2e -- "$@" || result=$?
        timing 'Playwright' "$((SECONDS - start))"
        exit "$result"
    fi
    sleep 2
done
echo "The test stack did not become ready at $VOXRIVA_TEST_URL." >&2
exit 1
