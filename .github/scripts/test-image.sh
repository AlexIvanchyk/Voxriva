#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."

operation=${1:?Supply build or load}
role=${2:?Supply the test image role}
directory=${3:?Supply the absolute artifact directory}
revision=${GITHUB_SHA:?Supply the checked-out SHA}
[[ "$directory" = /* && "$revision" =~ ^[0-9a-f]{40}$ && $(git rev-parse HEAD) == "$revision" ]]

case "$role" in
    application) dockerfile=Dockerfile; image_variable=VOXRIVA_TEST_APP_IMAGE ;;
    mcp) dockerfile=Dockerfile.mcp; image_variable=CI_MCP_IMAGE ;;
    *) echo "Unknown test image role: $role" >&2; exit 2 ;;
esac
image="voxriva-${role}:ci-$revision"
archive="$directory/image.tar.zst"

checksums() { (cd "$directory" && shasum -a 256 image.tar.zst image.id); }

verify_identity() {
    local identity id platform built_revision built_role
    identity=$(docker image inspect "$image" --format '{{.Id}} {{.Os}}/{{.Architecture}} {{index .Config.Labels "org.opencontainers.image.revision"}} {{index .Config.Labels "io.voxriva.ci.image-role"}}')
    read -r id platform built_revision built_role <<< "$identity"
    if [[ ! "$id" =~ ^sha256:[0-9a-f]{64}$ || "$platform" != linux/amd64 || "$built_revision" != "$revision" || "$built_role" != "$role" ]]; then
        echo "The test image identity does not match linux/amd64 $role at $revision." >&2
        return 1
    fi
    printf '%s\n' "$id"
}

timing() {
    local stage=$1 elapsed=$2 bytes=$3
    printf -- '- %s test image %s — %ss (%s archive bytes)\n' "$role" "$stage" "$elapsed" "$bytes" |
        tee -a "${GITHUB_STEP_SUMMARY:-/dev/null}"
}

start=$SECONDS
case "$operation" in
    build)
        mkdir -p "$directory"
        docker build --platform linux/amd64 -f "$dockerfile" -t "$image" \
            --build-arg "REVISION=$revision" --label "io.voxriva.ci.image-role=$role" .
        build_seconds=$((SECONDS - start))
        start=$SECONDS
        verify_identity > "$directory/image.id"
        docker image save "$image" | zstd -q -1 -T2 -o "$archive"
        checksums > "$directory/SHA256SUMS"
        bytes=$(wc -c < "$archive")
        timing build "$build_seconds" "$bytes"
        timing 'export and checksum' "$((SECONDS - start))" "$bytes"
        ;;
    load)
        actual_checksums=$(checksums)
        if [[ "$actual_checksums" != "$(cat "$directory/SHA256SUMS")" ]]; then
            echo 'The test image archive or identity checksum differs from the original.' >&2
            exit 1
        fi
        docker image load --input "$archive"
        loaded_id=$(verify_identity)
        if [[ "$loaded_id" != "$(cat "$directory/image.id")" ]]; then
            echo 'The loaded image ID differs from the exported test image.' >&2
            exit 1
        fi
        printf '%s=%s\n' "$image_variable" "$image" >> "${GITHUB_ENV:?Supply the environment output file}"
        timing 'verify and load' "$((SECONDS - start))" "$(wc -c < "$archive")"
        ;;
    *) echo "Unknown test image operation: $operation" >&2; exit 2 ;;
esac
