#!/usr/bin/env bash
set -euo pipefail
script_dir=$(cd "$(dirname "$0")" && pwd)
archive=$(realpath "${1:?operator archive required}")
image=${2:?exact application image ID required}
mcp_image=${3:?exact MCP image ID required}
[[ "$image" =~ ^sha256:[a-f0-9]{64}$ && "$mcp_image" =~ ^sha256:[a-f0-9]{64}$ ]]
work=$(mktemp -d)
mcp_container="voxriva-operator-candidate-mcp-$$"
cleanup() {
    docker rm --force "$mcp_container" >/dev/null 2>&1 || true
    if [[ -n ${operator:-} && -f "$operator/scripts/example.py" ]]; then
        (cd "$operator" && python3 scripts/example.py remove --name release-candidate) || true
    fi
    rm -rf "$work"
}
trap cleanup EXIT
tar -xzf "$archive" -C "$work"
operator=$(find "$work" -mindepth 1 -maxdepth 1 -type d)
cd "$operator"
sha256sum --check SHA256SUMS
[[ ! -e Dockerfile && ! -d backend && ! -d frontend && ! -d .git ]]
docker image inspect "$mcp_image" --format '{{.Os}}/{{.Architecture}}' | grep -Fx "${DOCKER_DEFAULT_PLATFORM:?}"
docker compose --env-file deploy/production.env.example \
    -f compose.production.yaml -f compose.mcp.production.yaml config --format json > "$work/production.json"
python3 - "$work/production.json" <<'PY'
import json
import sys
from pathlib import Path

services = json.loads(Path(sys.argv[1]).read_text())["services"]
distribution = json.loads(Path("distribution.json").read_text())
for service in ("api", "email-worker", "push-worker", "relay", "migrate"):
    assert services[service]["image"] == distribution["application_image"], service
assert services["mcp"]["image"] == distribution["mcp_image"]
assert all("build" not in services[service] for service in ("api", "mcp"))
print("Bundled production Compose resolves both exact distribution references.")
PY
python3 scripts/example.py --name release-candidate --image "$image"
# Repeating startup must verify the same notification instead of sending again.
python3 scripts/example.py --name release-candidate --image "$image"
python3 - <<'PY'
import json
from pathlib import Path
p = Path('output/example/release-candidate/verification.json')
evidence = json.loads(p.read_text())
assert evidence['status'] == 'sent' and evidence['inline_images'] == 2
assert evidence['image_bytes_match'] and evidence['mailpit_receipts'] == 1
print('Source-free operator candidate: SMTP receipt, inline images and idempotent repeat verified.')
PY
docker run --detach --rm --name "$mcp_container" --network voxriva-example-release-candidate_default \
    --read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges:true \
    -e VOXRIVA_MCP_API_URL=http://api:8000 -e VOXRIVA_MCP_PUBLIC_URL=http://127.0.0.1:8001/mcp \
    "$mcp_image"
for attempt in {1..30}; do
    if docker exec "$mcp_container" python -c "import http.client; c=http.client.HTTPConnection('127.0.0.1',8001,timeout=2); c.request('GET','/mcp'); assert c.getresponse().status == 401"; then
        break
    fi
    [[ "$attempt" != 30 ]] || exit 1
    sleep 2
done
docker exec -i "$mcp_container" python -c "$(cat "$script_dir/consumer_mcp_smoke.py")" \
    < output/example/release-candidate/state.json
