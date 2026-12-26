#!/usr/bin/env bash
# Builds M2E-Hackathon-Edition.zip: a self-contained Windows x64 package (bundled Python + Node, no install).
# Runs on Linux. Needs: network access to api.nuget.org, nodejs.org, pypi.org; node/npm; python3 + pip; zip;
# x86_64-w64-mingw32-gcc (apt: gcc-mingw-w64-x86-64). Free tools only, nothing is uploaded anywhere.
#
#   packaging/hackathon-edition/build.sh                 -> dist/M2E-Hackathon-Edition.zip (Windows)
#   TARGET=linux packaging/hackathon-edition/build.sh    -> same layout using this machine's Python/Node (for testing)
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
TARGET="${TARGET:-windows}"
WORK="${WORK:-$REPO/packaging/hackathon-edition/.work}"
DIST="${DIST:-$REPO/packaging/hackathon-edition/dist}"
NAME="M2E-Hackathon-Edition"
PY_VER="3.12.10"           # official CPython build, NuGet package "python"
NODE_VER="v22.24.0"        # Node.js LTS line
BACKEND_PORT=47610         # must match app/launcher/m2e_launcher.py
HOSTPY="${HOSTPY:-python3}"

PKG="$WORK/$TARGET/$NAME"
DL="$WORK/downloads"
rm -rf "$PKG"; mkdir -p "$PKG" "$DL" "$DIST"
echo "== target: $TARGET -> $PKG"

# ------------------------------------------------------------------ web interface (Next.js standalone bundle)
echo "== building web interface"
(
  cd "$REPO/frontend"
  [ -d node_modules ] || npm ci --no-audit --no-fund
  NEXT_OUTPUT=standalone BACKEND_URL="http://127.0.0.1:$BACKEND_PORT" NEXT_TELEMETRY_DISABLED=1 npx next build >"$WORK/next-build.log" 2>&1 \
    || { tail -40 "$WORK/next-build.log"; exit 1; }
)
mkdir -p "$PKG/app/frontend"
cp -a "$REPO/frontend/.next/standalone/." "$PKG/app/frontend/"
mkdir -p "$PKG/app/frontend/.next"
cp -a "$REPO/frontend/.next/static" "$PKG/app/frontend/.next/static"
[ -d "$REPO/frontend/public" ] && cp -a "$REPO/frontend/public" "$PKG/app/frontend/public"
# Image optimisation is not used; drop the platform-specific native image libraries that tracing picked up.
rm -rf "$PKG/app/frontend/node_modules/@img" "$PKG/app/frontend/node_modules/sharp"
rm -f "$PKG/app/frontend/.env"* 2>/dev/null || true

# ------------------------------------------------------------------ backend (runtime code only)
echo "== copying backend"
mkdir -p "$PKG/app/backend"
cp -a "$REPO/backend/app" "$REPO/backend/alembic" "$REPO/backend/alembic.ini" "$PKG/app/backend/"
find "$PKG/app/backend" -name "__pycache__" -type d -prune -exec rm -rf {} +
rm -rf "$PKG/app/backend/app/ai/prompts"                 # model prompts: unused, this edition has no AI model
rm -f  "$PKG/app/backend/app/integrations/mcp_server.py" # developer tool, not part of the desktop app
mkdir -p "$PKG/app/launcher"
cp "$HERE/launcher/m2e_launcher.py" "$PKG/app/launcher/"

