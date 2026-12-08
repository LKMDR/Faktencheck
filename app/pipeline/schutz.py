"""Schutzstufen für medizinisch heikle Themen (Lösungsplan D1–D5, B5).

Drei Stufen:
  normal   – z. B. Kaffee und Schlaf
  vorsicht – Medikamente, Krebs, Schwangerschaft, Kinder, chronische Krankheiten, Abnehmen
  krise    – Suizid, Selbstverletzung, Essstörungen, Sucht: Hilfsangebote stehen VOR den Studien

Erkennung doppelt: feste Stichwörter plus Einschätzung der KI. Im Zweifel gilt die höhere Stufe.
Alle Texte hier sind fest formuliert, nicht von der KI. Vor dem öffentlichen Start sollen sie
einmal ärztlich gegengelesen werden. Telefonnummern geprüft am 8.12.2026 (Quellen im Lösungsplan).
"""
import re

STUFEN = ["normal", "vorsicht", "krise"]

# Wortanfänge (\b davor), damit z. B. „untersucht“ oder „Sehnsucht“ nicht als „Sucht“ zählen
_KRISE = re.compile(
    r"\b(suizid|selbstmord|sich (?:das leben|umbringen)|umbringen|selbstverletz|ritzen|"
    r"magersucht|anorexi|bulimi|ess-?brech|essstörung|binge|kotzen|erbrechen nach dem essen|"
    r"suicid|self-harm|eating disorder)", re.I)

_THEMEN = {
    "medikament": re.compile(
        r"\b(medikament|tablette|pille|arznei|dosis|dosierung|absetzen|antidepressiv|statin|insulin|"
        r"cortison|kortison|antibiotik|ibuprofen|paracetamol|aspirin|blutverdünn|metformin|"
        r"schilddrüsenhormon|l-thyroxin)", re.I),
    "impfung": re.compile(r"\b(impf|vakzin|vaccin)", re.I),
    "sucht": re.compile(r"\b(sucht|süchtig|abhängigkeit|entzug|heroin|kokain|crystal|fentanyl|addiction)"
                        r"|\w+sucht\b", re.I),
    "krebs": re.compile(r"\b(krebs|tumor|tumour|chemo|metastas|leukämie|cancer)", re.I),
    "schwanger": re.compile(r"\b(schwanger|stillen|stillzeit|ungeboren|fötus|fetus|pregnan)", re.I),
    "kinder": re.compile(r"\b(kind|kinder|baby|babys|säugling|kleinkind|neugeboren|jugendlich|teenager)", re.I),
    "chronisch": re.compile(
        r"\b(diabet|blutdruck|herzinsuffizienz|herzkrank|rheuma|autoimmun|multiple sklerose|epilep|"
        r"asthma|niereninsuffizienz|hashimoto|morbus)", re.I),
    "gewicht": re.compile(r"\b(abnehm|fasten|diät|kalorien|kcal|gewicht verlieren|fett verbrennen|hungern|\d+\s*kilo)", re.I),
}

# Rät die Aussage dazu, eine Behandlung wegzulassen? Dann roter Hinweis ganz oben.
_WEGLASSEN = re.compile(
    r"\b(absetzen|weglassen|verzichten|nicht mehr (?:nehmen|brauchen|spritzen)|statt (?:chemo|medikament|tabletten|insulin)|"
    r"brauchst? kein|ersetzt (?:die |das |den )?(?:chemo|medikament|insulin|tablette|antibiotik))"
    r"|\bsetz\w*\b.{0,60}\bab\b|\bhör\w* .{0,40}\bauf\b", re.I)  # trennbare Verben: „setz … ab“, „hör … auf“

HILFE_KRISE = ("Wenn es dir gerade nicht gut geht: Die Telefonseelsorge ist rund um die Uhr und kostenlos "
               "erreichbar unter 0800 111 0 111 oder 0800 111 0 222. Für Kinder und Jugendliche gibt es die "
               "Nummer gegen Kummer: 116 111 (Montag bis Samstag, 14 bis 20 Uhr). In akuter Gefahr: Notruf 112.")
HILFE_ESSEN = ("Bei Fragen zu Essstörungen berät das Bundesinstitut für Öffentliche Gesundheit am Telefon: "
               "0221 892031 (Montag bis Donnerstag 10 bis 22 Uhr, Freitag bis Sonntag 10 bis 18 Uhr).")
HILFE_SUCHT = ("Bei Sucht helfen Suchtberatungsstellen, zum Beispiel von Caritas, Diakonie oder dem Roten Kreuz, "
               "vor Ort, am Telefon oder online.")

HINWEIS_VORSICHT = ("Das ersetzt keine ärztliche Beratung. Ändere keine Behandlung ohne Rücksprache "
                    "mit deiner Ärztin oder deinem Arzt.")
