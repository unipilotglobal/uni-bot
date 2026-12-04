#!/usr/bin/env bash
# Prepare the daily kit in a fresh workspace: Python packages, Chromium, Bengali fonts.
set -e
cd "$(dirname "$0")"
pip install -q --break-system-packages -r requirements.txt 2>/dev/null || pip install -q -r requirements.txt
python3 -m playwright install chromium >/dev/null 2>&1 || python3 -m playwright install --with-deps chromium
mkdir -p assets/fonts
if [ ! -f assets/fonts/anek-bangla-bengali-800-normal.woff2 ]; then
  tmp=$(mktemp -d)
  (cd "$tmp" && npm pack -q @fontsource/anek-bangla @fontsource/hind-siliguri >/dev/null && for f in *.tgz; do tar xzf "$f"; mv package "${f%.tgz}"; done)
  for w in 600 700 800; do cp "$tmp"/fontsource-anek-bangla-*/files/anek-bangla-{bengali,latin}-$w-normal.woff2 assets/fonts/; done
  for w in 400 500 600 700; do cp "$tmp"/fontsource-hind-siliguri-*/files/hind-siliguri-{bengali,latin}-$w-normal.woff2 assets/fonts/; done
  rm -rf "$tmp"
fi
echo "kit ready"
