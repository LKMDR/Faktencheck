"""Zwischenspeicher: dieselbe Behauptung wird nur einmal teuer geprüft.

Viele Reels wiederholen dieselben Mythen – jeder Treffer hier spart KI-Kosten.
"""
import hashlib
import json
import os
import re
import sqlite3
import time

DB = os.getenv("CACHE_DB", "faktencheck.db")
MAX_AGE_DAYS = int(os.getenv("CACHE_MAX_AGE_DAYS", "90"))  # Studienlage ändert sich langsam


def _conn():
    c = sqlite3.connect(DB)
    c.execute("CREATE TABLE IF NOT EXISTS checks (key TEXT PRIMARY KEY, created REAL, data TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS usage (device TEXT, day TEXT, n INTEGER, PRIMARY KEY(device, day))")
    return c


def key_for(claim: str) -> str:
    norm = re.sub(r"[^a-zäöüß0-9 ]", "", claim.lower())
    norm = " ".join(sorted(set(norm.split())))  # Wortreihenfolge egal
    return hashlib.sha256(norm.encode()).hexdigest()


def get(claim: str):
    with _conn() as c:
        row = c.execute("SELECT created, data FROM checks WHERE key=?", (key_for(claim),)).fetchone()
    if row and time.time() - row[0] < MAX_AGE_DAYS * 86400:
        return json.loads(row[1])
    return None


def put(claim: str, result: dict) -> None:
    with _conn() as c:
        c.execute("REPLACE INTO checks VALUES (?,?,?)", (key_for(claim), time.time(), json.dumps(result)))


def count_and_increment(device: str) -> int:
    """Zählt Checks pro Gerät und Tag (für das Gratis-Limit). Gibt den neuen Stand zurück."""
    day = time.strftime("%Y-%m-%d")
    with _conn() as c:
        c.execute("DELETE FROM usage WHERE day < ?", (day,))  # Datensparsamkeit: nur den heutigen Zähler behalten
        c.execute("INSERT OR IGNORE INTO usage VALUES (?,?,0)", (device, day))
        c.execute("UPDATE usage SET n=n+1 WHERE device=? AND day=?", (device, day))
        return c.execute("SELECT n FROM usage WHERE device=? AND day=?", (device, day)).fetchone()[0]
