"""Полное Win32-имя exe, если psutil вернул неполный путь без диска."""

import ctypes
import sys
from ctypes import wintypes
from functools import cache


@cache
def _kernel32():
    if sys.platform != "win32":
        raise OSError("Запрос пути процесса поддерживается только в Windows")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    kernel.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    kernel.ProcessIdToSessionId.argtypes = [wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    kernel.ProcessIdToSessionId.restype = wintypes.BOOL
    return kernel


def query_image_path(pid: int) -> str:
    kernel = _kernel32()
    # Только чтение имени, без прав завершения/изменения процесса.
    handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        buffer = ctypes.create_unicode_buffer(32768)
        size = wintypes.DWORD(len(buffer))
        if not kernel.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            raise ctypes.WinError(ctypes.get_last_error())
        return buffer.value
    finally:
        kernel.CloseHandle(handle)


def query_session_id(pid: int) -> int | None:
    """Неизвестная/недоступная сессия не даёт права закрывать процесс по белому списку."""
    try:
        kernel = _kernel32()
        session_id = wintypes.DWORD()
        if kernel.ProcessIdToSessionId(pid, ctypes.byref(session_id)):
            return session_id.value
    except OSError:
        pass
    return None
