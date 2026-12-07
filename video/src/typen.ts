// Datenformat, das der Python-Bot (bot/video_szenen.py) als szenen.json schreibt.

export type Wort = { w: string; von: number; bis: number };

type Basis = {
  sprecher: string; // gesprochener Text
  dauer: number; // Sekunden
  audio?: string | null; // Dateiname in public/, z. B. "s0.wav"
  woerter?: Wort[]; // Zeiten relativ zum Szenenbeginn, für die Untertitel
  sfx?: string | null; // Übergangsgeräusch in public/, z. B. "whoosh.wav"
};

export type HookSzene = Basis & { typ: "hook"; text: string; untertitel?: string };
export type SucheSzene = Basis & { typ: "suche"; text: string; behauptung: string; gefunden: number };
export type BilanzSzene = Basis & { typ: "bilanz"; text: string; pro: number; contra: number; unklar: number };
export type StudieSzene = Basis & {
  typ: "studie";
  seite: "pro" | "contra";
  titel: string;
  art: string;
  jahr?: number | null;
  aussage: string;
  teilnehmer?: string | null;
  doi?: string | null;
};
export type HinweisSzene = Basis & { typ: "hinweis"; text: string };
export type AbspannSzene = Basis & { typ: "abspann"; text: string; pro?: number; contra?: number };

export type Szene = HookSzene | SucheSzene | BilanzSzene | StudieSzene | HinweisSzene | AbspannSzene;

export type VideoProps = {
  app_url: string;
  szenen: Szene[];
};
