# M2E Hackathon Edition: test report

Date: 2026-12-26. Package: `M2E-Hackathon-Edition.zip` (v1.0.0, about 95 MB; sha256 in `M2E-Hackathon-Edition.zip.sha256`).

## Short version
- **50 of 50 checks passed** on Linux, using the **same `app/` files that ship in the Windows zip** (byte-identical, verified with `diff -r`).
  The only difference was the runtimes: the Linux builds of Python 3.13 and Node 22 instead of the bundled Windows Python 3.12.10 and Node 22.24.0.
- The test ran **with no network** (a separate network namespace with only loopback) and **with the source repository hidden** (`/home/user` was replaced by an empty folder).
  This shows the package depends on neither.
- **Not run on Windows.** This container cannot run Windows programs: Wine 9.0 was installed, but it crashes on startup here (`free(): invalid pointer`).
  So `START-M2E.exe`, the bundled Windows Python and Node, and the Windows-only code paths are **built and statically checked, but not executed**. See "Not verified" below.

## How it was tested
`test/run-package-tests.sh` runs inside `unshare -m -n` and drives the packaged launcher (`m2e_launcher.py`) and the app through `test/e2e-package.cjs`, using Playwright with a headless browser.
The full output of the last run is in `test/last-run-report.txt`.

| Area | Checks |
|---|---|
| Isolation | repository hidden; no internet |
| First launch | package self-check; empty data folder; database created and sample data seeded; ready in 5 s |
| Workflow on notes the analyzer had never seen | create meeting; paste notes; upload document; analyze (summary, decisions, ideas, commitments, open questions); edit and accept an item; project and tasks generated; edit draft task title and priority; manager approves project; manager changes an assignment, then approves publication; simulated Jira issues and Slack messages, labelled simulated; simulated HR directory; assignee status update synced to simulated Jira; reassignment request approved by the responsible department head; follow-ups scheduled and report generated; meeting search; knowledge answer with citations; Arabic right-to-left |
| Invalid input | wrong password; too-short notes; executable disguised as a PDF rejected; empty meeting cannot be processed; employee cannot see approvals |
| Persistence | stop (no processes left); reopen in 3 s; meetings and task status still there; daily automatic backup made |
| Backup / restore | backup while running (zip with manifest, database passing integrity check, uploaded files); restore refused while running; restore brings back the backup state (a meeting created after the backup is gone) and makes a safety copy first; broken zip refused; zip with `../` paths refused |
| Single instance | a second start just reuses the running app |
| Missing AI provider | this edition runs the deterministic analyzer only. With no model and no network, all analysis and knowledge steps above worked. |

Also run: backend `pytest` **87 passed** (includes the new confidentiality regression test); frontend `tsc --noEmit` and `eslint` clean.

## Windows package: what was checked without running it
- `START-M2E.exe`: a PE32+ x86-64 console program built with mingw-w64. It imports only `KERNEL32.dll`, `msvcrt.dll` and `USER32.dll`. Source: `launcher/start_m2e.c`.
- Python: the official CPython 3.12.10 NuGet package (author: Python Software Foundation). The NuGet download itself was not checksum-verified.
- Node: the official `node-v22.24.0-win-x64.zip`. Its SHA-256 matched nodejs.org's `SHASUMS256.txt`.
- Python packages: Windows `cp312-win_amd64` or `abi3` wheels at the same versions that pass the backend tests. An offline dependency resolution for `win_amd64`/`cp312` succeeded.
- The package contains no `CLAUDE.md`, specification, progress notes, tests, evaluation data, `.env` or `.git`, and the secret-pattern scan found nothing (checked by `build.sh`).

## Not verified (needs a real Windows PC)
1. Double-clicking `START-M2E.exe` and the SmartScreen prompt for an unsigned program.
2. Windows-only launcher code: closing the console window stops the app (Job Object and `SetConsoleCtrlHandler`); opening the data folder with `F` (`os.startfile`); hidden child windows (`CREATE_NO_WINDOW`).
3. The bundled Windows Python and Node actually running the app; first-start time with antivirus scanning.
4. User names with non-English characters in `%LOCALAPPDATA%`.

Quick check on Windows: run `tools\SELF-CHECK.bat`. It verifies the runtime, the app files, the Python packages and that the data folder is writable, without starting anything.
