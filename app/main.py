"""AI Video Studio - FastAPI app. Run: ./run.sh  → http://127.0.0.1:8000

Approval gates (nothing expensive runs before the step before it is approved):
research → script → voice → test image → all images → test video → all clips → review → done

The HTTP routes live in app/api/ (one router per area); the work runs in app/pipeline/.
"""
import contextlib
import re
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import MutableHeaders

from app.ai import voices
from app.api import autopilot as autopilot_api
from app.api import reservoir_api
from app.api import storybooks_api
from app.api import media_backup_api
from app.api import references as references_api
from app.api import (approvals, grow, publish_page, assistant, bhim, branding as branding_api, channels as channels_api, doctor as doctor_api, agents as agents_api, guidelines as guidelines_api, remote as remote_api, tracking as tracking_api,
                     editing, files, health, projects, sounds, spend, system, workspace)
from app.bhim import store as bstore
from app.core import config, instance, logs, metrics, ui_bundle
from app.core.asgi import watch_start
from app.core import remote
from app.core import costs, language
from app.core.errors import BudgetStop
from app.core.security import LocalOnly
from app.studio import assets, branding, channels, growth, storage, takes
from app.api import takes as takes_api
from app.api import earnings as earnings_api


def recover_interrupted_jobs() -> None:
    """If the server stopped mid-job, mark unfinished work and reconcile the record with the files."""
    for p in storage.list_projects():
        try:                        # finish takes, rollbacks and recordings a kill cut off, before files are compared
            for done in takes.recover(p["slug"]):
                storage.log(p["slug"], f"Recovered on startup: {done}")
        except Exception as e:  # noqa: BLE001 - one damaged project never stops the studio starting
            logs.record("assets", e)

        def fn(d):
            if (d.get("job") or {}).get("state") == "running" and d["job"].get("message", "").startswith("Stopping"):
                d["job"].update(state="stopped", message="Stopped by you. Resume continues from here.")
            elif (d.get("job") or {}).get("state") == "running":
                d["job"].update(state="error", message="Interrupted (server restarted). Click Resume.", interrupted=True,
                                updated_at=time.time())
                d.setdefault("log", []).append({"at": time.time(), "event": "Server restarted mid-step; marked for resume"})
            if (d.get("job") or {}).get("state") == "stopped":
                d["saved_queue"] = []
            else:       # the step that was cut off is resumed from its checkpoint; the ones waiting stay saved
                d["saved_queue"] = [e for e in d.get("saved_queue") or [] if e.get("state") != "running"]
            d["queue"] = []
            for s in storage.all_shots(d):
                for k in ("image_status", "clip_status"):
                    if s.get(k) == "running":
                        s[k] = "failed"
                        s["error"] = "Interrupted"
            for t in (d.get("test") or {}).values():
                if t.get("status") == "running":
                    t["status"] = "failed"
            if not d.get("cleaned"):
                for change in storage.reconcile(d, d["slug"]):
                    d.setdefault("log", []).append({"at": time.time(), "event": f"Reconciled on startup: {change}"})
        storage.update(p["slug"], fn)


def _start_db() -> None:
    """Migrate the studio database in the background (the studio runs without it)."""
    import threading

    from app.studio import prefs
    prefs.apply()                       # saved settings (file mirror) right away; the database copy follows

    def go():
        try:
            from app import db
            db.migrate()
            prefs.startup()
            from app.studio import tracking
            tracking.startup()          # close runs the last session left open, load what waited in the spool, copy every chat
        except Exception as e:  # noqa: BLE001
            logs.get("db").warning("database not ready: %s", str(e)[:200])
    threading.Thread(target=go, daemon=True, name="db-migrate").start()


def _start_revive() -> None:
    from app.studio import revive
    revive.start()


