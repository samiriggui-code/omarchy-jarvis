"use client";

/**
 * Le persona en scène : quand Jarvis devient un persona (« Passe-moi Charles », un déclencheur…), le Core envoie
 * l'ambiance du persona (message {kind:"ambiance", persona, persona_cle, color}). Son avatar apparaît en bas à gauche,
 * dans la couleur du persona, avec son nom, tant qu'il est en scène ; « Reviens Jarvis » le fait disparaître.
 * Avatars : public/personas/<clé>.png (copies réduites, scripts/avatars-experts.py) ; absent, rien ne s'affiche.
 * Les personas ne sont pas les experts (cartes en bas à droite, ExpertsAuTravail) : un persona change la voix de Jarvis.
 */
import { useEffect, useState } from "react";

const MONO = "ui-monospace, monospace";

export default function PersonaEnScene({ cle, nom, couleur }: { cle: string; nom: string; couleur: string }) {
  const [absent, setAbsent] = useState(false);
  const [visible, setVisible] = useState(false);
  useEffect(() => {
    setAbsent(false);
    setVisible(false);
    if (!cle) return;
    const t = setTimeout(() => setVisible(true), 30);
    return () => clearTimeout(t);
  }, [cle]);
  if (!cle || absent) return null;
  const c = couleur || "#59ebff";
  return (
    <div aria-live="polite" style={{
      position: "fixed", left: 28, bottom: 24, zIndex: 40, width: 220, pointerEvents: "none",
      display: "flex", flexDirection: "column", alignItems: "center", gap: 8,
      opacity: visible ? 1 : 0, transform: visible ? "translateY(0)" : "translateY(18px)", transition: "opacity .6s ease, transform .6s ease",
    }}>
      <div style={{ position: "relative", width: 200, height: 230, display: "flex", alignItems: "flex-end", justifyContent: "center" }}>
        <div aria-hidden style={{ position: "absolute", left: 30, right: 30, bottom: 0, height: 22, borderRadius: "50%", background: c, opacity: .4, filter: "blur(14px)" }} />
        {/* eslint-disable-next-line @next/next/no-img-element -- fichier statique du HUD */}
        <img src={`/personas/${encodeURIComponent(cle)}.png`} alt={nom} draggable={false} onError={() => setAbsent(true)}
          style={{ maxWidth: 200, maxHeight: 230, objectFit: "contain", filter: `drop-shadow(0 0 14px ${c}55)` }} />
      </div>
      <div style={{
        padding: "6px 12px", border: `1px solid ${c}88`, borderRadius: 6, background: "rgba(3,6,13,.72)",
        fontFamily: MONO, fontSize: 11, letterSpacing: ".14em", textTransform: "uppercase", color: c, textAlign: "center",
      }}>
        {nom}
      </div>
    </div>
  );
}
