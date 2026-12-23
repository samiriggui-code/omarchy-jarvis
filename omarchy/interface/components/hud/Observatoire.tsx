"use client";

/**
 * L'Observatoire (22/12) : l'écran des choses complexes, à côté de l'interface principale où vivent les fenêtres. Il réunit le
 * graphe (les liens, et les schémas des agents et des automatisations), le check système et la veille. Une vue de plus = une ligne ici.
 */
export const OBSERVATOIRE = "OBSERVATOIRE";
export const VUES = [
  { id: "graphe", nom: "Liens", quoi: "Mails, tâches, personnes et leurs liens ; schémas des agents et des automatisations" },
  { id: "check", nom: "Check", quoi: "L'état de Jarvis, du ProDesk, du réseau et des satellites" },
  { id: "veille", nom: "Veille", quoi: "Les menaces sur vos domaines, vos adresses et votre réseau" },
] as const;
export type VueObservatoire = (typeof VUES)[number]["id"];
export const estObservatoire = (v: string): v is VueObservatoire => VUES.some((x) => x.id === v);

export default function Observatoire({ vue, alertes, onVue }: { vue: VueObservatoire; alertes: number; onVue: (v: VueObservatoire) => void }) {
  return (
    <nav data-observatoire={vue} aria-label="Vues de l'Observatoire" style={{ position: "absolute", top: 58, left: "50%", transform: "translateX(-50%)", zIndex: 60, display: "flex", gap: 4, padding: 4, borderRadius: 22,
      background: "rgba(6,10,22,.82)", border: "1px solid rgba(255,255,255,.18)" }}>
      {VUES.map((v) => { const la = v.id === vue; return (
        <button key={v.id} data-vue={v.id} aria-pressed={la} title={v.quoi} onClick={() => onVue(v.id)} style={{ padding: "8px 20px", borderRadius: 18, border: 0, cursor: "pointer", fontFamily: "system-ui, sans-serif",
          fontSize: 14, fontWeight: la ? 600 : 500, color: la ? "#04070d" : "#e6f3fa", background: la ? "#59ebff" : "transparent" }}>
          {v.nom}{v.id === "veille" && alertes > 0 && <span style={{ marginLeft: 7, padding: "1px 7px", borderRadius: 9, background: "#ff4b5c", color: "#fff", fontSize: 12 }}>{alertes}</span>}</button>); })}
    </nav>);
}
