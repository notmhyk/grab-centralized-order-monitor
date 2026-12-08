import ctypes
from ctypes import wintypes
import logging
import threading
import time
from typing import Optional, List
import win32gui
import win32con
import win32process
import win32api

logger = logging.getLogger("GrabMonitor1B.WindowManager")

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

LRESULT = ctypes.c_longlong
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
user32.SetWindowsHookExW.restype = wintypes.HANDLE
user32.CallNextHookEx.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
user32.CallNextHookEx.restype = LRESULT
user32.UnhookWindowsHookEx.argtypes = [wintypes.HANDLE]
user32.UnhookWindowsHookEx.restype = wintypes.BOOL
user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostThreadMessageW.restype = wintypes.BOOL

class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", POINT),
        ("mouseData", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_ulonglong),
    ]

class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_ulonglong),
    ]

WH_KEYBOARD_LL = 13
WH_MOUSE_LL = 14

WM_KEYDOWN = 0x0100
WM_SYSKEYDOWN = 0x0104
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONDOWN = 0x0204
WM_RBUTTONUP = 0x0205
WM_MBUTTONDOWN = 0x0207
WM_MBUTTONUP = 0x0208
WM_NCLBUTTONDOWN = 0x00A1
WM_NCLBUTTONUP = 0x00A2
WM_SYSCOMMAND = 0x0112
WM_QUIT = 0x0012

SC_MINIMIZE = 0xF020
SC_CLOSE = 0xF060
GA_ROOT = 2

VK_F4 = 0x73
VK_W = 0x57
VK_Q = 0x51
VK_CONTROL = 0x11
VK_SHIFT = 0x10
VK_MENU = 0x12


