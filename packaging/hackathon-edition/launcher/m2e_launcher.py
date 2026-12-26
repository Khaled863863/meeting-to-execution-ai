"""M2E Hackathon Edition: local launcher and control window.

It runs with the bundled Python and:
  * keeps all user data in a per-user folder (Windows: %LOCALAPPDATA%\\M2E-Hackathon-Edition)
  * creates or migrates the local SQLite database (existing data is never wiped on start)
  * starts the backend (FastAPI) and the web interface (Next.js on the bundled Node), on 127.0.0.1 only
  * opens the browser and shows a small menu: open, backup, restore, data folder, quit

It makes no network connections except to 127.0.0.1. It has no telemetry, licence check or expiry date.

Command line (used by tests and power users):
  --no-browser        do not open the browser
  --serve             no menu; run until stopped (Ctrl+C)
  --backup            make a backup and exit (works while the app is running)
  --restore FILE      restore a backup and exit (the app must be closed)
  --check             verify the package (runtime, files, data folder) and exit
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import webbrowser
import zipfile
from pathlib import Path

APP_ID = "M2E-Hackathon-Edition"
APP_TITLE = "M2E Hackathon Edition"
VERSION = "1.0.0"
BACKEND_PORT = int(os.environ.get("M2E_BACKEND_PORT", "47610"))  # baked into the web bundle at build time
FRONTEND_PORT = int(os.environ.get("M2E_FRONTEND_PORT", "47611"))
HOST = "127.0.0.1"
URL = f"http://{HOST}:{FRONTEND_PORT}"
AUTO_BACKUPS_KEPT = 7

ROOT = Path(__file__).resolve().parents[2]  # <package>/app/launcher/m2e_launcher.py
BACKEND_DIR = ROOT / "app" / "backend"
FRONTEND_DIR = ROOT / "app" / "frontend"
IS_WINDOWS = os.name == "nt"


# ---------------------------------------------------------------- paths
def data_root() -> Path:
    if os.environ.get("M2E_DATA_DIR"):
        return Path(os.environ["M2E_DATA_DIR"])
    if IS_WINDOWS:
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / APP_ID
    return Path(os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local" / "share"))) / APP_ID


DATA = data_root()
DB_FILE = DATA / "data" / "m2e.db"
STORAGE = DATA / "storage"
BACKUPS = DATA / "backups"
LOGS = DATA / "logs"


def node_exe() -> str:
    if os.environ.get("M2E_NODE"):
        return os.environ["M2E_NODE"]
    exe = ROOT / "runtime" / "node" / ("node.exe" if IS_WINDOWS else "node")
    return str(exe)


def say(msg: str = "") -> None:
    print(msg, flush=True)


def log_line(msg: str) -> None:
    LOGS.mkdir(parents=True, exist_ok=True)
    with open(LOGS / "launcher.log", "a", encoding="utf-8") as f:
        f.write(f"{dt.datetime.now().isoformat(timespec='seconds')} {msg}\n")


# ---------------------------------------------------------------- environment for the app
def app_env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "NODE_OPTIONS"))}
    env.update({
        "PYTHONUTF8": "1",
        "DATABASE_URL": "sqlite:///" + DB_FILE.as_posix(),
        "STORAGE_DIR": str(STORAGE),
        # Deterministic analyzer only: no AI model, no downloads, no external calls. It is labelled as such in the app.
        "LLM_PROVIDER": "rule_based",
        "ALLOW_EXTERNAL_LLM": "false",
        "EMBEDDING_PROVIDER": "hashing",
        "TRANSCRIPTION_PROVIDER": "disabled",
        "INTEGRATION_MODE": "demo",
        "SCHEDULER_ENABLED": "true",
        "FRONTEND_ORIGIN": URL,
        "ENVIRONMENT": "development",
    })
    return env


def py_cmd(*args: str) -> list[str]:
    # -E: ignore PYTHON* variables from the user's machine; -s: ignore a user site-packages folder.
    return [sys.executable, "-E", "-s", *args]


# In the compiled distribution there is no python.exe and no readable first-party source: a single
# compiled binary (m2e_entry) re-invokes itself for the backend and the database setup, and overrides
# the four hooks below. In the plain-source package these defaults run the bundled interpreter.
COMPILED = "__compiled__" in globals()  # Nuitka sets __compiled__ in every compiled module


def seed_cmd() -> list[str]:
    return py_cmd("-m", "app.seed")


def backend_cmd() -> list[str]:
    return py_cmd("-m", "uvicorn", "app.main:app", "--host", HOST, "--port", str(BACKEND_PORT),
                  "--log-level", "warning", "--no-access-log")


def backend_cwd() -> Path:
    return BACKEND_DIR


def required_files() -> list[tuple[Path, str]]:
    return [(BACKEND_DIR / "app" / "main.py", "backend"), (FRONTEND_DIR / "server.js", "web interface"),
            (Path(node_exe()), "Node runtime")]


def import_probe() -> str | None:
    r = subprocess.run(py_cmd("-c", "import fastapi, sqlalchemy, langgraph, numpy, pypdf, docx, pptx, openpyxl, bcrypt"),
                       cwd=str(backend_cwd()), capture_output=True, text=True, creationflags=NO_WINDOW)
    return None if r.returncode == 0 else "Python packages incomplete: " + (r.stderr.strip().splitlines() or ["?"])[-1]


NO_WINDOW = 0x08000000 if IS_WINDOWS else 0  # CREATE_NO_WINDOW


# ---------------------------------------------------------------- port / health helpers
def port_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((HOST, port)) == 0


def http_ok(url: str, timeout: float = 2.0) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:  # noqa: S310 (127.0.0.1 only)
            return 200 <= r.status < 500
    except Exception:
        return False


def is_our_backend() -> bool:
    try:
        with urllib.request.urlopen(f"http://{HOST}:{BACKEND_PORT}/api/health", timeout=2) as r:  # noqa: S310
            return r.status == 200 and b"status" in r.read()
    except Exception:
        return False


# ---------------------------------------------------------------- processes
class Services:
    def __init__(self) -> None:
        self.procs: list[subprocess.Popen] = []
        self.lock = threading.Lock()

    def _spawn(self, name: str, cmd: list[str], cwd: Path, env: dict[str, str]) -> subprocess.Popen:
        LOGS.mkdir(parents=True, exist_ok=True)
        out = open(LOGS / f"{name}.log", "a", encoding="utf-8", errors="replace")
        out.write(f"\n===== {dt.datetime.now().isoformat(timespec='seconds')} start {name}\n")
        out.flush()
        p = subprocess.Popen(cmd, cwd=str(cwd), env=env, stdout=out, stderr=subprocess.STDOUT,
                             stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
        self.procs.append(p)
        return p

    def migrate_and_seed(self) -> None:
        say("  Preparing the local database ...")
        env = app_env()
        LOGS.mkdir(parents=True, exist_ok=True)
        with open(LOGS / "database.log", "a", encoding="utf-8", errors="replace") as out:
            out.write(f"\n===== {dt.datetime.now().isoformat(timespec='seconds')} migrate/seed\n")
            out.flush()
            r = subprocess.run(seed_cmd(), cwd=str(backend_cwd()), env=env, stdout=out,
                               stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
        if r.returncode != 0:
            raise RuntimeError(f"Database setup failed. Details: {LOGS / 'database.log'}")

    def start(self) -> None:
        with self.lock:
            for d in (DB_FILE.parent, STORAGE, BACKUPS, LOGS):
                d.mkdir(parents=True, exist_ok=True)
            self.migrate_and_seed()
            env = app_env()
            say("  Starting the application ...")
            self._spawn("backend", backend_cmd(), backend_cwd(), env)
            fenv = dict(env, PORT=str(FRONTEND_PORT), HOSTNAME=HOST, NODE_ENV="production", NEXT_TELEMETRY_DISABLED="1")
            self._spawn("frontend", [node_exe(), "server.js"], FRONTEND_DIR, fenv)
        deadline = time.time() + 120
        while time.time() < deadline:
            if any(p.poll() is not None for p in self.procs):
                break
            if http_ok(f"http://{HOST}:{BACKEND_PORT}/api/health") and http_ok(f"{URL}/login"):
                return
            time.sleep(0.5)
        self.stop()
        raise RuntimeError(f"The application did not start. Logs are in {LOGS}")

    def stop(self) -> None:
        with self.lock:
            for p in self.procs:
                if p.poll() is None:
                    p.terminate()
            for p in self.procs:
                try:
                    p.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    p.kill()
            self.procs.clear()

    def alive(self) -> bool:
        return bool(self.procs) and all(p.poll() is None for p in self.procs)


# ---------------------------------------------------------------- backup / restore
def _schema_revision(db: Path) -> str | None:
    try:
        con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
        try:
            row = con.execute("SELECT version_num FROM alembic_version").fetchone()
            return row[0] if row else None
        finally:
            con.close()
    except sqlite3.Error:
        return None


def make_backup(kind: str = "manual") -> Path:
    """Consistent snapshot (SQLite online-backup API, safe while the app runs) + uploaded files, as one .zip."""
    BACKUPS.mkdir(parents=True, exist_ok=True)
    if not DB_FILE.exists():
        raise RuntimeError("There is no data to back up yet.")
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    target = BACKUPS / f"M2E-backup-{stamp}-{kind}.zip"
    with tempfile.TemporaryDirectory() as tmp:
        snap = Path(tmp) / "m2e.db"
        src = sqlite3.connect(str(DB_FILE))
        dst = sqlite3.connect(str(snap))
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        manifest = {"app": APP_ID, "app_version": VERSION, "created": dt.datetime.now().isoformat(timespec="seconds"),
                    "kind": kind, "schema_revision": _schema_revision(snap)}
        part = target.with_suffix(".partial")
        with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("manifest.json", json.dumps(manifest, indent=2))
            z.write(snap, "data/m2e.db")
            if STORAGE.exists():
                for f in STORAGE.rglob("*"):
                    if f.is_file():
                        z.write(f, "storage/" + f.relative_to(STORAGE).as_posix())
        part.replace(target)
    log_line(f"backup {target.name}")
    if kind == "auto":
        autos = sorted(BACKUPS.glob("M2E-backup-*-auto.zip"))
        for old in autos[:-AUTO_BACKUPS_KEPT]:
            old.unlink(missing_ok=True)
    return target


def validate_backup(path: Path, workdir: Path) -> Path:
    if not zipfile.is_zipfile(path):
        raise RuntimeError("That file is not an M2E backup (.zip).")
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        if "manifest.json" not in names or "data/m2e.db" not in names:
            raise RuntimeError("That .zip is not an M2E backup (manifest or database missing).")
        manifest = json.loads(z.read("manifest.json"))
        if manifest.get("app") != APP_ID:
            raise RuntimeError("That backup was made by a different application.")
        for n in names:  # refuse path traversal
            if n.startswith(("/", "\\")) or ".." in Path(n).parts:
                raise RuntimeError("That backup contains unsafe paths; it was not restored.")
        z.extractall(workdir)
    db = workdir / "data" / "m2e.db"
    con = sqlite3.connect(str(db))
    try:
        ok = con.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        con.close()
    if ok != "ok":
        raise RuntimeError("The database inside the backup is damaged; nothing was changed.")
    return workdir


def restore_backup(path: Path) -> Path:
    """Replace current data with a backup. A safety backup of the current data is made first."""
    path = Path(path).expanduser().resolve()
    if not path.exists():
        raise RuntimeError(f"File not found: {path}")
    with tempfile.TemporaryDirectory() as tmp:
        work = validate_backup(path, Path(tmp))
        safety = make_backup("before-restore") if DB_FILE.exists() else None
        DB_FILE.parent.mkdir(parents=True, exist_ok=True)
        for suffix in ("", "-wal", "-shm", "-journal"):
            Path(str(DB_FILE) + suffix).unlink(missing_ok=True)
        shutil.copy2(work / "data" / "m2e.db", DB_FILE)
        if STORAGE.exists():
            shutil.rmtree(STORAGE)
        if (work / "storage").exists():
            shutil.copytree(work / "storage", STORAGE)
        else:
            STORAGE.mkdir(parents=True, exist_ok=True)
    log_line(f"restore {path.name} (safety backup: {safety.name if safety else 'none'})")
    return safety or path


def auto_backup_if_due() -> None:
    if not DB_FILE.exists():
        return
    autos = sorted(BACKUPS.glob("M2E-backup-*-auto.zip"))
    if autos and time.time() - autos[-1].stat().st_mtime < 20 * 3600:
        return
    try:
        p = make_backup("auto")
        say(f"  Daily automatic backup saved: {p.name}")
    except Exception as e:  # a failed auto-backup must not stop the app
        log_line(f"auto-backup failed: {e}")


# ---------------------------------------------------------------- package self-check
def self_check() -> list[str]:
    problems = []
    for p, what in required_files():
        if not p.exists() and not (what == "Node runtime" and os.environ.get("M2E_NODE")):
            problems.append(f"missing {what}: {p}")
    try:
        DATA.mkdir(parents=True, exist_ok=True)
        probe = DATA / ".write-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError as e:
        problems.append(f"data folder not writable: {DATA} ({e})")
    err = import_probe()
    if err:
        problems.append(err)
    return problems


# ---------------------------------------------------------------- UI
BANNER = f"""
  =====================================================
   {APP_TITLE}  v{VERSION}
   Meeting notes -> decisions, tasks and projects
  =====================================================
