// Die einzelnen Szenen-Typen. Jede Szene füllt das ganze Bild; Hintergrund und Untertitel kommen aus Video.tsx.
import React from "react";
import { AbsoluteFill, interpolate, useCurrentFrame } from "remotion";
import { Handy, Logo, Marke, Satz, Zaehler, useAuftritt } from "./bausteine";
import { FARBE, SCHRIFT } from "./stil";
import type {
  AbspannSzene,
  BilanzSzene,
  HinweisSzene,
  HookSzene,
  StudieSzene,
  SucheSzene,
} from "./typen";

const Mitte: React.FC<{ children: React.ReactNode; oben?: number; unten?: number }> = ({ children, oben, unten }) => (
  <AbsoluteFill
    style={{
      alignItems: "center",
      justifyContent: oben === undefined ? "center" : "flex-start",
      paddingTop: oben,
      paddingBottom: unten, // Platz für die Untertitel
      fontFamily: SCHRIFT,
    }}
  >
    {children}
  </AbsoluteFill>
);

const Etikett: React.FC<{ text: string; farbe?: string; verzoegerung?: number }> = ({
  text,
  farbe = FARBE.lila,
  verzoegerung = 0,
}) => {
  const a = useAuftritt(verzoegerung);
  return (
    <div
      style={{
        opacity: a,
        transform: `translateY(${(1 - a) * 20}px)`,
        background: `${farbe}1A`,
        color: farbe,
        borderRadius: 999,
        padding: "12px 30px",
        fontSize: 42,
        fontWeight: 700,
        marginBottom: 40,
      }}
    >
      {text}
    </div>
  );
};

// 1) Einstieg: die Behauptung als große Frage
export const Hook: React.FC<{ s: HookSzene }> = ({ s }) => {
  const frame = useCurrentFrame();
  const zoom = interpolate(frame, [0, 120], [1, 1.04], { extrapolateRight: "clamp" });
  return (
    <>
      <Marke />
      <Mitte>
        <div style={{ transform: `scale(${zoom})` }}>
          <Satz text={s.text} groesse={96} start={0} tempo={2} />
        </div>
        {/* Versprechen gleich in den ersten Sekunden (Mark Rober) */}
        <div style={{ marginTop: 50 }}>
          <Etikett text={s.untertitel ?? "Stimmt das?"} verzoegerung={14} />
        </div>
      </Mitte>
    </>
  );
};

// 2) Die App prüft: Handy mit Behauptung, Prüfschritten und Zähler
export const Suche: React.FC<{ s: SucheSzene }> = ({ s }) => {
  const frame = useCurrentFrame();
  const handy = useAuftritt(4, 16);
  const schritte = ["Datenbanken durchsucht", "Originalstudien gelesen", "Dafür & dagegen sortiert"];
  return (
    <Mitte oben={140}>
      <Satz text={s.text} groesse={64} />
      <div
        style={{
          marginTop: 50,
          transform: `translateY(${(1 - handy) * 500}px)`,
          opacity: handy,
        }}
      >
        <Handy breite={580} hoehe={980}>
          <div style={{ padding: "100px 44px 0", color: FARBE.text }}>
            <div style={{ display: "flex", alignItems: "center", gap: 14, marginBottom: 34 }}>
              <Logo groesse={44} />
              <span style={{ fontSize: 30, fontWeight: 700 }}>Faktencheck</span>
            </div>
            <div
              style={{
                background: FARBE.hintergrund,
                borderRadius: 24,
                padding: 26,
                fontSize: 36,
                fontWeight: 650,
                lineHeight: 1.25,
                marginBottom: 40,
              }}
            >
              „{s.behauptung}“
            </div>
            {schritte.map((t, i) => {
              const an = interpolate(frame - 25 - i * 14, [0, 8], [0, 1], {
                extrapolateLeft: "clamp",
                extrapolateRight: "clamp",
              });
              return (
                <div key={t} style={{ display: "flex", alignItems: "center", gap: 18, marginBottom: 24, opacity: 0.35 + an * 0.65 }}>
                  <div
                    style={{
                      width: 38,
                      height: 38,
                      borderRadius: 999,
                      background: an > 0.5 ? FARBE.lila : FARBE.linie,
                      color: "white",
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "center",
                      fontSize: 24,
                      fontWeight: 800,
                      transform: `scale(${0.8 + an * 0.2})`,
                    }}
                  >
                    ✓
                  </div>
                  <span style={{ fontSize: 33, fontWeight: 600 }}>{t}</span>
                </div>
              );
            })}
            <div style={{ marginTop: 40, textAlign: "center" }}>
              <div style={{ fontSize: 190, fontWeight: 800, color: FARBE.lila, letterSpacing: -8, lineHeight: 1 }}>
                <Zaehler bis={s.gefunden} start={30} dauer={40} />
              </div>
              <div style={{ fontSize: 34, fontWeight: 600, color: FARBE.grau }}>Studien eingeordnet</div>
            </div>
          </div>
        </Handy>
      </div>
    </Mitte>
  );
};

