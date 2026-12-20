#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Fail if any tracked file still uses the project's former names.
# Patterns use character classes so this file does not contain the names it looks for.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"

self="scripts/check_branding.sh"
named='n[i]yam($|[^i])|v[e]rdy|o[c]eaneering|d[e]ep ?thought|d[t]i\.ai'

hits=$(git ls-files -z | grep -zv -e '\.png$' |
       xargs -0 grep -nIE -i "${named}" -- 2>/dev/null || true)

if [[ -n "${hits}" ]]; then
  echo "Former names found:"
  echo "${hits}"
  exit 1
fi
echo "Branding check passed: no former names in tracked files."
