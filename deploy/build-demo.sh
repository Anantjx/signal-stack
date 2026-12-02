#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."
mkdir -p _site/reports
cp site/index.html site/styles.css demo/signal-stack-demo.webm _site/
cp demo/reports/*.pdf demo/reports/*.md _site/reports/
