#!/usr/bin/env bash
# Build the four images for the NAS (linux/amd64), push them to GitHub's registry, tag the commit.
#
#   ./src/deployments/release.sh 0.1.0
#
# One-time setup on the laptop:
#   - install OrbStack (or Docker Desktop)
#   - docker login ghcr.io -u <github user>   with a token that has the write:packages permission
#   - export GITHUB_OWNER=<github user, lower case>
set -euo pipefail

VERSION="${1:?Usage: release.sh <version>, e.g. 0.1.0}"
: "${GITHUB_OWNER:?Set GITHUB_OWNER to your GitHub user name (lower case)}"

cd "$(git rev-parse --show-toplevel)"

if [ -n "$(git status --porcelain)" ]; then
    echo "Commit your changes first: an image must come from a commit you can get back to." >&2
    exit 1
fi

for service in collector gateway api dashboard; do
    image="ghcr.io/${GITHUB_OWNER}/quant-${service}:${VERSION}"
    echo "Building and pushing ${image}"
    docker buildx build --platform linux/amd64 \
        -f "src/deployments/${service}/Dockerfile" \
        -t "${image}" --push .
done

git tag "v${VERSION}"
echo "Done. Tagged v${VERSION}. On the NAS: set version ${VERSION} in all four image lines of docker-compose.yml and recreate the project."
