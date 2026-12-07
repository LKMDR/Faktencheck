// Wiederverwendbare Bausteine: Hintergrund, Logo, animierter Satz, Handy, Untertitel.
import React from "react";
import { AbsoluteFill, interpolate, spring, useCurrentFrame, useVideoConfig } from "remotion";
import { FARBE, SCHRIFT } from "./stil";
import type { Wort } from "./typen";

/** Weiches Einblenden mit leichtem Hochgleiten (0 → 1). */
export const useAuftritt = (verzoegerung = 0, daempfung = 18) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  return spring({ frame: frame - verzoegerung, fps, config: { damping: daempfung, mass: 0.8 } });
};

/** Heller Hintergrund mit langsam wanderndem lila Schimmer, wie in der Vorlage. */
export const Hintergrund: React.FC = () => {
  const frame = useCurrentFrame();
  const x = 50 + Math.sin(frame / 90) * 18;
  const y = 18 + Math.cos(frame / 110) * 8;
  return (
    <AbsoluteFill
      style={{
        background: `radial-gradient(circle at ${x}% ${y}%, ${FARBE.lilaHell}55 0%, transparent 45%),
          radial-gradient(circle at ${100 - x}% 95%, ${FARBE.lilaHell}40 0%, transparent 40%),
          linear-gradient(180deg, ${FARBE.hintergrund} 0%, ${FARBE.hintergrund2} 100%)`,
      }}
    />
  );
};

/** Eigenes Logo: abgerundetes Quadrat mit Lupe. */
export const Logo: React.FC<{ groesse?: number }> = ({ groesse = 120 }) => (
  <div
    style={{
      width: groesse,
      height: groesse,
      borderRadius: groesse * 0.28,
      background: `linear-gradient(145deg, ${FARBE.lilaHell} 0%, ${FARBE.lila} 100%)`,
      boxShadow: `0 ${groesse * 0.15}px ${groesse * 0.4}px ${FARBE.lila}55`,
      display: "flex",
      alignItems: "center",
      justifyContent: "center",
    }}
  >
    <svg width={groesse * 0.55} height={groesse * 0.55} viewBox="0 0 24 24" fill="none">
      <circle cx="10.5" cy="10.5" r="6.5" stroke="white" strokeWidth="2.6" />
      <path d="M15.5 15.5L20.5 20.5" stroke="white" strokeWidth="2.8" strokeLinecap="round" />
      <path d="M7.8 10.6l2 2 3.6-3.8" stroke="white" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  </div>
);

/** Kleine Marke oben: Logo + Schriftzug. */
export const Marke: React.FC = () => {
  const a = useAuftritt(0);
  return (
    <div
      style={{
        position: "absolute",
        top: 150,
        width: "100%",
        display: "flex",
        justifyContent: "center",
        alignItems: "center",
        gap: 18,
        opacity: a,
        fontFamily: SCHRIFT,
      }}
    >
      <Logo groesse={56} />
      <span style={{ fontSize: 38, fontWeight: 700, color: FARBE.text, letterSpacing: -0.5 }}>Faktencheck</span>
    </div>
  );
};

/** Satz, dessen Wörter nacheinander weich erscheinen. Wörter in *Sternchen* werden lila. */
export const Satz: React.FC<{ text: string; groesse?: number; start?: number; tempo?: number; farbe?: string }> = ({
  text,
  groesse = 76,
  start = 0,
  tempo = 3,
  farbe = FARBE.text,
}) => {
  const frame = useCurrentFrame();
  const woerter = text.split(/\s+/).filter(Boolean);
  return (
    <div
      style={{
        fontFamily: SCHRIFT,
        fontSize: groesse,
        fontWeight: 700,
        lineHeight: 1.15,
        letterSpacing: -groesse * 0.025,
        color: farbe,
        textAlign: "center",
        padding: "0 90px",
      }}
    >
      {woerter.map((w, i) => {
        const t = interpolate(frame - start - i * tempo, [0, 10], [0, 1], {
          extrapolateLeft: "clamp",
          extrapolateRight: "clamp",
        });
        const m = w.match(/^\*(.+)\*([.,:;!?…]*)$/);
        return (
          <span
            key={i}
            style={{
              display: "inline-block",
              marginRight: groesse * 0.25,
              opacity: t,
              transform: `translateY(${(1 - t) * 22}px)`,
              filter: `blur(${(1 - t) * 6}px)`,
            }}
          >
            {m ? (
              <>
                <span style={{ color: FARBE.lila }}>{m[1]}</span>
                {m[2]}
              </>
            ) : (
              w
            )}
          </span>
        );
      })}
    </div>
  );
};

/** Handy-Rahmen mit Inhalt. */
export const Handy: React.FC<{ children: React.ReactNode; breite?: number; hoehe?: number }> = ({
  children,
  breite = 620,
  hoehe = breite * 2.05,
}) => {
  return (
    <div
      style={{
        width: breite,
        height: hoehe,
        borderRadius: breite * 0.14,
        background: "#111",
        padding: breite * 0.03,
        boxShadow: `0 40px 90px ${FARBE.lila}33, 0 10px 30px rgba(0,0,0,0.18)`,
      }}
    >
      <div
        style={{
          position: "relative",
          width: "100%",
          height: "100%",
          borderRadius: breite * 0.115,
          background: FARBE.weiss,
          overflow: "hidden",
          fontFamily: SCHRIFT,
        }}
      >
        <div
          style={{
            position: "absolute",
            top: breite * 0.03,
            left: "50%",
            transform: "translateX(-50%)",
            width: breite * 0.3,
            height: breite * 0.075,
            borderRadius: 999,
            background: "#111",
          }}
        />
        {children}
      </div>
    </div>
  );
};

/** Untertitel: zeigt die aktuelle Wortgruppe, das gesprochene Wort ist hervorgehoben. */
export const Untertitel: React.FC<{ woerter?: Wort[] }> = ({ woerter }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  if (!woerter || woerter.length === 0) return null;
  const t = frame / fps;
  let aktuell = woerter.findIndex((w) => t >= w.von && t < w.bis);
  if (aktuell < 0) aktuell = t < woerter[0].von ? 0 : woerter.length - 1;
  const gruppe = 4;
  const beginn = Math.floor(aktuell / gruppe) * gruppe;
  const sichtbar = woerter.slice(beginn, beginn + gruppe);
  return (
    <div
      style={{
        position: "absolute",
        bottom: 360, // Platz für die Bedienelemente von Reels/TikTok
        width: "100%",
        display: "flex",
        justifyContent: "center",
        fontFamily: SCHRIFT,
      }}
    >
      <div
        style={{
          background: "rgba(255,255,255,0.82)",
          borderRadius: 26,
          padding: "16px 30px",
          boxShadow: "0 8px 30px rgba(28,26,46,0.08)",
          fontSize: 50,
          fontWeight: 800,
          letterSpacing: -1,
          maxWidth: 900,
          textAlign: "center",
        }}
      >
        {sichtbar.map((w, i) => (
          <span key={i} style={{ color: beginn + i === aktuell ? FARBE.lila : FARBE.text, marginRight: 14 }}>
            {w.w}
          </span>
        ))}
      </div>
    </div>
  );
};

/** Zahl, die hochzählt. */
export const Zaehler: React.FC<{ bis: number; start?: number; dauer?: number }> = ({ bis, start = 0, dauer = 30 }) => {
  const frame = useCurrentFrame();
  const wert = interpolate(frame - start, [0, dauer], [0, bis], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  return <>{Math.round(wert)}</>;
};
