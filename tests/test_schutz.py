"""Tests für den Schutz vor Kosten-Missbrauch, Teilergebnissen und gefährlichen Uploads (Lösungsplan Phase 1).

Ohne Internet und ohne API-Schlüssel: python -m unittest discover tests
"""
import io
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("CACHE_DB", os.path.join(tempfile.mkdtemp(), "test.db"))

import importlib  # noqa: E402

from app import jobs  # noqa: E402
from app.pipeline import cache, search  # noqa: E402

judge_mod = importlib.import_module("app.pipeline.judge")  # das Modul, nicht die gleichnamige Funktion
from app.pipeline import transcribe as tr  # noqa: E402

try:
    import fastapi  # noqa: F401
    from fastapi import HTTPException
    from app import main
    HAT_FASTAPI = True
except ImportError:  # die App-Tests brauchen fastapi
    HAT_FASTAPI = False


def studie(nr: int) -> dict:
    return {"title": f"Studie {nr}", "year": 2020, "journal": "J", "study_type": "RCT", "evidence_level": 5,
            "doi": f"10.1/{nr}", "abstract": "Caffeine taken before bedtime reduced total sleep time in adults."}


class CacheSchutz(unittest.TestCase):
    def test_nur_vollstaendige_ergebnisse_werden_gespeichert(self):
        cache.put("Teilergebnis Aussage eins", {"vollstaendig": False})
        self.assertIsNone(cache.get("Teilergebnis Aussage eins"))
        cache.put("Ganze Aussage zwei", {"vollstaendig": True, "x": 1})
        self.assertEqual(cache.get("Ganze Aussage zwei")["x"], 1)

    def test_ergebnis_ohne_status_wird_nicht_gespeichert(self):
        cache.put("Alte Aussage ohne Status", {"x": 1})
        self.assertIsNone(cache.get("Alte Aussage ohne Status"))

    def test_umgekehrte_aussage_hat_eigenen_eintrag(self):
        cache.put("Kinder brauchen mehr Schlaf als Erwachsene", {"vollstaendig": True, "x": "a"})
        self.assertIsNone(cache.get("Erwachsene brauchen mehr Schlaf als Kinder"))

    def test_schreibweise_und_satzzeichen_egal(self):
        cache.put("Kaffee stört den Schlaf.", {"vollstaendig": True, "x": 2})
        self.assertEqual(cache.get("kaffee  stört den schlaf")["x"], 2)

    def test_neue_version_oder_neues_modell_macht_eintraege_ungueltig(self):
        cache.put("Zucker macht Kinder hyperaktiv", {"vollstaendig": True})
        with mock.patch.object(cache, "PIPELINE_VERSION", "999"):
            self.assertIsNone(cache.get("Zucker macht Kinder hyperaktiv"))
        with mock.patch.dict(os.environ, {"LLM_MODEL": "anderes-modell"}):
            self.assertIsNone(cache.get("Zucker macht Kinder hyperaktiv"))

    def test_eintrag_loeschen(self):
        cache.put("Dehnen verhindert Muskelkater", {"vollstaendig": True})
        self.assertTrue(cache.forget("Dehnen verhindert Muskelkater"))
        self.assertIsNone(cache.get("Dehnen verhindert Muskelkater"))


class Tageslimits(unittest.TestCase):
    def test_limit_greift_und_zaehlt_nichts_hoch(self):
        limits = [("gesamt", "__test_a__", 100), ("geraet", "geraet-a", 2)]
        self.assertIsNone(cache.reserve(limits)[0])
        self.assertIsNone(cache.reserve(limits)[0])
        self.assertEqual(cache.reserve(limits)[0], "geraet")
        # das Gesamtlimit wurde beim abgelehnten Versuch nicht hochgezählt
        self.assertIsNone(cache.reserve([("gesamt", "__test_a__", 3)])[0])
        self.assertEqual(cache.reserve([("gesamt", "__test_a__", 3)])[0], "gesamt")

    def test_neue_geraete_kennung_hilft_nicht_gegen_ip_limit(self):
        for i in range(3):
            exceeded, _ = cache.reserve([("geraet", f"g-{i}", 3), ("ip", "ip-b", 3)])
            self.assertIsNone(exceeded)
        self.assertEqual(cache.reserve([("geraet", "g-neu", 3), ("ip", "ip-b", 3)])[0], "ip")

    def test_rueckgabe_nach_fehler(self):
        limits = [("geraet", "geraet-c", 1)]
        _, keys = cache.reserve(limits)
        self.assertEqual(cache.reserve(limits)[0], "geraet")
        cache.release(keys)
        self.assertIsNone(cache.reserve(limits)[0])

    def test_keine_kennungen_im_klartext(self):
        cache.reserve([("geraet", "meine-geheime-kennung", 5)])
        with cache._conn() as c:
            rows = [r[0] for r in c.execute("SELECT device FROM usage")]
        self.assertFalse(any("meine-geheime-kennung" in r for r in rows))


