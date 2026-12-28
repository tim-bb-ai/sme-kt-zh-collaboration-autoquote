import ctypes
import sys
from ctypes import wintypes


# The program that reads a file from outside gives up its own rights before it opens the file (Windows): it cannot start another
# program, takes a limited amount of memory, and cannot write to the user's files. So a prepared file that finds a fault in one of the
# libraries still gets nowhere. Elsewhere only the time limit applies (see isolated.py).
MAX_MEMORY_BYTES = 3 * 1024 * 1024 * 1024

_ACTIVE_PROCESS, _PROCESS_MEMORY, _DIE_ON_UNHANDLED_EXCEPTION = 0x8, 0x100, 0x400
_BASIC_UI_RESTRICTIONS, _EXTENDED_LIMIT_INFORMATION = 4, 9
_ALL_UI_RESTRICTIONS = 0xFF
_TOKEN_ADJUST_DEFAULT, _TOKEN_QUERY = 0x80, 0x8
_TOKEN_INTEGRITY_LEVEL, _GROUP_INTEGRITY = 25, 0x20
_LOW_INTEGRITY = "S-1-16-4096"


class _BasicLimits(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64),
        ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class _ExtendedLimits(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _BasicLimits),
        ("IoInfo", ctypes.c_uint64 * 6),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


class _MandatoryLabel(ctypes.Structure):
    _fields_ = [("Sid", ctypes.c_void_p), ("Attributes", wintypes.DWORD)]


# Raises OSError when Windows refuses; the file is then not read.
def give_up_rights() -> None:
    if sys.platform != "win32":
        return
    _limit_process()
    _lower_integrity()


def _limit_process() -> None:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    limits = _ExtendedLimits(ProcessMemoryLimit=MAX_MEMORY_BYTES)
    limits.BasicLimitInformation.LimitFlags = _ACTIVE_PROCESS | _PROCESS_MEMORY | _DIE_ON_UNHANDLED_EXCEPTION
    limits.BasicLimitInformation.ActiveProcessLimit = 1
    ui_limits = wintypes.DWORD(_ALL_UI_RESTRICTIONS)

    # The handle stays open until the program ends.
    def join_job(*settings) -> bool:
        job = _checked(kernel32.CreateJobObjectW(None, None))
        for kind, value in settings:
            _checked(kernel32.SetInformationJobObject(job, kind, ctypes.byref(value), ctypes.sizeof(value)))
        return bool(kernel32.AssignProcessToJobObject(job, kernel32.GetCurrentProcess()))

    # A program that already runs in a job (some machines start every program in one) takes no job with limits on windows and clipboard.
    if not join_job((_EXTENDED_LIMIT_INFORMATION, limits), (_BASIC_UI_RESTRICTIONS, ui_limits)):
        _checked(join_job((_EXTENDED_LIMIT_INFORMATION, limits)))


# Low integrity, as browsers use it for web pages: reading works, writing to the user's files and settings does not.
def _lower_integrity() -> None:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    advapi32.ConvertStringSidToSidW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p)]
    advapi32.SetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    token, sid = wintypes.HANDLE(), ctypes.c_void_p()
    _checked(advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), _TOKEN_ADJUST_DEFAULT | _TOKEN_QUERY, ctypes.byref(token)))
    try:
        _checked(advapi32.ConvertStringSidToSidW(_LOW_INTEGRITY, ctypes.byref(sid)))
        label = _MandatoryLabel(sid, _GROUP_INTEGRITY)
        _checked(advapi32.SetTokenInformation(token, _TOKEN_INTEGRITY_LEVEL, ctypes.byref(label), ctypes.sizeof(label)))
    finally:
        kernel32.LocalFree(sid)
        kernel32.CloseHandle(token)


def _checked(result):
    if not result:
        raise ctypes.WinError(ctypes.get_last_error())
    return result
