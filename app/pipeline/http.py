"""Kleiner HTTP-Helfer nur mit der Standardbibliothek (keine Extra-Abhängigkeit)."""
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

_SECRET = re.compile(r"(sk-[A-Za-z0-9_\-]{8,}|Bearer\s+\S+|Invalid header value b'[^']*')")


def redact(text: str) -> str:
    """Entfernt alles, was wie ein Schlüssel aussieht, aus Fehlermeldungen und Berichten."""
    return _SECRET.sub("[geschwärzt]", str(text))


USER_AGENT = f"Faktencheck/0.1 (mailto:{os.getenv('CONTACT_EMAIL', 'kontakt@example.com')})"


def get_json(url: str, params: dict | None = None, retries: int = 2, timeout: int = 20) -> dict:
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    return json.loads(_request(url, None, {}, retries, timeout))


def get_text(url: str, params: dict | None = None, retries: int = 2, timeout: int = 20) -> str:
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    return _request(url, None, {}, retries, timeout)


def post_json(url: str, payload: dict, headers: dict, timeout: int = 60) -> dict:
    data = json.dumps(payload).encode()
    hdrs = {"content-type": "application/json", **headers}
    return json.loads(_request(url, data, hdrs, 1, timeout))


def _request(url, data, headers, retries, timeout) -> str:
    headers = {"User-Agent": USER_AGENT, **headers}
    last_err = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, data=data, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read().decode("utf-8")
        except urllib.error.HTTPError as err:
            detail = err.read().decode("utf-8", "replace")[:300]
            last_err = RuntimeError(redact(f"HTTP {err.code}: {detail}"))
            if err.code in (400, 401, 403, 404):  # Wiederholen hilft hier nicht
                break
            time.sleep(1.5 * (attempt + 1))
        except Exception as err:  # Netzwerkfehler, Zeitüberschreitung …
            last_err = RuntimeError(redact(err))
            time.sleep(1.5 * (attempt + 1))
    host = urllib.parse.urlsplit(url).netloc
    raise RuntimeError(redact(f"Anfrage an {host} fehlgeschlagen – {last_err}")) from None
