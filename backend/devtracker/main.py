"""FastAPI application entry point."""
import os
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from api.external_guard import external_guard_response
from api.miniapp_routes import local_router as miniapp_local_router
from api.miniapp_routes import router as miniapp_router
from api.routes import router
from devtracker.config import get_config
from devtracker.db import init_db, load_intervals_from_db, save_interval_to_db
from devtracker.engine import get_engine
from devtracker.foreground_monitor import ForegroundMonitor
from devtracker.idle_monitor import IdleMonitor
from devtracker.scheduler import ReportScheduler
from telegram.bot import TelegramBot


@asynccontextmanager
async def lifespan(app):
    init_db()
    engine = get_engine()
    # Restore persisted history from SQLite and persist future closed intervals.
    engine._on_close = save_interval_to_db
    try:
        engine.add_intervals(load_intervals_from_db())
    except Exception:
        pass

    # DEVTRACKER_MONITORS=false runs a collector-only instance (browser extension
    # and external clients supply all events; local OS polling is disabled).
    monitors_enabled = os.getenv("DEVTRACKER_MONITORS", "true").strip().lower() not in ("0", "false", "no", "off")
    monitor = None
    fg = None
    if monitors_enabled:
        monitor = IdleMonitor(
            engine,
            poll_interval=0.5,
            idle_timeout=None,  # read effective_config().idle_timeout_seconds (default 600)
        )
        monitor.start()
        fg = ForegroundMonitor(engine, poll_interval=1.0, enabled=True)
        fg.start()
    scheduler = ReportScheduler()
    try:
        scheduler.start()
    except Exception:
        pass
    telegram_bot = TelegramBot()
    try:
        telegram_bot.start_polling()
    except Exception:
        pass

    # Periodic checkpoint of the open interval so even a hard process kill
    # loses at most a few seconds of activity on restart.
    import threading

    checkpoint_stop = threading.Event()

    def _checkpoint_loop():
        while not checkpoint_stop.wait(5.0):
            try:
                snap = engine.snapshot_current(time.time())
                if snap is not None:
                    save_interval_to_db(snap)
            except Exception:
                pass

    checkpoint_thread = threading.Thread(target=_checkpoint_loop, name="devtracker-checkpoint", daemon=True)
    checkpoint_thread.start()

    app.state.engine = engine
    app.state.monitor = monitor
    app.state.foreground_monitor = fg
    app.state.scheduler = scheduler
    app.state.telegram_bot = telegram_bot
    try:
        yield
    finally:
        checkpoint_stop.set()
        try:
            telegram_bot.stop_polling()
        except Exception:
            pass
        try:
            scheduler.stop()
        except Exception:
            pass
        if fg is not None:
            try:
                fg.stop()
            except Exception:
                pass
        if monitor is not None:
            monitor.stop()
        engine.finalize(time.time())
        engine._on_close = None


app = FastAPI(title="DevTracker", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:8765", "http://localhost:8765", "null"],
    allow_origin_regex=r"^(moz-extension|chrome-extension)://.*$",
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(router)
app.include_router(miniapp_router)
app.include_router(miniapp_local_router)


@app.middleware("http")
async def _miniapp_no_store_headers(request, call_next):
    blocked = external_guard_response(request)
    if blocked is not None:
        return blocked
    response = await call_next(request)
    path = request.url.path
    if path.startswith("/api/miniapp/") or path.startswith("/api/miniapp-local/"):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Vary"] = "Authorization"
    if path == "/miniapp" or path.startswith("/miniapp/"):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
    return response


# Serve Telegram Mini App static build at /miniapp BEFORE dashboard mounted at /.
_project_root = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
_miniapp_dist = os.path.join(_project_root, "miniapp", "dist")
if os.path.isdir(_miniapp_dist):
    app.mount("/miniapp", StaticFiles(directory=_miniapp_dist, html=True), name="miniapp")
else:
    @app.get("/miniapp", include_in_schema=False)
    @app.get("/miniapp/", include_in_schema=False)
    async def _miniapp_not_built():
        return HTMLResponse(
            "<!doctype html><html lang='ru'><meta charset='utf-8'><title>DevTracker Mini App</title>"
            "<body style='background:#0b0f19;color:#e5e7eb;font-family:sans-serif;padding:32px'>"
            "<h2>Mini App ещё не собран</h2>"
            "<p>Выполните в каталоге <code>miniapp/</code> команды <code>npm install</code> и "
            "<code>npm run build</code>, затем перезапустите backend.</p></body></html>",
            status_code=503,
        )

# Serve dashboard if present (unchanged, at /).
_dashboard = os.path.join(_project_root, "dashboard")
if os.path.isdir(_dashboard):
    app.mount("/", StaticFiles(directory=_dashboard, html=True), name="dashboard")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=get_config().host, port=get_config().port)

