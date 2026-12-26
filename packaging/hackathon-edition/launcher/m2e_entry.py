"""Single entry point for the COMPILED distribution (built with Nuitka; see BUILD-WINDOWS.bat / build-engine.sh).

One compiled binary does three jobs, so no readable first-party Python source and no separate python.exe ship:
  * default              -> the launcher and control window (m2e_launcher.main)
  * --m2e-run seed       -> create/migrate the local database and seed fictional demo data
  * --m2e-run backend    -> run the FastAPI backend (uvicorn) in this process

The launcher re-invokes this same binary (sys.executable) for the last two instead of calling a Python
interpreter, and runs the Next.js web interface on the bundled Node (that is JavaScript, not first-party
Python source). The backend and launcher Python modules are compiled into the binary.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path


def _run_seed() -> int:
    from app import seed
    seed.run(reset="--reset" in sys.argv)
    return 0


def _run_backend() -> int:
    import uvicorn
    from app.main import app
    host = os.environ.get("M2E_HOST", "127.0.0.1")
    port = int(os.environ.get("M2E_BACKEND_PORT", "47610"))
    uvicorn.run(app, host=host, port=port, log_level="warning", access_log=False)
    return 0


def _import_probe() -> str | None:
    try:
        import bcrypt, docx, fastapi, langgraph, numpy, openpyxl, pptx, pypdf, sqlalchemy, uvicorn  # noqa: F401
        from app.main import app  # noqa: F401  (also proves the compiled backend imports)
    except Exception as e:  # noqa: BLE001
        return f"Compiled application incomplete: {type(e).__name__}: {e}"
    return None


def main() -> int:
    if len(sys.argv) >= 3 and sys.argv[1] == "--m2e-run":
        what = sys.argv[2]
        if what == "seed":
            return _run_seed()
        if what == "backend":
            return _run_backend()
        return 2

    import m2e_launcher as L

    # Nuitka rewrites module __file__ into the dist folder, so the launcher's ROOT (derived from __file__)
    # is wrong in compiled mode. Find the package root by the web interface that ships beside the binary,
    # whether the binary sits at the package root or one level down (e.g. in engine/).
    exe_dir = Path(sys.executable).resolve().parent
    root = next((d for d in (exe_dir, *exe_dir.parents[:2]) if (d / "app" / "frontend" / "server.js").exists()), exe_dir)
    L.ROOT = root
    L.BACKEND_DIR = root / "app" / "backend"   # not present in the compiled package; kept for messages only
    L.FRONTEND_DIR = root / "app" / "frontend"

    # Point the launcher at this compiled binary instead of python.exe + readable sources.
    L.COMPILED = True
    L.seed_cmd = lambda: [sys.executable, "--m2e-run", "seed"]
    L.backend_cmd = lambda: [sys.executable, "--m2e-run", "backend"]
    L.backend_cwd = lambda: root  # app/backend does not exist in the compiled package; root always does
    # Only the Node web interface and runtime live on disk now; the backend is inside this binary.
    L.required_files = lambda: [(L.FRONTEND_DIR / "server.js", "web interface"),
                                (Path(L.node_exe()), "Node runtime")]
    L.import_probe = _import_probe
    return L.main()


if __name__ == "__main__":
    sys.exit(main())
