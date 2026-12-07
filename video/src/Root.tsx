import React from "react";
import { Composition } from "remotion";
import type { CalculateMetadataFunction } from "remotion";
import beispiel from "./beispiel.json";
import { BREITE, FPS, HOEHE } from "./stil";
import type { VideoProps } from "./typen";
import { Video, szenenFrames } from "./Video";

// Die Länge ergibt sich aus der Summe der Szenen (abhängig von der Sprechdauer).
const laenge: CalculateMetadataFunction<VideoProps> = ({ props }) => ({
  durationInFrames: props.szenen.reduce((summe, s) => summe + szenenFrames(s, FPS), 0),
});

export const Root: React.FC = () => (
  <Composition
    id="Faktencheck"
    component={Video}
    width={BREITE}
    height={HOEHE}
    fps={FPS}
    durationInFrames={300}
    defaultProps={beispiel as VideoProps}
    calculateMetadata={laenge}
  />
);
