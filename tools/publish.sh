#!/usr/bin/env bash
# Build and publish each channel whose mods moved since its last release.
#   mainline: each mod's newest version tag; a dated release, marked Latest,
#             the newest 10 kept; skipped until a mod has a version tag
#   dev:      one prerelease tagged dev, replaced on each build
# Env: CHANNEL (both|mainline|dev), FORCE (true|false), GH_TOKEN, SECRETS_JSON.
set -euo pipefail

name=$(python3 -c "import json; print(json.load(open('mods.json'))['name'])")
case "${CHANNEL:-both}" in
  both) channels="mainline dev" ;;
  *)    channels="$CHANNEL" ;;
esac

fingerprint_of() {  # the fingerprint in a release's notes; no argument = Latest
  gh release view ${1:+"$1"} --json body -q .body 2>/dev/null |
    sed -n 's/.*fingerprint: \([0-9a-f]\{64\}\).*/\1/p' || true
}

for ch in $channels; do
  now=$(python3 build.py --channel "$ch" --check)
  if [ "$now" = none ]; then
    echo "$ch: no mod has a release yet"
    continue
  fi
  if [ "$ch" = mainline ]; then prev=$(fingerprint_of); else prev=$(fingerprint_of dev); fi
  if [ "$now" = "$prev" ] && [ "${FORCE:-false}" != true ]; then
    echo "$ch: no mod changed since the last release"
    continue
  fi

  python3 build.py --channel "$ch" --out "dist/$ch"
  stamp=$(date -u '+%Y-%m-%d %H:%M UTC')
  if [ "$ch" = mainline ]; then
    gh release create "mainline-$(date -u +%Y.%m.%d-%H%M)" \
      "dist/$ch/$name.zip" dist/"$ch"/pk3/*.pk3 \
      --title "$name $stamp" --notes-file "dist/$ch/notes.md" --latest
    gh release list --limit 200 --json tagName -q '.[].tagName' |
      grep '^mainline-' | tail -n +11 |
      while read -r old; do gh release delete "$old" --yes --cleanup-tag; done
  else
    gh release delete dev --yes --cleanup-tag 2>/dev/null || true
    gh release create dev \
      "dist/$ch/$name-dev.zip" dist/"$ch"/pk3/*.pk3 \
      --title "$name dev $stamp" --notes-file "dist/$ch/notes.md" \
      --prerelease --latest=false
  fi
  echo "$ch: published"
done