def _start_autopilot() -> None:
    """Growth autopilot: while YouTube is connected, sync daily and re-analyse weekly (or after a new upload)."""
    import threading
    import time as _t

    from app.studio import autonomy, growth

    def loop():
        costs.own_accord.set(True)          # nothing this loop starts may pay without your approval
        _t.sleep(120)                       # let the studio start first
        from app.core import tasks
        while True:      # a background task (listed on Runs & queue while it works; quiet when nothing was due)
            tasks.submit("autopilot", "Growth autopilot: sync, analysis, demand map", lambda say: growth.autopilot_tick(),
                         key="autopilot", link="#grow", quiet=True)
            if autonomy.is_autonomy_enabled():
                tasks.submit("measurement", "Ingest public signals and capture YouTube horizons",
                             lambda say: growth.measurement_tick(), key="measurement", link="#grow", quiet=True)
            _t.sleep(3 * 3600)
    threading.Thread(target=loop, daemon=True, name="growth-autopilot").start()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    logs.setup()
    instance.acquire(storage.PROJECTS_DIR)  # refuse to run twice on the same projects folder
    voices.refresh_in_background()  # fetches/refreshes Google's voice library weekly
    from app.bhim import orchestrator
    orchestrator.recover_on_startup()
    recover_interrupted_jobs()
    _start_revive()                     # resume what the restart (or a later sleep) cut off
    from app.core import tasks
    tasks.restore()                      # the agents' history (interrupted ones marked)
    from app.bhim import factory
    factory.load_custom()                # agents promoted from the Agent Factory
    from app.studio import backup, trash
    trash.purge_expired()
    backup.start_daily()
    _start_autopilot()
    _start_db()
    from app.studio.autonomy import AutonomyScheduler
    scheduler = AutonomyScheduler()
    scheduler.start()
    from app.studio import doctor
    doctor.start_background()            # the Studio Doctor audits in the background (free: local data only)
    from app.core import remote as _remote
    _remote.start_listener(app)          # off unless you enabled it: private address, TLS, signed devices only
    logs.get("app").info("AI Video Studio started")
    try:
        yield
    finally:
        scheduler.stop()
        _remote.stop_listener()
        instance.release()


class BudgetGuard:
    """Each request is its own job for the spending limit, and a stop becomes a plain message for the screen."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        # work a request does for a video is that video's spending, whichever route does it
        video = re.match(r"^/api/projects/([^/]+)/", scope.get("path", ""))
        billed = costs.project.set(video.group(1)) if video else None
        # EN: a request about a video works in that video's language (Hindi when the project can't be read)
        spoken = language.using(language.of_project(video.group(1))) if video else contextlib.nullcontext()
        try:
            with costs.job("request"), spoken:
                await self.app(scope, receive, send)
        except BudgetStop as e:        # raised before any answer was started
            await JSONResponse({"detail": str(e)}, status_code=409)(scope, receive, send)
        except assets.Locked as e:     # likewise: a locked take is refused before anything is changed
            await JSONResponse({"detail": str(e), "locked": True}, status_code=409)(scope, receive, send)
        except assets.Busy as e:       # and a file another step is writing
            await JSONResponse({"detail": str(e), "busy": True}, status_code=409)(scope, receive, send)
        finally:
            if billed:
                costs.project.reset(billed)


app = FastAPI(title="AI Video Studio", lifespan=lifespan)
app.add_middleware(BudgetGuard)          # added first = innermost: the paid work of a request happens inside it
app.add_middleware(LocalOnly)
app.add_middleware(logs.RequestErrors)
app.add_middleware(metrics.Timing)              # local timings for the Doctor's UX audit


class BrowserChannel:
    """Each browser carries its own channel profile (a cookie); everything this request starts works for that channel."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        tok = growth._browser.set(growth.browser_choice(Request(scope).cookies.get(growth.COOKIE)))
        try:
            # EN: pages that are not about one video (ideas, plans, the Grow page) work in this channel's language;
            # a request about a video sets that video's own language further in (BudgetGuard)
            with language.for_channel(language.of_channel(channels.get(growth.active()))):
                await self.app(scope, receive, send)
        finally:
            growth._browser.reset(tok)


