"""Audio/Video -> Text.

Zwei Wege:
  TRANSCRIBE_BACKEND=local   -> faster-whisper auf dem eigenen Server (kostenlos, braucht CPU)
  TRANSCRIBE_BACKEND=openai  -> Whisper-API (kostet pro Minute, kein eigener Rechenaufwand)
"""
import os
import subprocess
import tempfile
import uuid
import urllib.request

BACKEND = os.getenv("TRANSCRIBE_BACKEND", "local")
LOCAL_MODEL = os.getenv("WHISPER_MODEL", "small")


def to_wav(path: str) -> str:
    """Extrahiert die Tonspur als 16-kHz-Mono-WAV (funktioniert auch für Bildschirmaufnahmen)."""
    out = os.path.join(tempfile.gettempdir(), f"{uuid.uuid4().hex}.wav")
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", path, "-vn", "-ac", "1", "-ar", "16000", out],
        check=True,
    )
    return out


def transcribe(path: str) -> str:
    wav = to_wav(path)
    try:
        if BACKEND == "openai":
            return _openai(wav)
        return _local(wav)
    finally:
        os.remove(wav)


def _local(wav: str) -> str:
    from faster_whisper import WhisperModel  # erst hier importieren: optional

    model = WhisperModel(LOCAL_MODEL, device="cpu", compute_type="int8")
    segments, _ = model.transcribe(wav, language=None)
    return " ".join(s.text.strip() for s in segments)


def _openai(wav: str) -> str:
    key = os.environ["OPENAI_API_KEY"]
    boundary = uuid.uuid4().hex
    with open(wav, "rb") as f:
        audio = f.read()
    body = (
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"model\"\r\n\r\nwhisper-1\r\n"
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"response_format\"\r\n\r\ntext\r\n"
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"a.wav\"\r\n"
        f"Content-Type: audio/wav\r\n\r\n"
    ).encode() + audio + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(
        "https://api.openai.com/v1/audio/transcriptions",
        data=body,
        headers={"Authorization": f"Bearer {key}", "Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        return resp.read().decode()