class WindowManager:
    def __init__(self):
        self._cached_stores_hwnd: Optional[int] = None
        self._cached_dashboard_hwnd: Optional[int] = None
        self._guard_active = False
        self._guard_thread: Optional[threading.Thread] = None
        self._guard_thread_id: Optional[int] = None
        self._mouse_hook_cb = None
        self._kb_hook_cb = None
        self._swallow_next_lbutton_up = False

    def clear_stores_cache(self):
        """Clears the cached HWND for the Stores browser when it is closed."""
        self._cached_stores_hwnd = None

    def _is_firefox_window(self, hwnd: int) -> bool:
        """Verifies strictly that the window is a visible top-level Firefox browser window."""
        if not win32gui.IsWindow(hwnd) or not win32gui.IsWindowVisible(hwnd):
            return False
        class_name = win32gui.GetClassName(hwnd)
        if "MozillaWindowClass" not in class_name:
            return False
        try:
            import psutil
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            p = psutil.Process(pid)
            return "firefox" in p.name().lower()
        except Exception:
            return True

    def find_browser_window(self) -> Optional[int]:
        """
        Finds the Firefox browser window running the 35 Store tabs
        (strictly excluding the separate Dashboard window and any third-party apps).
        """
        dash_keywords = ("[dashboard]", "order monitor", "127.0.0.1:8767", "localhost:8767", "port 8767")
        if self._cached_stores_hwnd and self._is_firefox_window(self._cached_stores_hwnd):
            title = (win32gui.GetWindowText(self._cached_stores_hwnd) or "").lower()
            if not any(k in title for k in dash_keywords):
                return self._cached_stores_hwnd
            self._cached_stores_hwnd = None

        found_hwnds: List[int] = []

        def enum_callback(hwnd, extra):
            if not self._is_firefox_window(hwnd):
                return True
            title = (win32gui.GetWindowText(hwnd) or "").lower()
            if not title:
                return True
            if any(k in title for k in dash_keywords):
                return True
            found_hwnds.append(hwnd)
            return False

        try:
            win32gui.EnumWindows(enum_callback, None)
        except Exception as e:
            logger.debug(f"EnumWindows notice: {e}")

        if found_hwnds:
            self._cached_stores_hwnd = found_hwnds[0]
            self._disable_system_close_menu(self._cached_stores_hwnd)
            return self._cached_stores_hwnd

        return None

    def find_dashboard_window(self) -> Optional[int]:
        """
        Finds the dedicated Dashboard Firefox browser window.
        """
        dash_keywords = ("[dashboard]", "order monitor", "127.0.0.1:8767", "localhost:8767", "port 8767")
        if self._cached_dashboard_hwnd and self._is_firefox_window(self._cached_dashboard_hwnd):
            title = (win32gui.GetWindowText(self._cached_dashboard_hwnd) or "").lower()
            if any(k in title for k in dash_keywords):
                return self._cached_dashboard_hwnd
            self._cached_dashboard_hwnd = None

        found_hwnds: List[int] = []

        def enum_callback(hwnd, extra):
            if not self._is_firefox_window(hwnd):
                return True
            title = (win32gui.GetWindowText(hwnd) or "").lower()
            if any(k in title for k in dash_keywords):
                found_hwnds.append(hwnd)
                return False
            return True

        try:
            win32gui.EnumWindows(enum_callback, None)
        except Exception as e:
            logger.debug(f"EnumWindows dashboard notice: {e}")

        if found_hwnds:
            self._cached_dashboard_hwnd = found_hwnds[0]
            self._disable_system_close_menu(self._cached_dashboard_hwnd)
            return self._cached_dashboard_hwnd

        return None

    def _disable_system_close_menu(self, hwnd: Optional[int]):
        pass

    def minimize_stores_window(self) -> bool:
        return False

    def minimize_dashboard_window(self) -> bool:
        return False

    def start_close_guard(self):
        pass

    def stop_close_guard(self):
        pass

    def _is_protected_hwnd(self, hwnd: int) -> bool:
        if not hwnd:
            return False
        return hwnd == self._cached_stores_hwnd or hwnd == self._cached_dashboard_hwnd

    def _hook_loop(self):
        self._guard_thread_id = kernel32.GetCurrentThreadId()

        def mouse_proc(nCode, wParam, lParam):
            if nCode >= 0 and wParam != WM_MOUSEMOVE:
                try:
                    if wParam in (WM_LBUTTONUP, WM_NCLBUTTONUP) and self._swallow_next_lbutton_up:
                        self._swallow_next_lbutton_up = False
                        return 1

                    if wParam in (
                        WM_LBUTTONDOWN, WM_LBUTTONDBLCLK, WM_NCLBUTTONDOWN,
                        WM_MBUTTONDOWN, WM_MBUTTONUP, WM_RBUTTONDOWN, WM_RBUTTONUP
                    ):
                        info = ctypes.cast(lParam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                        x, y = info.pt.x, info.pt.y

                        fg_hwnd = user32.GetForegroundWindow()
                        target_hwnd = fg_hwnd if self._is_protected_hwnd(fg_hwnd) else None
                        if not target_hwnd:
                            pt_hwnd = user32.WindowFromPoint(info.pt)
                            if pt_hwnd:
                                root_hwnd = user32.GetAncestor(pt_hwnd, GA_ROOT)
                                if self._is_protected_hwnd(root_hwnd):
                                    target_hwnd = root_hwnd

                        if target_hwnd and win32gui.IsWindow(target_hwnd) and not win32gui.IsIconic(target_hwnd):
                            left, top, right, bottom = win32gui.GetWindowRect(target_hwnd)
                            # Account for Windows 10/11 8px invisible maximized border
                            vis_top = max(0, top) if top < 0 else top
                            screen_w = user32.GetSystemMetrics(0)
                            vis_right = min(screen_w, right) if right > screen_w else right

                            # 1. Top-Right Window 'X' Close Button (width ~48px, height ~42px)
                            if (vis_right - 52) <= x <= right and top <= y <= (vis_top + 42):
                                if wParam in (WM_LBUTTONDOWN, WM_LBUTTONDBLCLK, WM_NCLBUTTONDOWN):
                                    self._swallow_next_lbutton_up = True
                                    user32.PostMessageW(target_hwnd, WM_SYSCOMMAND, SC_MINIMIZE, 0)
                                return 1

                            # 2. Tab Strip Middle-Click (closes tab) or Right-Click (tab context menu)
                            if top <= y <= (vis_top + 44) and wParam in (
                                WM_MBUTTONDOWN, WM_MBUTTONUP, WM_RBUTTONDOWN, WM_RBUTTONUP
                            ):
                                if wParam in (WM_MBUTTONDOWN, WM_RBUTTONDOWN):
                                    user32.PostMessageW(target_hwnd, WM_SYSCOMMAND, SC_MINIMIZE, 0)
                                return 1
                except Exception:
                    pass
            return user32.CallNextHookEx(None, nCode, wParam, lParam)

        def kb_proc(nCode, wParam, lParam):
            if nCode >= 0 and wParam in (WM_KEYDOWN, WM_SYSKEYDOWN):
                try:
                    fg_hwnd = user32.GetForegroundWindow()
                    if self._is_protected_hwnd(fg_hwnd):
                        kb = ctypes.cast(lParam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                        vk = kb.vkCode
                        ctrl_down = (user32.GetAsyncKeyState(VK_CONTROL) & 0x8000) != 0
                        alt_down = (user32.GetAsyncKeyState(VK_MENU) & 0x8000) != 0 or (kb.flags & 0x20) != 0
                        shift_down = (user32.GetAsyncKeyState(VK_SHIFT) & 0x8000) != 0

                        # Block Ctrl+W, Ctrl+F4, Alt+F4, Ctrl+Shift+W, Ctrl+Shift+Q and minimize instead
                        if (
                            (vk == VK_W and ctrl_down) or
                            (vk == VK_F4 and (alt_down or ctrl_down)) or
                            (vk == VK_Q and ctrl_down and shift_down)
                        ):
                            user32.PostMessageW(fg_hwnd, WM_SYSCOMMAND, SC_MINIMIZE, 0)
                            return 1
                except Exception:
                    pass
            return user32.CallNextHookEx(None, nCode, wParam, lParam)

        self._mouse_hook_cb = HOOKPROC(mouse_proc)
        self._kb_hook_cb = HOOKPROC(kb_proc)

        h_mouse = user32.SetWindowsHookExW(WH_MOUSE_LL, self._mouse_hook_cb, None, 0)
        h_kb = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._kb_hook_cb, None, 0)

        msg = wintypes.MSG()
        try:
            while self._guard_active and user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            if h_mouse:
                user32.UnhookWindowsHookEx(h_mouse)
            if h_kb:
                user32.UnhookWindowsHookEx(h_kb)

    def _bring_hwnd_to_front(self, hwnd: Optional[int], label: str = "browser") -> bool:
        if not hwnd or not win32gui.IsWindow(hwnd):
            logger.debug(f"Could not find {label} window via win32gui (falling back to CDP).")
            return False

        try:
            if win32gui.IsIconic(hwnd):
                win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            else:
                win32gui.ShowWindow(hwnd, win32con.SW_SHOW)
            self._force_foreground_window(hwnd)
            return True
        except Exception as e:
            logger.error(f"Error bringing {label} window to front: {e}")
            return False

    def bring_browser_window_to_front(self) -> bool:
        """
        Unhides/restores and brings the Stores + Manager Login browser window to the foreground
        without forcing full-screen maximization.
        """
        hwnd = self.find_browser_window()
        return self._bring_hwnd_to_front(hwnd, "stores browser")

    def find_store_window(self, store_id: str) -> Optional[int]:
        """
        Finds the Chromium window for a specific store by its unique document title tag [store_id].
        """
        dash_keywords = ("[dashboard]", "order monitor", "127.0.0.1:8767", "localhost:8767", "port 8767")
        tag = f"[{store_id.lower()}]"
        found_hwnds: List[int] = []

        def enum_callback(hwnd, extra):
            if not self._is_firefox_window(hwnd):
                return True
            title = (win32gui.GetWindowText(hwnd) or "").lower()
            if not title or any(k in title for k in dash_keywords):
                return True
            if tag in title:
                found_hwnds.append(hwnd)
                return False
            return True

        try:
            win32gui.EnumWindows(enum_callback, None)
        except Exception as e:
            logger.debug(f"EnumWindows store notice: {e}")

        return found_hwnds[0] if found_hwnds else None

    def bring_store_window_to_front(self, store_id: str) -> bool:
        """
        Brings the specific store window to the front, docked beside Dashboard.
        Hides other background store windows to maintain a clean 2-window desktop experience.
        """
        target_hwnd = self.find_store_window(store_id)
        if not target_hwnd:
            target_hwnd = self.find_browser_window()

        if target_hwnd:
            dash_hwnd = self.find_dashboard_window()
            # Cleanly hide other store windows so desktop stays neat
            def hide_other_stores(h, _):
                if h != target_hwnd and h != dash_hwnd and win32gui.IsWindow(h) and win32gui.IsWindowVisible(h):
                    cls = win32gui.GetClassName(h)
                    if "Chrome_WidgetWin" in cls or "MozillaWindowClass" in cls:
                        t = (win32gui.GetWindowText(h) or "").lower()
                        if any(kw in t for kw in ["[store_", "[manager]"]):
                            try:
                                win32gui.ShowWindow(h, win32con.SW_HIDE)
                            except Exception:
                                pass
                return True
            try:
                win32gui.EnumWindows(hide_other_stores, None)
            except Exception:
                pass

            return self._bring_hwnd_to_front(target_hwnd, f"store {store_id}")
        return False

    def bring_manager_window_to_front(self) -> bool:
        """
        Brings the manager login window to the front, hiding other store windows.
        """
        target_hwnd = self.find_manager_window()
        if not target_hwnd:
            target_hwnd = self.find_browser_window()

        if target_hwnd:
            dash_hwnd = self.find_dashboard_window()
            def hide_other_stores(h, _):
                if h != target_hwnd and h != dash_hwnd and win32gui.IsWindow(h) and win32gui.IsWindowVisible(h):
                    cls = win32gui.GetClassName(h)
                    if "Chrome_WidgetWin" in cls or "MozillaWindowClass" in cls:
                        t = (win32gui.GetWindowText(h) or "").lower()
                        if "[store_" in t:
                            try:
                                win32gui.ShowWindow(h, win32con.SW_HIDE)
                            except Exception:
                                pass
                return True
            try:
                win32gui.EnumWindows(hide_other_stores, None)
            except Exception:
                pass

            return self._bring_hwnd_to_front(target_hwnd, "manager login")
        return False

    def bring_dashboard_window_to_front(self) -> bool:
        """
        Unhides/restores and brings the Dashboard browser window to the foreground
        without forcing full-screen maximization.
        """
        hwnd = self.find_dashboard_window()
        return self._bring_hwnd_to_front(hwnd, "dashboard browser")

    def snap_side_by_side(self) -> bool:
        """
        Positions Dashboard on Left (~38%) and Stores Browser on Right (~62%)
        without full-screen maximizing either window.
        """
        try:
            dash_hwnd = self.find_dashboard_window()
            if not dash_hwnd:
                return False

            # Monitor working area (excluding Windows taskbar)
            work_area = win32api.GetMonitorInfo(win32api.MonitorFromWindow(dash_hwnd, win32con.MONITOR_DEFAULTTONEAREST))["Work"]
            left, top, right, bottom = work_area
            screen_width = right - left
            screen_height = bottom - top

            dash_width = int(screen_width * 0.38)
            stores_width = screen_width - dash_width

            if win32gui.IsZoomed(dash_hwnd) or win32gui.IsIconic(dash_hwnd):
                win32gui.ShowWindow(dash_hwnd, win32con.SW_RESTORE)

            # Snap Dashboard to Left
            win32gui.SetWindowPos(
                dash_hwnd, win32con.HWND_TOP,
                left, top, dash_width, screen_height,
                win32con.SWP_SHOWWINDOW
            )

            # Snap all store and manager windows to Right
            dash_keywords = ("[dashboard]", "order monitor", "127.0.0.1:8767", "localhost:8767", "port 8767")
            all_store_hwnds: List[int] = []

            def enum_cb(h, _):
                if not self._is_firefox_window(h):
                    return True
                t = (win32gui.GetWindowText(h) or "").lower()
                if t and not any(k in t for k in dash_keywords):
                    all_store_hwnds.append(h)
                return True

            try:
                win32gui.EnumWindows(enum_cb, None)
            except Exception:
                pass

            for s_hwnd in all_store_hwnds:
                try:
                    if win32gui.IsZoomed(s_hwnd) or win32gui.IsIconic(s_hwnd):
                        win32gui.ShowWindow(s_hwnd, win32con.SW_RESTORE)
                    win32gui.SetWindowPos(
                        s_hwnd, win32con.HWND_NOTOPMOST,
                        left + dash_width, top, stores_width, screen_height,
                        win32con.SWP_SHOWWINDOW
                    )
                except Exception:
                    pass

            self._force_foreground_window(dash_hwnd)
            logger.info(f"Windows snapped side-by-side: Dashboard ({dash_width}px), Stores ({stores_width}px, {len(all_store_hwnds)} windows)")
            return True
        except Exception as e:
            logger.error(f"Error positioning side-by-side: {e}")
            return False

    def _force_foreground_window(self, hwnd: int):
        try:
            fore_hwnd = win32gui.GetForegroundWindow()
            if fore_hwnd == hwnd:
                return

            current_thread_id = win32api.GetCurrentThreadId()
            fore_thread_id, _ = win32process.GetWindowThreadProcessId(fore_hwnd)
            target_thread_id, _ = win32process.GetWindowThreadProcessId(hwnd)

            if current_thread_id != target_thread_id:
                win32process.AttachThreadInput(current_thread_id, target_thread_id, True)
            if fore_thread_id != target_thread_id and fore_thread_id != 0:
                win32process.AttachThreadInput(fore_thread_id, target_thread_id, True)

            win32gui.BringWindowToTop(hwnd)
            win32gui.SetForegroundWindow(hwnd)

            if current_thread_id != target_thread_id:
                win32process.AttachThreadInput(current_thread_id, target_thread_id, False)
            if fore_thread_id != target_thread_id and fore_thread_id != 0:
                win32process.AttachThreadInput(fore_thread_id, target_thread_id, False)
        except Exception:
            try:
                win32gui.SetForegroundWindow(hwnd)
            except Exception:
                pass
