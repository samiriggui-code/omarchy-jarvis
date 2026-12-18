"use client";

/** L'interface : Holo, seulement dans le navigateur, avec par-dessus les fenêtres et l'écran d'arrêt / de démarrage (SystemeScreen). */
import { useEffect, useState } from "react";
import JarvisHolo from "./JarvisHolo";
import SatelliteWindow from "@/components/satellites/SatelliteWindow";
import SystemeScreen from "./SystemeScreen";
import TvPip from "@/components/maison/TvPip";

export default function Variant() {
  const [pret, setPret] = useState(false);
  useEffect(() => { setPret(true); }, []);
  if (!pret) return null;
  return <section style={{ position: "relative", height: "100vh" }}><JarvisHolo /><TvPip /><SatelliteWindow /><SystemeScreen /></section>;
}