// 3) Bilanz: drei wachsende Balken, ohne Urteil
export const Bilanz: React.FC<{ s: BilanzSzene }> = ({ s }) => {
  const frame = useCurrentFrame();
  const max = Math.max(s.pro, s.contra, s.unklar, 1);
  const zeilen = [
    { label: "sprechen dafür", wert: s.pro, farbe: FARBE.lila },
    { label: "sprechen dagegen", wert: s.contra, farbe: FARBE.dagegen },
    { label: "unklar", wert: s.unklar, farbe: FARBE.unklar },
  ];
  return (
    <Mitte unten={200}>
      <Satz text={s.text} groesse={70} />
      <div style={{ width: 860, marginTop: 90 }}>
        {zeilen.map((z, i) => {
          const start = 12 + i * 10;
          const anteil = interpolate(frame - start, [0, 28], [0, z.wert / max], {
            extrapolateLeft: "clamp",
            extrapolateRight: "clamp",
          });
          return (
            <div key={z.label} style={{ marginBottom: 54 }}>
              <div style={{ display: "flex", alignItems: "baseline", gap: 18, marginBottom: 14 }}>
                <span style={{ fontSize: 84, fontWeight: 800, color: z.farbe, letterSpacing: -3 }}>
                  <Zaehler bis={z.wert} start={start} dauer={28} />
                </span>
                <span style={{ fontSize: 40, fontWeight: 600, color: FARBE.text }}>{z.label}</span>
              </div>
              <div style={{ height: 34, borderRadius: 999, background: FARBE.linie, overflow: "hidden" }}>
                <div
                  style={{
                    width: `${Math.max(anteil * 100, z.wert ? 3 : 0)}%`,
                    height: "100%",
                    borderRadius: 999,
                    background: `linear-gradient(90deg, ${z.farbe}AA, ${z.farbe})`,
                  }}
                />
              </div>
            </div>
          );
        })}
      </div>
    </Mitte>
  );
};

// 4) Eine Studie als Karte
export const Studie: React.FC<{ s: StudieSzene }> = ({ s }) => {
  const karte = useAuftritt(8, 15);
  const farbe = s.seite === "pro" ? FARBE.lila : FARBE.dagegen;
  const zeile = (titel: string, wert?: string | number | null) =>
    wert ? (
      <div style={{ display: "flex", justifyContent: "space-between", padding: "18px 0", borderTop: `2px solid ${FARBE.linie}` }}>
        <span style={{ color: FARBE.grau, fontSize: 36, fontWeight: 600 }}>{titel}</span>
        <span style={{ color: FARBE.text, fontSize: 36, fontWeight: 700, maxWidth: 520, textAlign: "right" }}>{wert}</span>
      </div>
    ) : null;
  return (
    <Mitte unten={300}>
      <Etikett text={s.seite === "pro" ? "Spricht dafür" : "Spricht dagegen"} farbe={farbe} />
      <div
        style={{
          width: 940,
          background: FARBE.weiss,
          borderRadius: 48,
          padding: "54px 56px 40px",
          boxShadow: `0 30px 80px ${farbe}26`,
          opacity: karte,
          transform: `translateY(${(1 - karte) * 160}px) rotate(${(1 - karte) * -3}deg)`,
        }}
      >
        <div style={{ fontSize: 70, fontWeight: 800, color: FARBE.text, letterSpacing: -1.5, lineHeight: 1.12 }}>{s.titel}</div>
        <div style={{ fontSize: 46, fontWeight: 500, color: FARBE.text, lineHeight: 1.3, margin: "34px 0 40px", opacity: 0.85 }}>
          {s.aussage}
        </div>
        {zeile("Studienart", s.art)}
        {zeile("Jahr", s.jahr)}
        {zeile("Teilnehmer", s.teilnehmer)}
        {s.doi ? (
          <div style={{ marginTop: 20, fontSize: 30, color: farbe, fontWeight: 600 }}>doi.org/{s.doi}</div>
        ) : null}
      </div>
    </Mitte>
  );
};

// 5) Lesehilfe: worauf man achten sollte
export const Hinweis: React.FC<{ s: HinweisSzene }> = ({ s }) => (
  <Mitte>
    <Etikett text="Worauf du achten solltest" />
    <Satz text={s.text} groesse={70} start={6} tempo={2} />
  </Mitte>
);

// 6) Abspann: Logo, Botschaft, Link
export const Abspann: React.FC<{ s: AbspannSzene; appUrl: string }> = ({ s, appUrl }) => {
  const logo = useAuftritt(0, 12);
  const link = useAuftritt(22);
  return (
    <Mitte>
      <div style={{ transform: `scale(${0.6 + logo * 0.4})`, opacity: logo, marginBottom: 70 }}>
        <Logo groesse={220} />
      </div>
      <Satz text={s.text} groesse={80} start={10} />
      {s.pro !== undefined && s.contra !== undefined ? (
        // Studienlage zum Schluss noch einmal (Debunking Handbook: Fakten zuletzt)
        <div style={{ opacity: link, marginTop: 44, fontSize: 46, fontWeight: 700 }}>
          <span style={{ color: FARBE.lila }}>{s.pro} dafür</span>
          <span style={{ color: FARBE.grau }}> · </span>
          <span style={{ color: FARBE.dagegen }}>{s.contra} dagegen</span>
        </div>
      ) : null}
      <div style={{ opacity: link, marginTop: 40, textAlign: "center" }}>
        <div style={{ fontSize: 44, fontWeight: 700, color: FARBE.lila }}>{appUrl}</div>
        <div style={{ fontSize: 34, fontWeight: 600, color: FARBE.grau, marginTop: 14 }}>Alle Studien · Link in Bio</div>
      </div>
    </Mitte>
  );
};
