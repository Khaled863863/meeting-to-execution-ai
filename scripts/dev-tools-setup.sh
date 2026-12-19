#!/usr/bin/env bash
# Reproducible setup of OPTIONAL developer tooling (not application dependencies).
# Reviewed 2026-12-19. Safe to re-run. Installs only into $HOME (no sudo, no global hooks).
set -euo pipefail
export PATH="$HOME/.local/bin:$HOME/.bun/bin:$PATH"
mkdir -p "$HOME/.local/bin"
SCRATCH="$(mktemp -d)"

# 1) RTK (Rust Token Killer) - Apache-2.0 "oss" edition, checksum-verified release binary.
#    We do NOT run `rtk init -g` (global hook that silently rewrites every shell command);
#    prefix commands explicitly instead: `rtk git log`, `rtk pytest`, `rtk npm run build`.
if ! command -v rtk >/dev/null; then
  git clone -q --depth 1 https://github.com/rtk-ai/rtk "$SCRATCH/rtk"
  V=$(git ls-remote --tags --sort=-v:refname https://github.com/rtk-ai/rtk 'v*' | grep -v '\^{}' | head -1 | sed 's#.*refs/tags/##')
  RTK_VERSION="$V" RTK_EDITION=oss sh "$SCRATCH/rtk/install.sh"
fi
rtk --version

# 2) Graphify - local tree-sitter code graph (no LLM/API key needed for code).
if ! command -v graphify >/dev/null; then
  python3 -m venv "$HOME/.local/graphify-venv"
  "$HOME/.local/graphify-venv/bin/pip" install -q graphifyy
  ln -sf "$HOME/.local/graphify-venv/bin/graphify" "$HOME/.local/bin/graphify"
fi
graphify update "$(dirname "$0")/.." >/dev/null && echo "graphify: graph built in graphify-out/"

# 3) GBrain - keyless PGLite memory (keyword search; no embeddings, no hooks, no MCP wiring).
if ! command -v gbrain >/dev/null && command -v bun >/dev/null; then
  git clone -q --depth 1 --branch stable https://github.com/garrytan/gbrain.git "$HOME/gbrain"
  (cd "$HOME/gbrain" && bun install && bun link)
  gbrain init --pglite --no-embedding
fi
command -v gbrain >/dev/null && gbrain --version || echo "gbrain skipped (bun missing)"
rm -rf "$SCRATCH"
