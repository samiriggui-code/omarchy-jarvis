import React from "react";
import { useOrbeVariante } from "@/lib/orbe";
import OrbeAncienne from "./JarvisOrbAncienne";
import OrbeNouvelle from "./JarvisOrbNouvelle";

/**
 * L'orbe de Jarvis (21/12) : la nouvelle (houle, creux lumineux, mélange additif ; JarvisOrbNouvelle.jsx) ou l'ancienne
 * (JarvisOrbAncienne.jsx), au choix du réglage [interface] orbe (lib/orbe.ts). Mêmes props pour les deux :
 * analyser, tempo, sensitivity, size, background, lightMode. Une seule est montée à la fois.
 */
export default function JarvisOrb(props) {
  return useOrbeVariante() === "ancienne" ? <OrbeAncienne {...props} /> : <OrbeNouvelle {...props} />;
}