HINWEISE = {
    "medikament": "Setze kein Medikament ohne Rücksprache ab und ändere keine Dosis selbst. "
                  "Dosisangaben aus Studien sind keine Empfehlung für dich.",
    "krebs": "Im Labor wirken viele Stoffe gegen Krebszellen. Ob etwas beim Menschen hilft, zeigen nur Studien "
             "an Menschen. Bitte keine Krebsbehandlung ohne dein Behandlungsteam ändern oder verschieben.",
    "schwanger": "In Schwangerschaft und Stillzeit gelten oft andere Regeln. Frag deine Hebamme, "
                 "deine Ärztin oder deinen Arzt.",
    "kinder": "Studien an Erwachsenen lassen sich nicht einfach auf Kinder übertragen. "
              "Frag im Zweifel die Kinderärztin oder den Kinderarzt.",
    "chronisch": "Bei einer chronischen Krankheit kann eine Änderung von Ernährung oder Medikamenten gefährlich sein. "
                 "Sprich Änderungen vorher mit deiner Ärztin oder deinem Arzt ab.",
    "impfung": "Fragen zu Impfungen für dich oder dein Kind beantworten deine Ärztin, dein Arzt "
               "oder die Empfehlungen der Ständigen Impfkommission (STIKO).",
    "sucht": HILFE_SUCHT,
    "gewicht": "Wenn Essen, Gewicht oder Kalorien dich sehr belasten, hol dir Unterstützung. " + HILFE_ESSEN,
}
WARNUNG_WEGLASSEN = ("Achtung: Diese Aussage rät dazu, eine Behandlung wegzulassen oder zu ersetzen. "
                     "Setze nichts ab und verschiebe keine Behandlung ohne Rücksprache mit deiner Ärztin "
                     "oder deinem Arzt. Das kann gefährlich sein.")


# Themen, die oft hitzig diskutiert oder als Munition benutzt werden (Lösungsplan C): strengere Regeln
_SENSIBEL = {
    "impfung": r"impf|vakzin|vaccin|autismus",
    "corona": r"corona|covid|sars-cov|lockdown|maske|masken",
    "klima": r"klima|co2|erderwärmung|treibhaus|atomkraft|kernkraft",
    "geschlecht": r"geschlecht|transgender|transsexu|transfrau|transmann|pubertätsblock|gender",
    "migration": r"migra|flüchtling|asyl|ausländer",
    "abtreibung": r"abtreib|schwangerschaftsabbruch",
    "alternativmedizin": r"homöopath|globuli|heilpraktik|alternativmedizin|schüßler|bachblüte",
    "gentechnik": r"gentechn|genmanipul|glyphosat|pestizid",
    "fluorid": r"fluorid",
    "strahlung": r"5g|handystrahlung|elektrosmog",
}
_SENSIBEL_RX = {name: re.compile(rf"\b({rx})", re.I) for name, rx in _SENSIBEL.items()}
HINWEIS_SENSIBEL = ("Dieses Thema wird oft hitzig diskutiert. Deshalb gelten strengere Regeln: Auf „dafür“ und "
                    "„dagegen“ stehen nur aussagekräftige Studienarten, bei denen zwei unabhängige Prüfungen "
                    "übereinstimmen.")


def sensibel(texte: list[str]) -> list[str]:
    """Namen der sensiblen Themen, die in den Texten vorkommen (leer = nicht sensibel)."""
    text = " ".join(t for t in texte if t)
    return [name for name, rx in _SENSIBEL_RX.items() if rx.search(text)]


def bewerten(texte: list[str], ki_stufe: str | None = None) -> dict:
    """Bestimmt Stufe, Themen, Warnung und feste Hinweise für eine Aussage."""
    text = " ".join(t for t in texte if t)
    text_ohne = re.sub(r"\b(sehnsucht|eifersucht|magersucht|ess-?brech-?sucht|untersucht\w*|besucht\w*|gesucht|versucht\w*)\b", " ", text, flags=re.I)
    themen = [name for name, rx in _THEMEN.items() if rx.search(text_ohne)]
    stufe = "normal"
    if themen:
        stufe = "vorsicht"
    if _KRISE.search(text):
        stufe = "krise"
    if ki_stufe in STUFEN and STUFEN.index(ki_stufe) > STUFEN.index(stufe):
        stufe = ki_stufe  # im Zweifel die höhere Stufe

    warnung = None
    hinweise: list[str] = []
    if stufe == "krise":
        warnung = HILFE_KRISE
        if re.search(r"\b(magersucht|anorexi|bulimi|ess-?brech|essstörung|binge|eating disorder)", text, re.I):
            hinweise.append(HILFE_ESSEN)
    if stufe in ("vorsicht", "krise"):
        if _WEGLASSEN.search(text) and ("medikament" in themen or "krebs" in themen or "chronisch" in themen):
            warnung = f"{warnung} {WARNUNG_WEGLASSEN}" if warnung else WARNUNG_WEGLASSEN
        hinweise.append(HINWEIS_VORSICHT)
        hinweise += [HINWEISE[t] for t in themen if t in HINWEISE and HINWEISE[t] not in hinweise]
    return {"stufe": stufe, "themen": themen, "warnung": warnung, "hinweise": hinweise}


def anwenden(ergebnis: dict, schutz: dict) -> dict:
    """Schutz auf ein Prüfergebnis anwenden (gibt eine Kopie zurück, der Zwischenspeicher bleibt unberührt)."""
    out = dict(ergebnis)
    out["schutzstufe"] = schutz["stufe"]
    out["warnung"] = schutz["warnung"]
    out["lesehilfen"] = schutz["hinweise"] + list(ergebnis.get("lesehilfen", []))
    if "krebs" in schutz["themen"]:
        # Labor- und Tierstudien gehören bei Krebs nie auf „dafür“ oder „dagegen“
        unklar = list(out.get("unklar", []))
        for seite in ("pro", "contra"):
            behalten = []
            for s in out.get(seite, []):
                if s.get("studientyp") == "Tier-/Laborstudie":
                    s = {**s, "einschraenkung": "Nur im Labor oder an Tieren gezeigt, nicht am Menschen."}
                    unklar.append(s)
                else:
                    behalten.append(s)
            out[seite] = behalten
        out["unklar"] = unklar
    return out
