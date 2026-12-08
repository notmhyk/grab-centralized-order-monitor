import asyncio
import json
import logging
import sys
from pathlib import Path
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
import uvicorn

from config.settings import (
    PROFILE_DIR,
    SERVER_HOST,
    SERVER_PORT,
    TELEMETRY_INTERVAL_SECONDS
)
from core.storage import Storage
from core.window_manager import WindowManager
from core.telemetry import TelemetryCollector
from core.event_bus import EventBus
from core.browser_manager import BrowserManager
from core.browser_lifecycle import BrowserLifecycleManager
from api.routes import router, init_router

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] [%(name)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)]
)
logger = logging.getLogger("GrabMonitor1B.Main")

# Filter out high-frequency polling from Uvicorn terminal output
class EndpointFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        return "/api/stores/focus-request" not in msg

logging.getLogger("uvicorn.access").addFilter(EndpointFilter())

# Load store configuration
STORES_FILE = Path(__file__).resolve().parent / "config" / "stores.json"

def load_stores_config():
    if not STORES_FILE.exists():
        from setup_containers import generate_stores_config
        return generate_stores_config(30, preserve_existing=False)
    with open(STORES_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)
    for idx, s in enumerate(data, start=1):
        cur_name = s.get("name", "")
        if not cur_name:
            s["name"] = f"Store {idx:02d}"
    return data

# Global instances
storage = Storage()
window_manager = WindowManager()
telemetry_collector = TelemetryCollector()
event_bus = EventBus(storage=storage)
stores_config = load_stores_config()
lifecycle_manager = BrowserLifecycleManager(profile_dir=PROFILE_DIR)
browser_manager = BrowserManager(
    stores_config=stores_config,
    event_bus=event_bus,
    window_manager=window_manager
)

# Connect API router
init_router(storage, event_bus, browser_manager, telemetry_collector)

# Background tasks
telemetry_task = None
startup_task = None

async def telemetry_loop():
    while True:
        try:
            await asyncio.sleep(TELEMETRY_INTERVAL_SECONDS)
            metrics = telemetry_collector.get_system_metrics()
            await event_bus.publish_telemetry(metrics)
        except asyncio.CancelledError:
            break
        except Exception as e:
            logger.debug(f"Telemetry loop error: {e}")

@asynccontextmanager
async def lifespan(app: FastAPI):
    global telemetry_task, startup_task
    logger.info(f"Starting Grab Merchant Order Monitor [1-Browser Edition] on port {SERVER_PORT}...")
    
    # Silence benign Windows socket resets & shutdown transport collisions cleanly
    loop = asyncio.get_running_loop()
    def custom_exception_handler(l, context):
        exc = context.get("exception")
        str_ctx = str(context)
        if isinstance(exc, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError, AssertionError, asyncio.CancelledError, KeyboardInterrupt)):
            return
        if any(k in str_ctx for k in ["10054", "state=CLOSED", "LocalProtocolError", "Invalid HTTP request", "Event loop is closed", "_start_serving", "_loop_reading"]):
            return
        l.default_exception_handler(context)
    loop.set_exception_handler(custom_exception_handler)

    # Start telemetry broadcaster
    telemetry_task = asyncio.create_task(telemetry_loop())

    # Schedule single-browser initialization (Browser 1: Dashboard, Browser 2: Manager Login + 35 Stores)
    startup_task = asyncio.create_task(browser_manager.initialize_and_launch())

    try:
        yield
    except (asyncio.CancelledError, KeyboardInterrupt):
        pass
    finally:
        logger.info("Shutting down Grab Merchant Order Monitor...")
        if telemetry_task:
            telemetry_task.cancel()
        if startup_task:
            startup_task.cancel()
        try:
            await browser_manager.shutdown()
        except Exception:
            pass
        try:
            lifecycle_manager.terminate_all_browsers()
        except Exception:
            pass
        logger.info("Shutdown complete.")

app = FastAPI(title="Grab Merchant Order Monitor (1-Browser Edition)", lifespan=lifespan)

# Enable CORS for WebExtension & cross-origin requests
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.middleware("http")
async def add_no_cache_headers(request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/static/") or request.url.path == "/":
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    return response

# Mount static assets
STATIC_DIR = Path(__file__).resolve().parent / "static"
STATIC_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

# Include routes
app.include_router(router)

if __name__ == "__main__":
    try:
        uvicorn.run("main:app", host=SERVER_HOST, port=SERVER_PORT, log_level="info", reload=False, ws="wsproto" if False else "auto", timeout_graceful_shutdown=2)
    except (KeyboardInterrupt, SystemExit):
        pass
    except Exception as e:
        if "InvalidState" not in str(type(e).__name__) and "connection is closing" not in str(e):
            raise

