"""Keep desktop-owned services inside a process tree that can be stopped as a unit."""
import os
import signal
import threading


def windows_job():
    # The worker keeps the only handle. Windows also reaps its descendants if
    # the worker is terminated before Python cleanup or if the parent is gone.
    import ctypes as c
    from ctypes import wintypes as w

    class BasicLimits(c.Structure):
        _fields_ = [("process_time", c.c_longlong), ("job_time", c.c_longlong), ("flags", w.DWORD),
                    ("min_ws", c.c_size_t), ("max_ws", c.c_size_t), ("active", w.DWORD),
                    ("affinity", c.c_size_t), ("priority", w.DWORD), ("schedule", w.DWORD)]

    class ExtendedLimits(c.Structure):
        _fields_ = [("basic", BasicLimits), ("io", c.c_ulonglong * 6),
                    ("process_memory", c.c_size_t), ("job_memory", c.c_size_t),
                    ("peak_process", c.c_size_t), ("peak_job", c.c_size_t)]

    kernel = c.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.argtypes, kernel.CreateJobObjectW.restype = (w.LPVOID, w.LPCWSTR), w.HANDLE
    kernel.SetInformationJobObject.argtypes = (w.HANDLE, c.c_int, w.LPVOID, w.DWORD)
    kernel.SetInformationJobObject.restype = w.BOOL
    kernel.GetCurrentProcess.argtypes, kernel.GetCurrentProcess.restype = (), w.HANDLE
    kernel.AssignProcessToJobObject.argtypes, kernel.AssignProcessToJobObject.restype = (w.HANDLE, w.HANDLE), w.BOOL
    kernel.CloseHandle.argtypes, kernel.CloseHandle.restype = (w.HANDLE,), w.BOOL
    job = kernel.CreateJobObjectW(None, None)
    if not job:
        raise c.WinError(c.get_last_error())
    limits = ExtendedLimits()
    limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not (kernel.SetInformationJobObject(job, 9, c.byref(limits), c.sizeof(limits))
            and kernel.AssignProcessToJobObject(job, kernel.GetCurrentProcess())):
        error = c.WinError(c.get_last_error())
        kernel.CloseHandle(job)
        raise error
    return job


class OwnedTree:
    def __init__(self):
        self.group = None
        self.job = None
        if os.name == "nt":
            self.job = windows_job()
        else:
            if os.getpgrp() != os.getpid() or os.getsid(0) != os.getpid():
                raise RuntimeError("Start the desktop worker in its own process session")
            self.group = os.getpid()

    def arm_deadline(self):
        timer = threading.Timer(10, self.reap)
        timer.daemon = True
        timer.start()

    def reap(self):
        # Stdio EOF also takes this path when Electron was already killed.
        # After application-level cleanup, reap even untracked grandchildren.
        if self.group is not None:
            os.killpg(self.group, signal.SIGKILL)
        else:
            os._exit(0)  # The kernel closes the non-inherited Job Object handle.
