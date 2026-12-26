/* START-M2E.exe: starts the bundled Python launcher for M2E Hackathon Edition.
 *
 * It only locates runtime\python\python.exe next to itself and runs app\launcher\m2e_launcher.py
 * in this console window. All processes it starts are placed in a Windows Job Object, so closing
 * the window stops the whole app. No network access, no registry writes, no installation.
 *
 * Build (from Linux): x86_64-w64-mingw32-gcc -O2 -municode -o START-M2E.exe start_m2e.c m2e.res -lkernel32 -luser32
 */
#define WIN32_LEAN_AND_MEAN
#ifndef UNICODE
#define UNICODE
#endif
#ifndef _UNICODE
#define _UNICODE
#endif
#include <windows.h>
#include <wchar.h>

static void fail(const wchar_t *msg) {
    MessageBoxW(NULL, msg, L"M2E Hackathon Edition", MB_OK | MB_ICONERROR);
}

int wmain(int argc, wchar_t **argv) {
    wchar_t exe[MAX_PATH * 2], dir[MAX_PATH * 2], python[MAX_PATH * 2], script[MAX_PATH * 2];
    DWORD n = GetModuleFileNameW(NULL, exe, (DWORD)(sizeof(exe) / sizeof(exe[0])));
    if (n == 0 || n >= sizeof(exe) / sizeof(exe[0])) { fail(L"Cannot locate START-M2E.exe."); return 1; }
    wcscpy(dir, exe);
    wchar_t *slash = wcsrchr(dir, L'\\');
    if (slash) *slash = 0;

    _snwprintf(python, sizeof(python) / sizeof(python[0]), L"%ls\\runtime\\python\\python.exe", dir);
    _snwprintf(script, sizeof(script) / sizeof(script[0]), L"%ls\\app\\launcher\\m2e_launcher.py", dir);
    if (GetFileAttributesW(python) == INVALID_FILE_ATTRIBUTES || GetFileAttributesW(script) == INVALID_FILE_ATTRIBUTES) {
        fail(L"The app files were not found next to START-M2E.exe.\n\n"
             L"Please extract the WHOLE zip file first (right-click the zip > Extract All...), "
             L"then open the extracted folder and double-click START-M2E.exe.");
        return 2;
    }

    /* Command line: "python.exe" -E -s "m2e_launcher.py" [original arguments] */
    static wchar_t cmd[32768];
    int len = _snwprintf(cmd, 32000, L"\"%ls\" -E -s \"%ls\"", python, script);
    for (int i = 1; i < argc && len > 0 && len < 30000; i++) {
        len += _snwprintf(cmd + len, 32000 - len, L" \"%ls\"", argv[i]);
    }

    /* Job object: everything started from here ends when this process ends (window closed). */
    HANDLE job = CreateJobObjectW(NULL, NULL);
    if (job) {
        JOBOBJECT_EXTENDED_LIMIT_INFORMATION info;
        ZeroMemory(&info, sizeof(info));
        info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
        SetInformationJobObject(job, JobObjectExtendedLimitInformation, &info, sizeof(info));
        AssignProcessToJobObject(job, GetCurrentProcess());
    }

    SetConsoleTitleW(L"M2E Hackathon Edition");
    STARTUPINFOW si;
    PROCESS_INFORMATION pi;
    ZeroMemory(&si, sizeof(si));
    si.cb = sizeof(si);
    ZeroMemory(&pi, sizeof(pi));
    if (!CreateProcessW(python, cmd, NULL, NULL, FALSE, 0, NULL, dir, &si, &pi)) {
        fail(L"Could not start the bundled Python runtime.\n\n"
             L"If your antivirus quarantined a file, restore it or extract the zip again.");
        return 3;
    }
    WaitForSingleObject(pi.hProcess, INFINITE);
    DWORD code = 0;
    GetExitCodeProcess(pi.hProcess, &code);
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return (int)code;
}
