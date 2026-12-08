import psutil
import logging
from typing import Dict, Any

logger = logging.getLogger("GrabMonitor1B.Telemetry")

class TelemetryCollector:
    def __init__(self):
        pass

    def get_system_metrics(self) -> Dict[str, Any]:
        try:
            mem = psutil.virtual_memory()
            cpu_percent = psutil.cpu_percent(interval=None)
            
            # Count active browser processes (Firefox / Chromium) belonging to this monitor instance
            browser_proc_count = 0
            browser_rss_bytes = 0
            
            for p in psutil.process_iter(['name', 'memory_info', 'cmdline']):
                try:
                    name = (p.info.get('name') or '').lower()
                    if 'firefox' in name or 'chrome' in name or 'chromium' in name or 'msedge' in name:
                        cmdline = " ".join(p.info.get('cmdline') or [])
                        if "GrabMerchantMonitor" in cmdline or "centralized" in cmdline or "playwright" in cmdline or "firefox" in name:
                            browser_proc_count += 1
                            mem_info = p.info.get('memory_info')
                            if mem_info:
                                browser_rss_bytes += mem_info.rss
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass

            # Fallback if cmdline is restricted: count all browser processes
            if browser_proc_count == 0:
                for p in psutil.process_iter(['name', 'memory_info']):
                    try:
                        name = (p.info.get('name') or '').lower()
                        if 'firefox' in name or 'chrome' in name or 'chromium' in name:
                            browser_proc_count += 1
                            mem_info = p.info.get('memory_info')
                            if mem_info:
                                browser_rss_bytes += mem_info.rss
                    except (psutil.NoSuchProcess, psutil.AccessDenied):
                        pass

            return {
                "cpu_percent": round(cpu_percent, 1),
                "ram_total_gb": round(mem.total / (1024**3), 2),
                "ram_used_gb": round(mem.used / (1024**3), 2),
                "ram_available_gb": round(mem.available / (1024**3), 2),
                "ram_percent": round(mem.percent, 1),
                "chromium_processes": browser_proc_count,
                "chromium_ram_mb": round(browser_rss_bytes / (1024**2), 1)
            }
        except Exception as e:
            logger.error(f"Failed to gather telemetry: {e}")
            return {
                "cpu_percent": 0.0,
                "ram_total_gb": 0.0,
                "ram_used_gb": 0.0,
                "ram_available_gb": 0.0,
                "ram_percent": 0.0,
                "chromium_processes": 0,
                "chromium_ram_mb": 0.0
            }

