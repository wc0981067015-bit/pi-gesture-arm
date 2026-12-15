#define UNICODE
#define _UNICODE
#include <windows.h>
#include <shellapi.h>
#include <shlobj.h>
#include <stdio.h>
#include <string.h>
#include <wchar.h>

static HWND addressEdit, keyEdit;

static void configPath(wchar_t *path, size_t size) {
    wchar_t appData[MAX_PATH];
    SHGetFolderPathW(NULL, CSIDL_APPDATA, NULL, 0, appData);
    swprintf(path, size, L"%s\\PiGestureArm", appData);
    CreateDirectoryW(path, NULL);
    wcscat(path, L"\\config.txt");
}

static void loadConfig(void) {
    wchar_t path[MAX_PATH], address[512] = L"http://192.168.133.46:5050", key[512] = L"";
    configPath(path, MAX_PATH);
    FILE *f = _wfopen(path, L"r, ccs=UTF-8");
    if (f) {
        if (!fgetws(address, 512, f)) wcscpy(address, L"http://192.168.133.46:5050");
        fgetws(key, 512, f);
        fclose(f);
        address[wcscspn(address, L"\r\n")] = 0;
        key[wcscspn(key, L"\r\n")] = 0;
    }
    SetWindowTextW(addressEdit, address);
    SetWindowTextW(keyEdit, key);
}

static void saveConfig(const wchar_t *address, const wchar_t *key) {
    wchar_t path[MAX_PATH];
    configPath(path, MAX_PATH);
    FILE *f = _wfopen(path, L"w, ccs=UTF-8");
    if (f) {
        fwprintf(f, L"%s\n%s\n", address, key);
        fclose(f);
    }
}

static void urlEncodeKey(const wchar_t *input, wchar_t *output, size_t size) {
    size_t pos = 0;
    for (size_t i = 0; input[i] && pos + 4 < size; i++) {
        wchar_t c = input[i];
        if ((c >= L'A' && c <= L'Z') || (c >= L'a' && c <= L'z') ||
            (c >= L'0' && c <= L'9') || c == L'-' || c == L'_' || c == L'.' || c == L'~') {
            output[pos++] = c;
        } else {
            pos += swprintf(output + pos, size - pos, L"%%%02X", (unsigned int)c);
        }
    }
    output[pos] = 0;
}

static void openConsole(HWND hwnd) {
    wchar_t address[512], key[512], encoded[1536], url[2048];
    GetWindowTextW(addressEdit, address, 512);
    GetWindowTextW(keyEdit, key, 512);
    if (!address[0] || !key[0]) {
        MessageBoxW(hwnd, L"位址與存取碼都要填。", L"機械手臂控制台", MB_OK | MB_ICONWARNING);
        return;
    }
    saveConfig(address, key);
    size_t len = wcslen(address);
    if (len && address[len - 1] == L'/') address[len - 1] = 0;
    urlEncodeKey(key, encoded, 1536);
    if (wcsncmp(address, L"http://", 7) && wcsncmp(address, L"https://", 8))
        swprintf(url, 2048, L"http://%s/?key=%s", address, encoded);
    else
        swprintf(url, 2048, L"%s/?key=%s", address, encoded);

    wchar_t args[2200];
    swprintf(args, 2200, L"--app=\"%s\"", url);
    HINSTANCE result = ShellExecuteW(NULL, L"open", L"msedge.exe", args, NULL, SW_SHOWNORMAL);
    if ((INT_PTR)result <= 32)
        ShellExecuteW(NULL, L"open", url, NULL, NULL, SW_SHOWNORMAL);
}

static LRESULT CALLBACK windowProc(HWND hwnd, UINT msg, WPARAM wParam, LPARAM lParam) {
    if (msg == WM_COMMAND && LOWORD(wParam) == 1) {
        openConsole(hwnd);
        return 0;
    }
    if (msg == WM_DESTROY) {
        PostQuitMessage(0);
        return 0;
    }
    return DefWindowProcW(hwnd, msg, wParam, lParam);
}

int WINAPI wWinMain(HINSTANCE instance, HINSTANCE prev, PWSTR cmdLine, int show) {
    (void)prev; (void)cmdLine;
    WNDCLASSW wc = {0};
    wc.lpfnWndProc = windowProc;
    wc.hInstance = instance;
    wc.lpszClassName = L"PiGestureArmWindow";
    wc.hbrBackground = (HBRUSH)(COLOR_WINDOW + 1);
    wc.hCursor = LoadCursor(NULL, IDC_ARROW);
    RegisterClassW(&wc);

    HWND hwnd = CreateWindowW(wc.lpszClassName, L"機械手臂控制台",
        WS_OVERLAPPED | WS_CAPTION | WS_SYSMENU | WS_MINIMIZEBOX,
        CW_USEDEFAULT, CW_USEDEFAULT, 520, 330, NULL, NULL, instance, NULL);

    CreateWindowW(L"STATIC", L"樹莓派控制台位址", WS_CHILD | WS_VISIBLE,
        30, 25, 440, 24, hwnd, NULL, instance, NULL);
    addressEdit = CreateWindowW(L"EDIT", L"", WS_CHILD | WS_VISIBLE | WS_BORDER | ES_AUTOHSCROLL,
        30, 52, 440, 32, hwnd, NULL, instance, NULL);
    CreateWindowW(L"STATIC", L"存取碼（只保存在這台電腦）", WS_CHILD | WS_VISIBLE,
        30, 105, 440, 24, hwnd, NULL, instance, NULL);
    keyEdit = CreateWindowW(L"EDIT", L"", WS_CHILD | WS_VISIBLE | WS_BORDER | ES_PASSWORD | ES_AUTOHSCROLL,
        30, 132, 440, 32, hwnd, NULL, instance, NULL);
    CreateWindowW(L"BUTTON", L"開啟控制台", WS_CHILD | WS_VISIBLE | BS_DEFPUSHBUTTON,
        30, 195, 440, 44, hwnd, (HMENU)1, instance, NULL);
    CreateWindowW(L"STATIC", L"會以 Edge App 模式開啟；沒有 Edge 時改用預設瀏覽器。",
        WS_CHILD | WS_VISIBLE, 30, 255, 440, 24, hwnd, NULL, instance, NULL);

    loadConfig();
    ShowWindow(hwnd, show);
    MSG msg;
    while (GetMessageW(&msg, NULL, 0, 0)) {
        TranslateMessage(&msg);
        DispatchMessageW(&msg);
    }
    return 0;
}