class ReplaceApproved:
    """"?replace_approved=true" is your yes to replacing approved work (the page asks you first)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        tok = takes.CONFIRMED.set(Request(scope).query_params.get("replace_approved") == "true")
        try:
            await self.app(scope, receive, send)
        finally:
            takes.CONFIRMED.reset(tok)


app.add_middleware(BrowserChannel)
app.add_middleware(ReplaceApproved)


@app.exception_handler(takes.NeedsConfirm)
async def needs_confirmation(request, exc):
    return JSONResponse({"detail": str(exc), "confirm": "replace_approved"}, status_code=409)


class FreshUI:
    """The page's own files are always re-checked, so an updated studio never shows an old screen. The bundles are the
    exception: their name changes with their content, so a browser may keep each one for good."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        if scope["type"] != "http" or not (path == "/" or path.startswith("/static/")):
            return await self.app(scope, receive, send)

        def fresh(message: dict) -> None:
            headers = MutableHeaders(scope=message)
            if headers.get("cache-control") != ui_bundle.IMMUTABLE:
                headers["Cache-Control"] = "no-cache"
        await self.app(scope, receive, watch_start(send, fresh))


app.add_middleware(FreshUI)
app.add_middleware(remote.RemoteGuard)    # added last = runs first: nothing reaches the app from the remote port unchecked


@app.get("/sw.js", include_in_schema=False)
def service_worker():
    """The browser's signing helper for remote devices (served from the root so it may cover every page)."""
    return FileResponse(config.ROOT / "static" / "sw.js", media_type="text/javascript",
                        headers={"Service-Worker-Allowed": "/", "Cache-Control": "no-cache"})


for r in (system, health, workspace, projects, approvals, takes_api, editing, assistant, sounds, channels_api, branding_api, files, spend,
          bhim, grow, publish_page, doctor_api, agents_api, guidelines_api, remote_api, tracking_api, references_api, autopilot_api, reservoir_api,
          earnings_api, storybooks_api, media_backup_api):
    app.include_router(r.router)

# ---------------------------------------------------------------- files + UI
app.mount("/files", StaticFiles(directory=str(config.PROJECTS_DIR)), name="files")
app.mount("/channel-files", StaticFiles(directory=str(channels.DIR)), name="channel-files")
app.mount("/bhim-files", StaticFiles(directory=str(bstore.SESSIONS)), name="bhim-files")
branding.DEFAULT_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/assets/branding", StaticFiles(directory=str(branding.DEFAULT_DIR)), name="branding")
app.mount("/fonts", StaticFiles(directory=str(config.FONTS_DIR)), name="fonts")
for _area, _dir in workspace._areas().items():   # your own sounds, playable in the Library
    _dir.mkdir(parents=True, exist_ok=True)
    app.mount(f"/sound-files/{_area}", StaticFiles(directory=str(_dir)), name=f"sound-{_area}")
def _bundle_file(request: Request, kind: str) -> Response:
    """/static/bundle.js or .css: every listed file in index.html's order (compressed when the browser accepts it).
    Kept for good only when asked for by its current version; an older page's link gets today's files, re-checked."""
    b = ui_bundle.current()
    raw, packed = (b.js, b.js_gz) if kind == "js" else (b.css, b.css_gz)
    headers = {"Cache-Control": ui_bundle.IMMUTABLE if request.query_params.get("v") == b.version else "no-cache",
               "Vary": "Accept-Encoding", "ETag": f'"{b.version}-{kind}"'}
    if "gzip" in request.headers.get("accept-encoding", ""):
        raw, headers["Content-Encoding"] = packed, "gzip"
    media = "text/javascript" if kind == "js" else "text/css"
    return Response(raw, media_type=f"{media}; charset=utf-8", headers=headers)


@app.get("/static/bundle.js", include_in_schema=False)
def bundle_js(request: Request):
    return _bundle_file(request, "js")


@app.get("/static/bundle.css", include_in_schema=False)
def bundle_css(request: Request):
    return _bundle_file(request, "css")


app.mount("/static", StaticFiles(directory=str(config.ROOT / "static")), name="static")


@app.get("/")
def index():
    """The page, loading its CSS and JavaScript as two bundles (index.html itself lists the separate files)."""
    return Response(ui_bundle.current().index, media_type="text/html; charset=utf-8")
