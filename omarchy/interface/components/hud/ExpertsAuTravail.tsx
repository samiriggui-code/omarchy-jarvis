"use client";

/**
 * Les experts de Jarvis au travail : quand Jarvis confie une tâche à un expert (outil « Agent » du Core, message
 * {t:"expert"}), une carte apparaît en bas à droite avec son avatar, son métier, la mission confiée (courte) et son état :
 * AU TRAVAIL, puis TERMINÉ (ou REND LA MAIN si la garde l'a arrêté) ; elle s'efface quelques secondes après.
 * Plusieurs experts (ou une équipe) : les cartes s'empilent. Mode confidentiel : le Core n'envoie pas la mission.
 * Avatars : public/experts/<id>.png (copies réduites, scripts/avatars-experts.py) ; absent, les initiales.
 */
import { useState } from "react";
import type { Expert } from "./useJarvisLive";

const CYAN = "#59ebff";
const MONO = "ui-monospace, monospace";
const ETATS = {
  travail: { texte: "AU TRAVAIL", couleur: CYAN },
  fini: { texte: "TERMINÉ", couleur: "#7dffb3" },
  main: { texte: "REND LA MAIN", couleur: "#ffc857" },
} as const;

function Avatar({ id, nom, couleur, actif }: { id: string; nom: string; couleur: string; actif: boolean }) {
  const [absent, setAbsent] = useState(false);
  const initiales = nom.split(/\s+/).map((w) => w[0]).join("").slice(0, 2).toUpperCase();
  return (
    <div style={{ width: 58, height: 66, flex: "none", display: "flex", alignItems: "flex-end", justifyContent: "center", position: "relative" }}>
      <div aria-hidden style={{ position: "absolute", inset: "auto 4px 0", height: 10, borderRadius: "50%", background: couleur, opacity: .35, filter: "blur(6px)" }} />
      {absent
        ? <div style={{ width: 52, height: 52, borderRadius: "50%", border: `1px solid ${couleur}88`, display: "grid", placeItems: "center", color: couleur, fontFamily: MONO, fontSize: 16 }}>{initiales}</div>
        // eslint-disable-next-line @next/next/no-img-element
        : <img src={`/experts/${encodeURIComponent(id)}.png`} alt={nom} onError={() => setAbsent(true)} draggable={false}
            style={{ maxWidth: 58, maxHeight: 66, objectFit: "contain", position: "relative", filter: `drop-shadow(0 0 8px ${couleur}55)`,
              animation: actif ? "exBob 2.4s ease-in-out infinite" : "none" }} />}
    </div>
  );
}

export default function ExpertsAuTravail({ experts }: { experts: Expert[] }) {
  if (!experts.length) return null;
  return (
    <div style={{ position: "absolute", right: 28, bottom: 66, zIndex: 70, display: "flex", flexDirection: "column", gap: 10, width: 300, maxWidth: "calc(100vw - 32px)", pointerEvents: "none", fontFamily: MONO }}>
      {experts.map((x) => {
        const e = ETATS[x.etat];
        return (
          <div key={x.cid} style={{ display: "flex", gap: 12, alignItems: "center", padding: "10px 14px 10px 10px", borderRadius: 16, color: "#e6f3fa",
            background: "rgba(6,10,22,.75)", border: `1px solid ${e.couleur}66`, boxShadow: `0 0 18px ${e.couleur}22`, position: "relative", overflow: "hidden",
            backdropFilter: "blur(12px) saturate(170%)", WebkitBackdropFilter: "blur(12px) saturate(170%)",
            animation: "exIn .6s cubic-bezier(.2,.9,.3,1) both", transition: "border-color .4s, box-shadow .4s" }}>
            <Avatar id={x.id} nom={x.nom} couleur={e.couleur} actif={x.etat === "travail"} />
            <div style={{ minWidth: 0, flex: 1 }}>
              <div style={{ fontSize: 12, letterSpacing: ".14em", textTransform: "uppercase", color: CYAN, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{x.metier || x.nom}</div>
              {x.mission && <div style={{ fontSize: 11, lineHeight: 1.4, opacity: .8, margin: "4px 0 6px", display: "-webkit-box", WebkitLineClamp: 3, WebkitBoxOrient: "vertical", overflow: "hidden" }}>{x.mission}</div>}
              <div style={{ display: "flex", alignItems: "center", gap: 7, fontSize: 10, letterSpacing: ".18em", color: e.couleur }}>
                <span style={{ width: 7, height: 7, borderRadius: "50%", background: e.couleur, boxShadow: `0 0 8px ${e.couleur}`, animation: x.etat === "travail" ? "hoPulse 1.2s infinite" : "none" }} />
                {e.texte}
              </div>
            </div>
            {x.etat === "travail" && <span aria-hidden style={{ position: "absolute", left: 0, bottom: 0, height: 2, width: "40%", background: CYAN, boxShadow: `0 0 6px ${CYAN}`, animation: "hoBar 1.6s linear infinite" }} />}
          </div>
        );
      })}
      <style>{`@keyframes exIn{from{opacity:0;transform:translateY(14px) scale(.92);filter:blur(4px)}}
@keyframes exBob{50%{transform:translateY(-3px)}}
@keyframes hoPulse{50%{opacity:.3}}
@keyframes hoBar{from{transform:translateX(-100%)}to{transform:translateX(250%)}}`}</style>
    </div>
  );
}
