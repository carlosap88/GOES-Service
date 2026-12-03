#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
VERSION=$(git show HEAD:VERSION)
git archive --format=zip --prefix="GOES_Service_$VERSION/" \
    --output="../GOES_Service_$VERSION.zip" HEAD
