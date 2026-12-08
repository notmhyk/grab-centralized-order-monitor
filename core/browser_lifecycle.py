import os
import sys
import time
import logging
import threading
import atexit
import signal
import subprocess
from pathlib import Path
from typing import Optional

logger = logging.getLogger("GrabMonitor1B.Lifecycle")

# Windows API constants and ctypes definitions
IS_WINDOWS = sys.platform == "win32"

if IS_WINDOWS:
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.windll.kernel32

    # Job Object Limit Flags
    JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
    JobObjectExtendedLimitInformation = 9
    PROCESS_ALL_ACCESS = 0x1F0FFF

    class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", wintypes.LARGE_INTEGER),
            ("PerJobUserTimeLimit", wintypes.LARGE_INTEGER),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class IO_COUNTERS(ctypes.Structure):
        _fields_ = [
            ("ReadOperationCount", ctypes.c_ulonglong),
            ("WriteOperationCount", ctypes.c_ulonglong),
            ("OtherOperationCount", ctypes.c_ulonglong),
            ("ReadTransferCount", ctypes.c_ulonglong),
            ("WriteTransferCount", ctypes.c_ulonglong),
            ("OtherTransferCount", ctypes.c_ulonglong),
        ]

    class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
            ("IoInfo", IO_COUNTERS),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryLimit", ctypes.c_size_t),
            ("PeakJobMemoryLimit", ctypes.c_size_t),
        ]

    # Console Control Handler callback signature
    PHANDLER_ROUTINE = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.DWORD)

