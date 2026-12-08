"""Tests für die Art der Behauptung (Lösungsplan A1–A6, F1): nicht prüfbare Aussagen, Namen raus.

Ohne Internet und ohne API-Schlüssel: python -m unittest discover tests
"""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("CACHE_DB", os.path.join(tempfile.mkdtemp(), "test.db"))

import app.pipeline as P  # noqa: E402
from app.pipeline import cache  # noqa: E402
from app.pipeline.claims import aufbereiten, entferne_namen, hinweise_fuer, karte  # noqa: E402


def c(behauptung, art="wissenschaftlich", herkunft="direkt", q=("caffeine sleep",), original="", neu=False):
    return {"original": original or behauptung, "behauptung": behauptung, "art": art, "herkunft": herkunft,
            "neue_studie": neu, "suchanfragen": list(q) if art == "wissenschaftlich" else []}


class NamenRaus(unittest.TestCase):
    def test_namen_aus_der_liste_werden_ersetzt(self):
        out = aufbereiten({"namen": ["Karl Lauterbach", "Lauterbach"], "claims": [
            c("Lauterbach sagt, Masken schützen nicht vor Atemwegsinfekten", herkunft="zitat")]})
        self.assertNotIn("Lauterbach", out[0]["claim"])
        self.assertNotIn("Lauterbach", out[0]["original"])

    def test_accounts_und_titel_werden_ersetzt(self):
        self.assertEqual(entferne_namen("Laut @fitness.guru hilft Kälte", []), "Laut [Account] hilft Kälte")
        self.assertNotIn("Müller", entferne_namen("Dr. Müller empfiehlt Vitamin D", []))

    def test_wirkstoff_bleibt_wenn_marke_entfernt_wird(self):
        out = aufbereiten({"namen": ["Kollagen Pro"], "claims": [c("Kollagen reduziert Falten", herkunft="produkt")]})
        self.assertEqual(out[0]["claim"], "Kollagen reduziert Falten")

    def test_aussage_die_nur_aus_einem_namen_besteht_faellt_weg(self):
        out = aufbereiten({"namen": ["Heidi Klum"], "claims": [c("Heidi Klum", art="zitat")]})
        self.assertEqual(out, [])


class Arten(unittest.TestCase):
    def test_wissenschaftliche_zuerst_und_unbekannte_art_wird_meinung(self):
        out = aufbereiten({"namen": [], "claims": [c("Ab 2027 muss jede Heizung raus", art="recht"),
                                                   c("Kaffee stört den Schlaf"),
                                                   c("Irgendwas", art="quatsch")]})
        self.assertEqual([x["art"] for x in out], ["wissenschaftlich", "recht", "meinung"])

    def test_nicht_wissenschaftliche_haben_keine_suchbegriffe(self):
        out = aufbereiten({"namen": [], "claims": [dict(c("Gestern wurde das Bargeld abgeschafft", art="ereignis"),
                                                         suchanfragen=["cash abolition"])]})
        self.assertEqual(out[0]["queries"], [])

    def test_wissenschaftlich_ohne_suchbegriffe_wird_verworfen(self):
        self.assertEqual(aufbereiten({"namen": [], "claims": [c("Kaffee stört den Schlaf", q=())]}), [])

    def test_karte_hat_festen_text(self):
        k = karte({"claim": "Ab 2027 muss jede Heizung raus", "art": "recht"})
        self.assertFalse(k["pruefbar"])
        self.assertIn("Rechtsfrage", k["karte"])
        self.assertIn("heißt nicht, dass die Aussage stimmt", k["karte"])

    def test_hinweise_je_herkunft(self):
        self.assertIn("Wirkstoff", hinweise_fuer({"herkunft": "produkt"})[0])
        self.assertIn("neue Studien", " ".join(hinweise_fuer({"herkunft": "direkt", "neue_studie": True})))
        self.assertEqual(hinweise_fuer({"herkunft": "direkt"}), [])


class Ablauf(unittest.TestCase):
    def test_nachricht_geht_nicht_in_die_studiensuche(self):
        claims = aufbereiten({"namen": [], "claims": [c("Gestern wurde das Bargeld abgeschafft", art="ereignis"),
                                                      c("Kaffee am Abend stört den Schlaf", herkunft="zitat")]})
        gesucht = []

        def fake_check(claim, queries, progress):
            gesucht.append(claim)
            return {"behauptung": claim, "lesehilfen": ["alt"]}

        with mock.patch.object(P, "extract_claims", return_value=claims), \
                mock.patch.object(P, "check_claim", side_effect=fake_check):
            out = P.check_transcript("Transkript", lambda t: None)
        self.assertEqual(gesucht, ["Kaffee am Abend stört den Schlaf"])
        self.assertEqual(out["anzahl_geprueft"], 1)
        wiss, nachricht = out["behauptungen"]
        self.assertTrue(wiss["pruefbar"])
        self.assertIn("Wer das gesagt hat", wiss["lesehilfen"][0])
        self.assertEqual(wiss["lesehilfen"][-1], "alt")
        self.assertFalse(nachricht["pruefbar"])
        self.assertIn("Nachricht", nachricht["karte"])

    def test_gespeichertes_ergebnis_wird_nicht_veraendert(self):
        claims = aufbereiten({"namen": [], "claims": [c("Zucker macht Kinder hyperaktiv", herkunft="prominent")]})
        gespeichert = {"behauptung": "Zucker macht Kinder hyperaktiv", "lesehilfen": ["alt"]}
        with mock.patch.object(P, "extract_claims", return_value=claims), \
                mock.patch.object(P, "check_claim", return_value=gespeichert):
            P.check_transcript("Transkript", lambda t: None)
        self.assertEqual(gespeichert["lesehilfen"], ["alt"])


try:
    from app import main
    HAT_FASTAPI = True
except ImportError:
    HAT_FASTAPI = False


@unittest.skipUnless(HAT_FASTAPI, "fastapi nicht installiert")
class Kontingent(unittest.TestCase):
    def test_nur_nicht_pruefbares_kostet_kein_kontingent(self):
        limits = [("geraet", "geraet-arten", 1)]
        _, keys = cache.reserve(limits)
        main._ergebnis({"anzahl_geprueft": 0}, keys)
        self.assertIsNone(cache.reserve(limits)[0])

    def test_gepruefte_aussage_kostet_kontingent(self):
        limits = [("geraet", "geraet-arten-2", 1)]
        _, keys = cache.reserve(limits)
        main._ergebnis({"anzahl_geprueft": 1}, keys)
        self.assertEqual(cache.reserve(limits)[0], "geraet")


if __name__ == "__main__":
    unittest.main()
