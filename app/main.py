"""Web-Server: liefert die App (PWA) aus und nimmt Checks entgegen.

Start lokal:  uvicorn app.main:app --reload
"""
import html
import os
import shutil
import tempfile
import uuid

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from .jobs import JOBS
from .pipeline import cache, check_transcript
from .pipeline.transcribe import transcribe

FREE_PER_DAY = int(os.getenv("FREE_CHECKS_PER_DAY", "3"))
PREMIUM_TOKENS = {t for t in os.getenv("PREMIUM_TOKENS", "").split(",") if t}  # Übergang, bis Stripe/RevenueCat angebunden ist
MAX_UPLOAD_MB = 80
STATIC = os.path.join(os.path.dirname(__file__), "static")

app = FastAPI(title="Faktencheck")
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
def index():
    return FileResponse(os.path.join(STATIC, "index.html"))


@app.get("/manifest.json")
def manifest():
    return FileResponse(os.path.join(STATIC, "manifest.json"), media_type="application/manifest+json")


@app.get("/sw.js")
def service_worker():
    return FileResponse(os.path.join(STATIC, "sw.js"), media_type="application/javascript")


def _enforce_limit(request: Request) -> None:
    token = request.headers.get("x-premium-token", "")
    if token and token in PREMIUM_TOKENS:
        return
    device = request.headers.get("x-device-id") or request.client.host
    if cache.count_and_increment(device) > FREE_PER_DAY:
        raise HTTPException(429, f"Gratis-Limit von {FREE_PER_DAY} Checks pro Tag erreicht. Premium: unbegrenzt.")


@app.post("/api/check")
def api_check(request: Request, file: UploadFile | None = File(None), text: str | None = Form(None)):
    """Startet eine Prüfung im Hintergrund und gibt sofort die Auftrags-Nummer zurück."""
    return JSONResponse({"job": _start_check(request, file, text)})


@app.get("/api/status/{job_id}")
def api_status(job_id: str):
    """Stand einer Prüfung: Schritte bisher, und am Ende das Ergebnis oder der Fehler."""
    job = JOBS.get(job_id)
    if job is None:
        raise HTTPException(404, "Diese Prüfung ist nicht (mehr) bekannt. Bitte neu starten.")
    return JSONResponse(job)


def _start_check(request: Request, file: UploadFile | None, text: str | None) -> str:
    _enforce_limit(request)
    if text and text.strip():
        if len(text.strip()) < 20:
            raise HTTPException(422, "Bitte die Aussage etwas ausführlicher eingeben.")
        return JOBS.start(_work_text, text.strip())
    if file is not None:
        path = _save_upload(file)  # Datei sofort speichern – die Anfrage ist gleich vorbei
        return JOBS.start(_work_file, path)
    raise HTTPException(400, "Bitte ein Video/Audio hochladen oder Text eingeben.")


def _work_text(progress, text: str) -> dict:
    return check_transcript(text, progress)


def _work_file(progress, path: str) -> dict:
    try:
        progress("Wandle die Sprache im Video in Text um")
        transcript = transcribe(path)
    finally:
        os.remove(path)
    if len(transcript) < 20:
        raise RuntimeError("Im Video wurde kaum Sprache erkannt.")
    return check_transcript(transcript, progress)


def _save_upload(file: UploadFile) -> str:
    suffix = os.path.splitext(file.filename or "")[1] or ".mp4"
    path = os.path.join(tempfile.gettempdir(), f"{uuid.uuid4().hex}{suffix}")
    with open(path, "wb") as out:
        shutil.copyfileobj(file.file, out, length=1024 * 1024)
    if os.path.getsize(path) > MAX_UPLOAD_MB * 1024 * 1024:
        os.remove(path)
        raise HTTPException(413, f"Datei zu groß (max. {MAX_UPLOAD_MB} MB).")
    return path


@app.post("/share")
def share_target(request: Request, media: UploadFile | None = File(None),
                       text: str | None = Form(None), url: str | None = Form(None)):
    """Ziel für 'Teilen -> Faktencheck' auf Android (Web Share Target der PWA).

    Startet die Prüfung und leitet zur App weiter, die dann den Fortschritt anzeigt.
    """
    try:
        job_id = _start_check(request, media, text)
    except HTTPException as err:
        return HTMLResponse(f"<p>{html.escape(str(err.detail))}</p><p><a href='/'>Zurück</a></p>",
                            status_code=err.status_code)
    return RedirectResponse(f"/?job={job_id}", status_code=303)