class Einordnung(unittest.TestCase):
    def test_ausgefallenes_paket_wird_gemeldet_und_studien_bleiben_sichtbar(self):
        studien = [studie(i) for i in range(1, 7)]  # zwei Pakete à 3 Studien

        def fake(args):
            system, _claim, chunk, start = args
            if start == 3:
                return {"_fehlgeschlagen": True}
            return {"kausal": False, "bewertungen": [
                {"nr": start + k + 1, "haltung": "stuetzt", "beleg": studien[0]["abstract"], "kurz": "x",
                 "bezug": "direkt"} for k in range(len(chunk))]}

        with mock.patch.object(judge_mod, "_rate_chunk", fake):
            res = judge_mod.judge("Kaffee stört den Schlaf", studien)
        self.assertTrue(res["luecken"])
        alle = res["pro"] + res["contra"] + res["unklar"]
        self.assertEqual(len(alle), 6)  # keine Studie verschwindet
        self.assertEqual(sum("nicht eingeordnet" in (i["einschraenkung"] or "") for i in res["unklar"]), 3)

    def test_fehlende_zweite_pruefung_hat_ehrlichen_grund(self):
        studien = [studie(1)]
        first = [{"nr": 1, "haltung": "stuetzt", "beleg": studien[0]["abstract"], "kurz": "x", "bezug": "direkt"}]
        res = judge_mod.sort_judgements(studien, first, False, second=[])
        self.assertEqual(len(res["unklar"]), 1)
        self.assertIn("Zweite Prüfung nicht verfügbar", res["unklar"][0]["einschraenkung"])


class Suche(unittest.TestCase):
    def test_ausgefallene_quelle_wird_gemeldet(self):
        def kaputt(q, n, sort=None):
            raise RuntimeError("HTTP 429 budget")

        with mock.patch.object(search, "search_openalex", kaputt), \
                mock.patch.object(search, "search_classics", kaputt), \
                mock.patch.object(search, "search_pubmed", lambda q, n: []), \
                mock.patch.object(search, "fill_missing_abstracts", lambda s: None):
            fehler: list = []
            search.search_all(["caffeine sleep"], fehler=fehler)
        self.assertIn("OpenAlex", fehler)
        self.assertNotIn("PubMed", fehler)


class PruefungGesamt(unittest.TestCase):
    def test_teilergebnis_wird_angezeigt_aber_nicht_gespeichert(self):
        import app.pipeline as pipeline

        def suche(queries, fehler=None):
            fehler.append("OpenAlex")
            return []

        leer = {"pro": [], "contra": [], "unklar": [], "kausal": False, "luecken": []}
        with mock.patch.object(pipeline, "search_all", suche), \
                mock.patch.object(pipeline, "filter_and_rank", lambda raw, queries: ([], [])), \
                mock.patch.object(pipeline, "judge", lambda c, s, **k: leer):
            res = pipeline.check_claim("Teilergebnis-Testaussage zur Suche", ["x"])
        self.assertFalse(res["vollstaendig"])
        self.assertTrue(res["lesehilfen"][0].startswith("Teilergebnis"))
        self.assertIn("geprueft_am", res)
        self.assertIsNone(cache.get("Teilergebnis-Testaussage zur Suche"))


class Auftraege(unittest.TestCase):
    def test_fehler_ruft_aufraeumen_auf(self):
        store = jobs.JobStore()
        gerufen = []

        def work(progress):
            raise RuntimeError("kaputt")

        store.start(work, on_error=lambda: gerufen.append(1))
        for _ in range(100):
            if gerufen:
                break
            time.sleep(0.01)
        self.assertEqual(gerufen, [1])

    def test_zu_viele_laufende_pruefungen(self):
        store = jobs.JobStore()
        stopp = __import__("threading").Event()
        with mock.patch.object(jobs, "MAX_LAUFEND", 2):
            store.start(lambda p: stopp.wait(2))
            store.start(lambda p: stopp.wait(2))
            with self.assertRaises(jobs.Ausgelastet):
                store.start(lambda p: None)
        stopp.set()


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg nicht installiert")
class Uploads(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def ton(self, sekunden: int, name="a.mp4") -> str:
        path = os.path.join(self.dir, name)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"sine=duration={sekunden}",
                        path], check=True)
        return path

    def test_normales_video_ist_erlaubt(self):
        self.assertAlmostEqual(tr.pruefen(self.ton(2)), 2, delta=0.5)

    def test_zu_langes_video_wird_abgelehnt(self):
        with mock.patch.object(tr, "MAX_SEKUNDEN", 3):
            with self.assertRaises(tr.UngueltigeDatei):
                tr.pruefen(self.ton(5))

    def test_wiedergabeliste_wird_abgelehnt(self):
        path = os.path.join(self.dir, "liste.mp4")
        with open(path, "w") as f:
            f.write("#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\nhttp://169.254.169.254/latest\n#EXT-X-ENDLIST\n")
        with self.assertRaises(tr.UngueltigeDatei):
            tr.pruefen(path)

    def test_textdatei_wird_abgelehnt(self):
        path = os.path.join(self.dir, "x.mp4")
        with open(path, "w") as f:
            f.write("kein video")
        with self.assertRaises(tr.UngueltigeDatei):
            tr.pruefen(path)