class BrowserLifecycleManager:
    """
    Manages the lifecycle of Firefox browser windows (Dashboard & Store Tabs).
    Guarantees that when the black CMD terminal or Python process exits, terminates,
    or has its 'X' button clicked, all Firefox browser processes are immediately
    terminated so no orphaned windows or processes remain.
    """
    _instance = None

    def __new__(cls, *args, **kwargs):
        if cls._instance is None:
            cls._instance = super(BrowserLifecycleManager, cls).__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self, profile_dir: Optional[Path] = None):
        if self._initialized:
            return
        self._initialized = True
        self.profile_dir = profile_dir
        self.managed_pids = set()
        self.job_handle = None
        self._watchdog_thread = None
        self._shutting_down = False
        self._ctrl_handler_ref = None

        if IS_WINDOWS:
            self._init_job_object()
            self._init_console_ctrl_handler()

        self._init_signals()
        self._start_parent_watchdog()

    def _init_job_object(self):
        """Initializes a Windows Job Object configured to kill all child processes when the job closes."""
        try:
            self.job_handle = kernel32.CreateJobObjectW(None, None)
            if not self.job_handle:
                logger.warning("Failed to create Job Object. Fallback process tracking active.")
                return

            info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
            info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            success = kernel32.SetInformationJobObject(
                self.job_handle,
                JobObjectExtendedLimitInformation,
                ctypes.byref(info),
                ctypes.sizeof(info)
            )
            if success:
                logger.info("Windows Job Object initialized with KILL_ON_JOB_CLOSE limit.")
            else:
                logger.warning(f"SetInformationJobObject failed with code {kernel32.GetLastError()}.")
        except Exception as e:
            logger.warning(f"Error configuring Job Object: {e}")

    def _init_console_ctrl_handler(self):
        """Installs a native Windows console control handler to catch the CMD 'X' close button."""
        try:
            def handler(ctrl_type):
                # 0 = CTRL_C_EVENT, 1 = CTRL_BREAK_EVENT, 2 = CTRL_CLOSE_EVENT
                # 5 = CTRL_LOGOFF_EVENT, 6 = CTRL_SHUTDOWN_EVENT
                logger.info(f"Console control signal ({ctrl_type}) detected. Terminating browser windows...")
                self.terminate_all_browsers()
                return False  # Pass to next handler / allow process exit

            self._ctrl_handler_ref = PHANDLER_ROUTINE(handler)
            res = kernel32.SetConsoleCtrlHandler(self._ctrl_handler_ref, True)
            if res:
                logger.info("Console Ctrl-Close handler registered successfully.")
        except Exception as e:
            logger.debug(f"Note installing console control handler: {e}")

    def _init_signals(self):
        """Registers atexit and POSIX/Python signal handlers."""
        atexit.register(self.terminate_all_browsers)
        try:
            signal.signal(signal.SIGINT, self._signal_handler)
            signal.signal(signal.SIGTERM, self._signal_handler)
            if hasattr(signal, "SIGBREAK"):
                signal.signal(signal.SIGBREAK, self._signal_handler)
        except Exception:
            pass

    def _signal_handler(self, sig, frame):
        logger.info(f"Received exit signal {sig}. Terminating browser windows...")
        self.terminate_all_browsers()
        sys.exit(0)

    def register_process(self, proc: subprocess.Popen):
        """Registers a newly spawned browser process with the Job Object and PID tracking list."""
        if not proc or not proc.pid:
            return

        pid = proc.pid
        self.managed_pids.add(pid)
        logger.info(f"Registered Firefox root process [PID: {pid}] with lifecycle manager.")

        if IS_WINDOWS and self.job_handle:
            try:
                hProc = kernel32.OpenProcess(PROCESS_ALL_ACCESS, False, pid)
                if hProc:
                    res = kernel32.AssignProcessToJobObject(self.job_handle, hProc)
                    kernel32.CloseHandle(hProc)
                    if res:
                        logger.info(f"Assigned Firefox PID {pid} to auto-kill Job Object.")
                    else:
                        logger.warning(f"AssignProcessToJobObject failed for PID {pid} (code: {kernel32.GetLastError()}).")
            except Exception as e:
                logger.debug(f"Note assigning process to Job Object: {e}")

    def _start_parent_watchdog(self):
        """
        Monitors the parent CMD terminal process. If the parent CMD process terminates
        abruptly, the watchdog immediately shuts down all managed browser processes.
        """
        if not IS_WINDOWS:
            return

        parent_pid = os.getppid()

        def watchdog():
            import psutil
            try:
                parent_proc = psutil.Process(parent_pid)
            except Exception:
                return

            while not self._shutting_down:
                time.sleep(1.0)
                try:
                    if not parent_proc.is_running() or parent_proc.status() == psutil.STATUS_ZOMBIE:
                        logger.warning(f"Parent terminal [PID {parent_pid}] exited. Closing browser windows...")
                        self.terminate_all_browsers()
                        os._exit(0)
                except Exception:
                    # Parent process handle lost or dead
                    logger.warning(f"Parent terminal [PID {parent_pid}] no longer reachable. Closing browser windows...")
                    self.terminate_all_browsers()
                    os._exit(0)

        self._watchdog_thread = threading.Thread(target=watchdog, daemon=True, name="ParentWatchdog")
        self._watchdog_thread.start()

    def terminate_all_browsers(self):
        """
        Forcefully terminates all Firefox browser processes (main process, child content processes,
        and any process attached to the stores profile).
        """
        if self._shutting_down:
            return
        self._shutting_down = True

        logger.info("Executing comprehensive browser termination...")

        # 1. Kill directly managed process trees
        import psutil
        for pid in list(self.managed_pids):
            try:
                if psutil.pid_exists(pid):
                    parent = psutil.Process(pid)
                    children = parent.children(recursive=True)
                    for child in children:
                        try:
                            child.kill()
                        except Exception:
                            pass
                    parent.kill()
                    logger.info(f"Killed Firefox process tree for root PID {pid}.")
            except Exception:
                pass

        # 2. Terminate any lingering Firefox process associated with this profile
        profile_hint = "firefox_stores_profile"
        try:
            for p in psutil.process_iter(['pid', 'name', 'cmdline']):
                try:
                    p_name = (p.info.get('name') or "").lower()
                    if 'firefox' in p_name:
                        cmdline = " ".join(p.info.get('cmdline') or []).lower()
                        if profile_hint in cmdline or (self.profile_dir and str(self.profile_dir).lower() in cmdline):
                            p.kill()
                            logger.info(f"Killed lingering Firefox process [PID {p.info.get('pid')}].")
                except Exception:
                    pass
        except Exception:
            pass

        # 3. Final safety net: taskkill by window title / commandline filter
        if IS_WINDOWS:
            try:
                subprocess.run(
                    ["taskkill", "/F", "/IM", "firefox.exe", "/FI", f"COMMANDLINE like *{profile_hint}*"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL
                )
            except Exception:
                pass

        logger.info("Browser termination sequence completed.")