"""

LOGINS = """  Sign in with a sample account (password: demo1234)
    admin@nahda.example      administrator
    layla@nahda.example      operations manager
    organizer@nahda.example  meeting organizer
    sara@nahda.example       team member
  All people and companies in the sample data are fictional.
"""

MENU = """
  [O] Open the app in the browser     [B] Back up my data now
  [R] Restore a backup                [F] Open my data folder
  [L] Show sign-in accounts           [Q] Quit (stops the app)
"""


def open_folder(p: Path) -> None:
    p.mkdir(parents=True, exist_ok=True)
    if IS_WINDOWS:
        os.startfile(str(p))  # type: ignore[attr-defined]
    else:
        subprocess.Popen(["xdg-open", str(p)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def choose_backup() -> Path | None:
    items = sorted(BACKUPS.glob("M2E-backup-*.zip"), reverse=True)[:15]
    if items:
        say("\n  Backups (newest first):")
        for i, f in enumerate(items, 1):
            say(f"    {i:2d}. {f.name}  ({f.stat().st_size // 1024} KB)")
    say("  Type a number, or paste the full path of a backup .zip, or press Enter to cancel.")
    ans = input("  > ").strip().strip('"')
    if not ans:
        return None
    if ans.isdigit() and items and 1 <= int(ans) <= len(items):
        return items[int(ans) - 1]
    return Path(ans)


def install_close_handler(services: Services) -> None:
    """Stop the app when the console window is closed (Windows sends CTRL_CLOSE_EVENT)."""
    if not IS_WINDOWS:
        return
    import ctypes
    from ctypes import wintypes

    HandlerRoutine = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.DWORD)

    def handler(_event: int) -> bool:
        services.stop()
        return False

    install_close_handler._ref = HandlerRoutine(handler)  # type: ignore[attr-defined]  # keep alive
    ctypes.windll.kernel32.SetConsoleCtrlHandler(install_close_handler._ref, True)  # type: ignore[attr-defined]


def interactive(services: Services, open_browser: bool) -> None:
    if open_browser:
        webbrowser.open(URL + "/login")
    say(f"\n  The app is running at {URL}")
    say("  Keep this window open while you use it. Closing it stops the app.\n")
    say(LOGINS)
    while True:
        say(MENU)
        try:
            choice = input("  Choose: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            choice = "q"
        if choice in ("q", "quit", "exit"):
            break
        if choice == "o":
            webbrowser.open(URL)
        elif choice == "l":
            say(LOGINS)
        elif choice == "f":
            open_folder(DATA)
            say(f"  Data folder: {DATA}")
        elif choice == "b":
            try:
                say(f"  Backup saved: {make_backup('manual')}")
            except Exception as e:
                say(f"  Backup failed: {e}")
        elif choice == "r":
            target = choose_backup()
            if not target:
                continue
            confirm = input("  This replaces your current data (a safety backup is made first). Type YES to continue: ")
            if confirm.strip() != "YES":
                say("  Cancelled.")
                continue
            say("  Stopping the app ...")
            services.stop()
            try:
                safety = restore_backup(target)
                say(f"  Restored. Your previous data was saved as {safety.name}")
            except Exception as e:
                say(f"  Restore failed, nothing was changed: {e}")
            try:
                services.start()
                say(f"  The app is running again at {URL} (sign in again).")
            except Exception as e:
                say(f"  Could not restart: {e}")
        elif choice:
            say("  Unknown choice.")
        if not services.alive():
            say("  The app stopped unexpectedly. Restarting ...")
            try:
                services.start()
            except Exception as e:
                say(f"  Could not restart: {e}")
                break


def pause_before_exit() -> None:
    if sys.stdin and sys.stdin.isatty():
        try:
            input("\n  Press Enter to close this window.")
        except (EOFError, KeyboardInterrupt):
            pass


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="START-M2E")
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--serve", action="store_true")
    ap.add_argument("--backup", action="store_true")
    ap.add_argument("--restore", metavar="FILE")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    if IS_WINDOWS:
        os.system("")  # enable ANSI/VT in the console; harmless otherwise
        try:
            import ctypes
            ctypes.windll.kernel32.SetConsoleTitleW(APP_TITLE)  # type: ignore[attr-defined]
        except Exception:
            pass

    say(BANNER)
    say(f"  Your data folder: {DATA}")

    if a.check:
        problems = self_check()
        say("  Self-check: OK" if not problems else "  Self-check found problems:\n    " + "\n    ".join(problems))
        return 1 if problems else 0
    if a.backup:
        try:
            say(f"  Backup saved: {make_backup('manual')}")
            return 0
        except Exception as e:
            say(f"  Backup failed: {e}")
            return 1
    if a.restore:
        if port_open(BACKEND_PORT) or port_open(FRONTEND_PORT):
            say("  Close the running app first (choose Q in its window), then restore.")
            return 1
        try:
            safety = restore_backup(Path(a.restore))
            say(f"  Restored. Previous data saved as {safety.name}")
            return 0
        except Exception as e:
            say(f"  Restore failed, nothing was changed: {e}")
            return 1

    # Already running? Just open it.
    if port_open(BACKEND_PORT) or port_open(FRONTEND_PORT):
        if is_our_backend() and http_ok(f"{URL}/login"):
            say(f"  The app is already running at {URL}. Opening it ...")
            if not a.no_browser:
                webbrowser.open(URL + "/login")
            time.sleep(2)
            return 0
        say(f"  Another program is using port {BACKEND_PORT} or {FRONTEND_PORT} on this computer.")
        say("  Close that program (or restart the computer) and start M2E again.")
        pause_before_exit()
        return 2

    problems = self_check()
    if problems:
        say("  The package is incomplete or cannot write its data folder:\n    " + "\n    ".join(problems))
        say("  Make sure you extracted the WHOLE zip before starting, and try again.")
        pause_before_exit()
        return 3

    auto_backup_if_due()
    services = Services()
    install_close_handler(services)
    if not IS_WINDOWS:
        import signal
        signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    try:
        services.start()
    except Exception as e:
        say(f"\n  {e}")
        pause_before_exit()
        return 4
    log_line("started")
    try:
        if a.serve or not (sys.stdin and sys.stdin.isatty()):
            if not a.no_browser:
                webbrowser.open(URL + "/login")
            say(f"  Running at {URL} (Ctrl+C to stop)")
            while services.alive():
                time.sleep(1)
        else:
            interactive(services, open_browser=not a.no_browser)
    except KeyboardInterrupt:
        pass
    finally:
        say("  Stopping ...")
        services.stop()
        log_line("stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
