#!/bin/bash
# Full test of a staged package with NO network and the source repository HIDDEN.
# Linux only (needs root for unshare). Usage, from outside /home:
#   unshare -m -n bash run-package-tests.sh <package_dir> <tests_dir> <node> <chromium>
# The package must be the TARGET=linux build (same app files as the Windows zip, Linux runtimes).
set -u
PKG="$1"; TESTS="$2"; export M2E_NODE="$3"; export PW_CHROMIUM_PATH="$4"
OUT="$TESTS/out"; rm -rf "$OUT"; mkdir -p "$OUT"
export M2E_DATA_DIR="$OUT/userdata"
unset HTTPS_PROXY HTTP_PROXY https_proxy http_proxy NO_PROXY no_proxy
REPORT="$OUT/report.txt"; : > "$REPORT"; : > "$OUT/.seen"
pass=0; fail=0
ok()  { echo "PASS  $*" | tee -a "$REPORT"; pass=$((pass+1)); }
bad() { echo "FAIL  $*" | tee -a "$REPORT"; fail=$((fail+1)); }

# isolation: loopback only, repository hidden
python3 "$TESTS/lo_up.py" >/dev/null
mount -t tmpfs tmpfs /home/user
if [ -z "$(ls -A /home/user)" ]; then ok "source repository hidden (/home/user is empty)"; else bad "repo still visible"; fi
if python3 -c "import urllib.request; urllib.request.urlopen('https://pypi.org', timeout=4)" 2>/dev/null; then bad "internet reachable"; else ok "no internet access during the test"; fi

start() { (setsid "$PKG/start-m2e.sh" --serve --no-browser > "$OUT/launcher-$1.out" 2>&1 < /dev/null &)
  local t0=$(date +%s)
  for i in $(seq 1 120); do curl -sf http://127.0.0.1:47611/login >/dev/null && curl -sf http://127.0.0.1:47610/api/health >/dev/null && { echo $(( $(date +%s) - t0 )); return 0; }; sleep 1; done
  echo -1; return 1; }
stop() { pkill -TERM -f "m2e_launcher.py --serve"; for i in $(seq 1 30); do pgrep -f "m2e_launcher.py --serve" >/dev/null || break; sleep 1; done
  sleep 1; if curl -s -o /dev/null http://127.0.0.1:47611 || curl -s -o /dev/null http://127.0.0.1:47610; then bad "app still listening after stop"; else ok "stop: launcher closed backend and web interface"; fi; }
phase() { (cd "$TESTS" && timeout 600 node e2e-package.cjs "$1" "$OUT") >> "$OUT/e2e.log" 2>&1; local rc=$?; grep -E "^  (PASS|FAIL)" "$OUT/e2e.log" | tail -n +$(( $(wc -l < "$OUT/.seen" 2>/dev/null || echo 0) + 1 )) | sed 's/^  //' | tee -a "$REPORT"; grep -E "^  (PASS|FAIL)" "$OUT/e2e.log" > "$OUT/.seen"; return $rc; }

"$PKG/start-m2e.sh" --check > "$OUT/check.out" 2>&1 && ok "package self-check" || bad "package self-check: $(tail -2 $OUT/check.out)"
[ ! -e "$M2E_DATA_DIR/data/m2e.db" ] && ok "first launch: no data yet" || bad "data existed before first launch"

s=$(start first); [ "$s" -ge 0 ] && ok "first launch: app ready in ${s}s (database created + sample data)" || bad "first launch failed: $(tail -5 $OUT/launcher-first.out)"
phase workflow || true
phase invalid || true

b1=$("$PKG/start-m2e.sh" --backup 2>&1 | grep -oE "/[^ ]*M2E-backup-[^ ]*\.zip")
[ -f "$b1" ] && ok "backup while running: $(basename "$b1") ($(du -k "$b1" | cut -f1) KB)" || bad "backup not created"
python3 - "$b1" <<'EOF' && ok "backup contains manifest, database (integrity ok) and uploaded files" || bad "backup content check"
import sys, zipfile, sqlite3, tempfile, os, json
z = zipfile.ZipFile(sys.argv[1]); n = z.namelist()
assert "manifest.json" in n and "data/m2e.db" in n and any(x.startswith("storage/") for x in n), n[:5]
d = tempfile.mkdtemp(); z.extract("data/m2e.db", d)
assert sqlite3.connect(os.path.join(d, "data/m2e.db")).execute("PRAGMA integrity_check").fetchone()[0] == "ok"
assert json.loads(z.read("manifest.json"))["app"] == "M2E-Hackathon-Edition"
EOF
phase add || true

"$PKG/start-m2e.sh" --restore "$b1" > "$OUT/restore-running.out" 2>&1 && bad "restore allowed while app running" || ok "restore refused while the app is running"
second=$("$PKG/start-m2e.sh" --no-browser 2>&1 < /dev/null | grep -c "already running")
[ "$second" -ge 1 ] && ok "starting a second time just reuses the running app" || bad "second start did not detect running app"

stop
s=$(start reopen); [ "$s" -ge 0 ] && ok "reopen: app ready in ${s}s with existing data" || bad "reopen failed"
grep -q "Daily automatic backup saved" "$OUT/launcher-reopen.out" && ok "automatic daily backup made on reopen" || bad "no automatic backup on reopen"
phase check:persisted || true
stop

"$PKG/start-m2e.sh" --restore "$b1" > "$OUT/restore.out" 2>&1 && ok "restore from backup (safety copy: $(grep -oE 'M2E-backup-[^ ]*before-restore.zip' $OUT/restore.out))" || bad "restore failed: $(tail -2 $OUT/restore.out)"
echo "not a zip" > "$OUT/broken.zip"
"$PKG/start-m2e.sh" --restore "$OUT/broken.zip" > "$OUT/restore-bad.out" 2>&1 && bad "broken backup accepted" || ok "broken backup file refused, nothing changed"
python3 - "$OUT" <<'EOF'
import sys, zipfile, json
with zipfile.ZipFile(sys.argv[1] + "/evil.zip", "w") as z:
    z.writestr("manifest.json", json.dumps({"app": "M2E-Hackathon-Edition"})); z.writestr("data/m2e.db", b"x"); z.writestr("../../escape.txt", "x")
EOF
"$PKG/start-m2e.sh" --restore "$OUT/evil.zip" > "$OUT/restore-evil.out" 2>&1 && bad "path-traversal backup accepted" || ok "backup with unsafe paths refused"
s=$(start restored); [ "$s" -ge 0 ] && ok "start after restore" || bad "start after restore failed"
phase check:restored || true
stop

leftover=$(pgrep -af "uvicorn app.main|server.js" | grep -v pgrep | wc -l)
[ "$leftover" -eq 0 ] && ok "no background processes left after quitting" || bad "$leftover processes left running"
ls "$M2E_DATA_DIR" > "$OUT/datadir.txt"
P=$(grep -c "^PASS" "$REPORT"); F=$(grep -c "^FAIL" "$REPORT")
echo "----" | tee -a "$REPORT"; echo "passed $P, failed $F" | tee -a "$REPORT"
[ "$F" -eq 0 ]