# ------------------------------------------------------------------ runtimes
REQ="$HERE/requirements-desktop.txt"
if [ "$TARGET" = "windows" ]; then
  echo "== Windows Python $PY_VER (NuGet) + wheels"
  [ -f "$DL/python.$PY_VER.nupkg" ] || curl -sSfL -o "$DL/python.$PY_VER.nupkg" "https://api.nuget.org/v3-flatcontainer/python/$PY_VER/python.$PY_VER.nupkg"
  rm -rf "$WORK/pyx"; mkdir -p "$WORK/pyx"; (cd "$WORK/pyx" && unzip -q "$DL/python.$PY_VER.nupkg")
  mkdir -p "$PKG/runtime"; cp -a "$WORK/pyx/tools" "$PKG/runtime/python"
  rm -rf "$PKG/runtime/python/Lib/test" "$PKG/runtime/python/Lib/idlelib" "$PKG/runtime/python/Lib/ensurepip" \
         "$PKG/runtime/python/include" "$PKG/runtime/python/libs"
  find "$PKG/runtime/python" -name "__pycache__" -type d -prune -exec rm -rf {} +
  OPTS=(--platform win_amd64 --python-version 3.12 --implementation cp --abi cp312 --only-binary=:all:)
  "$HOSTPY" -m pip download -q --no-deps -r "$REQ" -d "$DL/wheels" "${OPTS[@]}"
  "$HOSTPY" -m pip install -q --no-deps --no-compile --no-index --find-links "$DL/wheels" -r "$REQ" \
       --target "$PKG/runtime/python/Lib/site-packages" "${OPTS[@]}"
  rm -rf "$PKG/runtime/python/Lib/site-packages/bin"

  echo "== Windows Node $NODE_VER"
  Z="node-$NODE_VER-win-x64.zip"
  [ -f "$DL/$Z" ] || curl -sSfL -o "$DL/$Z" "https://nodejs.org/dist/$NODE_VER/$Z"
  curl -sSfL -o "$DL/SHASUMS256-$NODE_VER.txt" "https://nodejs.org/dist/$NODE_VER/SHASUMS256.txt"
  (cd "$DL" && grep " $Z\$" "SHASUMS256-$NODE_VER.txt" | sha256sum -c -)
  mkdir -p "$PKG/runtime/node"
  unzip -q -j -o "$DL/$Z" "node-$NODE_VER-win-x64/node.exe" "node-$NODE_VER-win-x64/LICENSE" -d "$PKG/runtime/node"

  echo "== START-M2E.exe"
  B="$WORK/exe"; mkdir -p "$B"
  "$HOSTPY" "$HERE/launcher/make_icon.py" "$B/m2e.ico"
  cp "$HERE/launcher/m2e.rc" "$B/"
  (cd "$B" && x86_64-w64-mingw32-windres m2e.rc -O coff -o m2e.res)
  x86_64-w64-mingw32-gcc -O2 -s -Wall -municode -static -o "$PKG/START-M2E.exe" "$HERE/launcher/start_m2e.c" "$B/m2e.res" -lkernel32 -luser32
  mkdir -p "$PKG/tools"
  printf '@echo off\r\nrem Checks that the package is complete and the data folder is writable. Starts nothing.\r\ncd /d "%%~dp0.."\r\n"runtime\\python\\python.exe" -E -s "app\\launcher\\m2e_launcher.py" --check\r\npause\r\n' > "$PKG/tools/SELF-CHECK.bat"
  printf '@echo off\r\nrem Fallback if START-M2E.exe is blocked: same thing, as a batch file.\r\ncd /d "%%~dp0"\r\n"runtime\\python\\python.exe" -E -s "app\\launcher\\m2e_launcher.py" %%*\r\n' > "$PKG/START-M2E.bat"
else
  echo "== linux test layout (uses this machine's python + node)"
  mkdir -p "$PKG/runtime"
  "$HOSTPY" -m venv "$PKG/runtime/python"
  "$PKG/runtime/python/bin/pip" install -q --no-compile -r "$REQ"
  printf '#!/bin/sh\ncd "$(dirname "$0")"\nexec runtime/python/bin/python -E -s app/launcher/m2e_launcher.py "$@"\n' > "$PKG/start-m2e.sh"
  chmod +x "$PKG/start-m2e.sh"
fi

# ------------------------------------------------------------------ docs + licences
echo "== docs and licences"
"$HOSTPY" "$HERE/docs/render_docs.py" "$HERE/docs/HOW-TO-USE.html" "$PKG/HOW-TO-USE.html"
if (cd /tmp && node -e "require('playwright')" 2>/dev/null); then
  (cd /tmp && NODE_PATH="$(cd /tmp && node -e "console.log(require.resolve('playwright').split('/node_modules/')[0]+'/node_modules')")" \
     node "$HERE/docs/render_pdf.cjs" "$PKG/HOW-TO-USE.html" "$PKG/HOW-TO-USE.pdf") || echo "  (PDF not rendered)"
fi
cp "$HERE/docs/README.txt" "$PKG/README.txt"
"$HOSTPY" "$HERE/collect_licenses.py" "$PKG" "$PKG/LICENSES"

# ------------------------------------------------------------------ safety checks on the package contents
echo "== scanning package for things that must not ship"
bad=0
for pat in "CLAUDE.md" "PROJECT_SPEC.md" "PROGRESS.md" "DECISIONS.md" ".env" ".git" "tests" "evals" "graphify-out"; do
  if find "$PKG/app" -name "$pat" -not -path "*/node_modules/*" | grep -q .; then echo "  FOUND $pat"; bad=1; fi
done
if grep -rIl -E "(sk-[A-Za-z0-9]{20,}|xox[bp]-[A-Za-z0-9-]{10,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})" "$PKG/app" 2>/dev/null | grep -v node_modules | head -3 | grep .; then
  echo "  possible secret found"; bad=1
fi
if grep -rIil "\bION\b" "$PKG/app/backend" "$PKG/app/launcher" "$PKG"/*.html "$PKG"/*.txt 2>/dev/null | head -3 | grep .; then
  echo "  'ION' reference found"; bad=1
fi
[ $bad -eq 0 ] || { echo "package scan failed"; exit 1; }

if [ "$TARGET" = "windows" ]; then
  echo "== zipping"
  rm -f "$DIST/$NAME.zip"
  (cd "$WORK/$TARGET" && zip -q -r -9 "$DIST/$NAME.zip" "$NAME")
  (cd "$DIST" && sha256sum "$NAME.zip" > "$NAME.zip.sha256")
  ls -la "$DIST"
fi
du -sh "$PKG"
echo "== done"