@unittest.skipUnless(HAT_FASTAPI, "fastapi nicht installiert")
class App(unittest.TestCase):
    def anfrage(self, headers: dict, host="1.2.3.4"):
        req = mock.Mock()
        req.headers = headers
        req.client.host = host
        return req

    def test_ip_hinter_proxy_ist_letzter_eintrag(self):
        req = self.anfrage({"x-forwarded-for": "6.6.6.6, 9.9.9.9"})
        self.assertEqual(main._client_ip(req), "9.9.9.9")

    def test_upload_wird_beim_empfang_begrenzt(self):
        upload = mock.Mock()
        upload.filename = "video.mp4"
        upload.file = io.BytesIO(b"x" * (2 * 1024 * 1024 + 10))
        with mock.patch.object(main, "MAX_UPLOAD_MB", 2):
            with self.assertRaises(HTTPException) as ctx:
                main._save_upload(upload)
        self.assertEqual(ctx.exception.status_code, 413)

    def test_seltsame_dateiendung_wird_ersetzt(self):
        upload = mock.Mock()
        upload.filename = "x.m3u8;rm -rf"
        upload.file = io.BytesIO(b"abc")
        path = main._save_upload(upload)
        self.assertTrue(path.endswith(".mp4"))
        os.remove(path)

    def test_ungueltiger_text_kostet_kein_kontingent(self):
        req = self.anfrage({"x-device-id": "geraet-kurz"}, host="5.5.5.5")
        with mock.patch.object(main, "FREE_PER_DAY", 1):
            for _ in range(3):
                with self.assertRaises(HTTPException) as ctx:
                    main._start_check(req, None, "zu kurz")
                self.assertEqual(ctx.exception.status_code, 422)
            # der erste gültige Versuch geht noch durch
            with mock.patch.object(main.JOBS, "start", lambda *a, **k: "job1"):
                self.assertEqual(main._start_check(req, None, "Kaffee am Abend verschlechtert den Schlaf deutlich"),
                                 "job1")

    def test_gesamtgrenze_gilt_auch_fuer_premium(self):
        req = self.anfrage({"x-premium-token": "p1"}, host="7.7.7.7")
        with mock.patch.object(main, "PREMIUM_TOKENS", {"p1"}), mock.patch.object(main, "MAX_PER_DAY", 0):
            with self.assertRaises(HTTPException) as ctx:
                main._enforce_limit(req)
        self.assertEqual(ctx.exception.status_code, 503)


if __name__ == "__main__":
    unittest.main()


class Datenschutz(unittest.TestCase):
    def warte(self, store, job_id):
        for _ in range(200):
            if store.get(job_id)["status"] != "laeuft":
                return
            time.sleep(0.01)

    def test_transkript_nur_fuer_eigenes_geraet(self):
        store = jobs.JobStore()
        job_id = store.start(lambda p: {"transkript": "privat", "behauptungen": []}, besitzer="geraet-1")
        self.warte(store, job_id)
        self.assertEqual(store.get(job_id, "geraet-1")["ergebnis"]["transkript"], "privat")
        self.assertNotIn("transkript", store.get(job_id, "anderes-geraet")["ergebnis"])
        self.assertNotIn("transkript", store.get(job_id)["ergebnis"])
        self.assertNotIn("_besitzer", store.get(job_id, "geraet-1"))

    def test_transkript_wird_nach_zehn_minuten_vergessen(self):
        store = jobs.JobStore()
        job_id = store.start(lambda p: {"transkript": "privat", "behauptungen": []}, besitzer="g")
        self.warte(store, job_id)
        with mock.patch.object(jobs.time, "time", return_value=time.time() + jobs.TRANSKRIPT_MAX_AGE + 1):
            self.assertNotIn("transkript", store.get(job_id, "g")["ergebnis"])
