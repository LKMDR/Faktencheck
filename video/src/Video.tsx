// Setzt die Szenen hintereinander, legt Stimme und Untertitel darüber.
import React from "react";
import { AbsoluteFill, Audio, Sequence, interpolate, staticFile, useCurrentFrame, useVideoConfig } from "remotion";
import { Hintergrund, Untertitel } from "./bausteine";
import { Abspann, Bilanz, Hinweis, Hook, Studie, Suche } from "./szenen";
import type { Szene, VideoProps } from "./typen";

export const szenenFrames = (s: Szene, fps: number) => Math.max(1, Math.round(s.dauer * fps));

const Inhalt: React.FC<{ s: Szene; appUrl: string }> = ({ s, appUrl }) => {
  switch (s.typ) {
    case "hook":
      return <Hook s={s} />;
    case "suche":
      return <Suche s={s} />;
    case "bilanz":
      return <Bilanz s={s} />;
    case "studie":
      return <Studie s={s} />;
    case "hinweis":
      return <Hinweis s={s} />;
    case "abspann":
      return <Abspann s={s} appUrl={appUrl} />;
  }
};

/** Weicher Übergang: jede Szene blendet am Ende kurz aus. */
const Blende: React.FC<{ frames: number; children: React.ReactNode }> = ({ frames, children }) => {
  const frame = useCurrentFrame();
  const aus = interpolate(frame, [frames - 8, frames], [1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  return <AbsoluteFill style={{ opacity: aus, transform: `scale(${1 - (1 - aus) * 0.03})` }}>{children}</AbsoluteFill>;
};

export const Video: React.FC<VideoProps> = ({ szenen, app_url }) => {
  const { fps } = useVideoConfig();
  let start = 0;
  return (
    <AbsoluteFill>
      <Hintergrund />
      {szenen.map((s, i) => {
        const frames = szenenFrames(s, fps);
        const von = start;
        start += frames;
        return (
          <Sequence key={i} from={von} durationInFrames={frames}>
            <Blende frames={frames}>
              <Inhalt s={s} appUrl={app_url} />
            </Blende>
            {/* Untertitel nur dort, wo der gesprochene Text nicht ohnehin groß im Bild steht */}
            {s.typ === "suche" || s.typ === "bilanz" || s.typ === "studie" ? <Untertitel woerter={s.woerter} /> : null}
            {s.audio ? <Audio src={staticFile(s.audio)} /> : null}
            {s.sfx ? <Audio src={staticFile(s.sfx)} volume={0.35} /> : null}
          </Sequence>
        );
      })}
    </AbsoluteFill>
  );
};
