"""Tests für die Absicherung der Bot-Videos (Lösungsplan H16, C, F4). Ohne KI und ohne Rendern."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bot import sicher  # noqa: E402
from bot import video_szenen as vs  # noqa: E402


def studie(**kw):
    s = {"titel": "Coffee and sleep", "jahr": 2013, "studientyp": "RCT", "kurz": "Kaffee am Abend verkürzte den Schlaf.",
         "teilnehmer": "12", "doi": "10.5664/jcsm.3170"}
    s.update(kw)
    return s


class Beschreibung(unittest.TestCase):
    def test_links_der_ki_werden_ersetzt(self):
        ki = "Spannend! Quelle: https://doi.org/10.9999/erfunden und doi.org/10.1/x #kaffee #schlaf"
        text = sicher.beschreibung_bauen(ki, [studie(), None], "Kaffee am Abend stört den Schlaf")
        self.assertNotIn("10.9999", text)
        self.assertNotIn("10.1/x", text)
        self.assertIn("https://doi.org/10.5664/jcsm.3170", text)
        self.assertIn("#kaffee", text)
        self.assertIn("KI-Unterstützung", text)

    def test_vorsicht_hinweis_bei_heiklem_thema(self):
        text = sicher.beschreibung_bauen("x", [], "Kurkuma heilt Krebs")
        self.assertIn("ersetzt keine ärztliche Beratung", text)
        self.assertNotIn("ärztliche", sicher.beschreibung_bauen("x", [], "Kaffee stört den Schlaf"))


class Zahlen(unittest.TestCase):
    def test_erfundene_zahl_wird_gefunden(self):
        self.assertEqual(sicher.zahlen_pruefen("In Japan wurden 500 Menschen untersucht.", ["120 Teilnehmer"]), [500])
        self.assertEqual(sicher.zahlen_pruefen("Zwölf Menschen schliefen schlechter.", ["12"]), [])
        self.assertEqual(sicher.zahlen_pruefen("Über 1.200 Menschen.", ["1,200 participants"]), [])
        self.assertEqual(sicher.zahlen_pruefen("Eine Studie mit einer Gruppe.", []), [])  # Artikel sind keine Zahlen
        self.assertEqual(sicher.zahlen_pruefen("Drei Wochen lang.", ["two weeks"]), [3])

    def test_mini_geschichte_mit_erfundener_zahl_wird_ersetzt(self):
        texte = {k: f"Text {k}" for k in vs.TEXTE_SCHEMA["required"]}
        texte["sprecher_pro"] = "In Brasilien tranken 3000 Leute Kaffee und schliefen schlecht."
        result = {"behauptung": "Kaffee stört den Schlaf", "pro": [studie()], "contra": [], "unklar": []}
        video = vs.szenen_bauen(result, texte)
        karte = next(s for s in video["szenen"] if s["typ"] == "studie")
        self.assertNotIn("3000", karte["sprecher"])
        self.assertIn("2013", karte["sprecher"])
        self.assertTrue(video["warnungen"])

    def test_zahl_im_hook_wird_ersetzt(self):
        texte = {k: f"Text {k}" for k in vs.TEXTE_SCHEMA["required"]}
        texte["sprecher_hook"] = "Stimmt es, dass 90 Prozent falsch schlafen?"
        result = {"behauptung": "X", "pro": [studie()], "contra": [], "unklar": []}
        hook = vs.szenen_bauen(result, texte)["szenen"][0]
        self.assertNotIn("90", hook["sprecher"])
        self.assertIn("angesehen", hook["sprecher"])


class Teilnehmer(unittest.TestCase):
    def test_nackte_zahl_bei_meta_analyse_wird_weggelassen(self):
        self.assertIsNone(vs._teilnehmer("12", "Meta-Analyse"))
        self.assertEqual(vs._teilnehmer("12", "RCT"), "12 Personen")
        self.assertEqual(vs._teilnehmer("12 Studien", "Meta-Analyse"), "12 Studien")


class Freigabe(unittest.TestCase):
    def test_sensibles_thema_braucht_einzelfreigabe(self):
        info = sicher.freigabe("Impfungen verursachen Autismus")
        self.assertTrue(info["einzelfreigabe"])
        with tempfile.TemporaryDirectory() as d:
            pfad = sicher.freigabe_datei(d, "video_001", info)
            self.assertTrue(os.path.exists(pfad))
        self.assertFalse(sicher.freigabe("Kaffee stört den Schlaf")["einzelfreigabe"])


if __name__ == "__main__":
    unittest.main()
