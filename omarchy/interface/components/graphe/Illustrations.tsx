"use client";

/**
 * Les illustrations dans la vue Graphe (21/12) : ce que Jarvis sait de lui-même (structure, agents, automatisations,
 * mémoire, plans, Claude, code), dessiné par Archify. Le Core fabrique la page (« graphe:illustrer <sujet> ») et la range
 * dans ses diagrammes ; la page l'affiche par le relais (`/diagram/<nom>`), en plein écran par-dessus le graphe, dans un
 * cadre en bac à sable. La page ne choisit jamais un fichier : elle ne connaît que les sujets que le Core lui a donnés.
 * Chaque sujet dit les modes que son fournisseur sait remplir (arbre, chronologie, cycle de vie…) : le menu propose
 * sujet × mode (« graphe:illustrer <sujet> <mode> », le mode par défaut sans mode : l'ordre d'avant).
 */
import { useEffect, useRef, useState } from "react";
import { RELAIS } from "@/lib/api/hote";
import { post } from "./espaces";

export type Illustration = { nom: string; titre: string; erreur?: string; n: number };
type Mode = { mode: string; libelle: string; nom: string; fait: number };
type Sujet = { sujet: string; quoi: string; nom: string; fait: number; modes?: Mode[] };

const MONO = "ui-monospace, monospace";
const NOMS: Record<string, string> = { jarvis: "Jarvis", agents: "Agents", automatisations: "Automatisations", memoire: "Mémoire",
  plans: "Plans", claude: "Claude", code: "Code" };
const depuis = (t: number) => {
  if (!t) return "jamais dessinée";
  const m = Math.round((Date.now() / 1000 - t) / 60);
  return m < 1 ? "à l'instant" : m < 60 ? `il y a ${m} min` : m < 1440 ? `il y a ${Math.round(m / 60)} h` : `il y a ${Math.round(m / 1440)} j`;
};

export function Illustrations({ illustration, bouton }: { illustration: Illustration | null; bouton: React.CSSProperties }) {
  const [sujets, setSujets] = useState<Sujet[]>([]);
  const [menu, setMenu] = useState(false);
  const [encours, setEncours] = useState("");         // « sujet mode » en train d'être dessiné
  const [choix, setChoix] = useState<Record<string, string>>({});   // le mode choisi par sujet (défaut : le premier)
  const [vue, setVue] = useState<{ nom: string; titre: string; sujet: string; mode: string } | null>(null);
  const [erreur, setErreur] = useState("");
  const [cle, setCle] = useState(0);                  // recharger le cadre après un nouveau dessin
  const sujetsRef = useRef<Sujet[]>([]);
  sujetsRef.current = sujets;

  useEffect(() => {
    const recevoir = (ev: Event) => setSujets(((ev as CustomEvent).detail?.sujets as Sujet[]) || []);
    window.addEventListener("jarvis-illustrations", recevoir);
    post("graphe:illustrations");
    return () => window.removeEventListener("jarvis-illustrations", recevoir);
  }, []);

  // Une illustration arrive du Core (dessinée depuis ce menu, ou demandée à la voix) : elle s'ouvre.
  useEffect(() => {
    if (!illustration) return;
    setEncours("");
    if (illustration.erreur || !illustration.nom) { setErreur(illustration.erreur || "dessin impossible"); return; }
    setErreur("");
    setMenu(false);
    const s = sujetsRef.current.find((x) => (x.modes || []).some((m) => m.nom === illustration.nom));
    const m = s?.modes?.find((x) => x.nom === illustration.nom);
    setVue({ nom: illustration.nom, titre: illustration.titre, sujet: s?.sujet || illustration.nom.replace(/^illustration-/, ""), mode: m?.mode || "" });
    setCle((k) => k + 1);
  }, [illustration]);

  useEffect(() => {
    if (!vue) return;
    const echap = (e: KeyboardEvent) => { if (e.key === "Escape") setVue(null); };
    window.addEventListener("keydown", echap);
    return () => window.removeEventListener("keydown", echap);
  }, [vue]);

  const modes = (s: Sujet): Mode[] => s.modes?.length ? s.modes : [{ mode: "", libelle: "", nom: s.nom, fait: s.fait }];
  const mode = (s: Sujet): Mode => modes(s).find((m) => m.mode === choix[s.sujet]) || modes(s)[0];
  const defaut = (sujet: string, m: string) => !m || m === (sujets.find((x) => x.sujet === sujet)?.modes?.[0]?.mode ?? m);
  const dessiner = (sujet: string, m: string) => {
    setEncours(`${sujet} ${m}`); setErreur("");
    post(defaut(sujet, m) ? `graphe:illustrer ${sujet}` : `graphe:illustrer ${sujet} ${m}`);
  };
  const ouvrir = (s: Sujet) => {
    const m = mode(s);
    setMenu(false); setVue({ nom: m.nom, titre: NOMS[s.sujet] || s.sujet, sujet: s.sujet, mode: m.mode }); setCle((k) => k + 1);
  };

  return (
    <>
      <div style={{ position: "absolute", top: 120, right: 40, zIndex: 6, display: "flex", flexDirection: "column", alignItems: "flex-end", gap: 8 }}>
        <button data-illustrer="" style={{ ...bouton, borderColor: menu ? "rgba(125,211,252,.7)" : bouton.borderColor }} onClick={() => setMenu((m) => !m)}>
          ◈ ILLUSTRER</button>
        {menu && (
          <div data-illustrations="" style={{ width: 340, padding: 10, borderRadius: 14, display: "grid", gap: 6, background: "rgba(6,10,22,.9)",
            border: "1px solid rgba(125,211,252,.35)", boxShadow: "0 18px 50px rgba(0,0,0,.55)", backdropFilter: "blur(14px) saturate(160%)" }}>
            {sujets.map((s) => {
              const m = mode(s);
              const enCours = encours === `${s.sujet} ${m.mode}`;
              return (
              <div key={s.sujet} data-sujet={s.sujet} style={{ display: "flex", alignItems: "center", gap: 8, padding: "6px 8px", borderRadius: 10,
                background: "rgba(255,255,255,.03)" }}>
                <div style={{ flex: 1, minWidth: 0 }}>
                  <div style={{ fontFamily: MONO, fontSize: 11.5, letterSpacing: ".12em", color: "#e6f3fa" }}>{(NOMS[s.sujet] || s.sujet).toUpperCase()}</div>
                  <div style={{ fontFamily: "system-ui, sans-serif", fontSize: 11.5, color: "rgba(230,243,250,.84)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}
                    title={s.quoi}>{enCours ? "je dessine…" : depuis(m.fait)}</div>
                  {modes(s).length > 1 && (
                    <div data-modes="" style={{ display: "flex", flexWrap: "wrap", gap: 4, marginTop: 5 }}>
                      {modes(s).map((x) => (
                        <button key={x.mode} data-mode={x.mode} aria-pressed={x.mode === m.mode}
                          style={{ ...bouton, padding: "2px 7px", fontSize: 10, borderColor: x.mode === m.mode ? "rgba(125,211,252,.7)" : bouton.borderColor,
                            opacity: x.mode === m.mode ? 1 : 0.7 }}
                          onClick={() => setChoix((c) => ({ ...c, [s.sujet]: x.mode }))}>{x.libelle.toUpperCase()}</button>))}
                    </div>)}
                </div>
                {!!m.fait && <button style={{ ...bouton, padding: "4px 10px" }} onClick={() => ouvrir(s)}>VOIR</button>}
                <button style={{ ...bouton, padding: "4px 10px", opacity: encours ? 0.5 : 1 }} disabled={!!encours} onClick={() => dessiner(s.sujet, m.mode)}>
                  {m.fait ? "↻" : "DESSINER"}</button>
              </div>); })}
            {!sujets.length && <div style={{ fontFamily: "system-ui, sans-serif", fontSize: 12.5, color: "rgba(230,243,250,.84)", padding: 6 }}>Liste des sujets…</div>}
            {erreur && <div role="alert" style={{ fontFamily: "system-ui, sans-serif", fontSize: 12.5, color: "#ff9f9f", padding: 6 }}>{erreur}</div>}
          </div>)}
      </div>

      {vue && (
        <div data-illustration={vue.nom} style={{ position: "absolute", inset: "112px 0 0 0", zIndex: 8, display: "flex", flexDirection: "column", background: "rgba(3,6,14,.94)", borderTop: "1px solid rgba(125,211,252,.18)" }}>{/* sous l'heure et les boutons de l'interface */}
          <div style={{ display: "flex", alignItems: "center", gap: 10, padding: "14px 24px", fontFamily: MONO, fontSize: 11, letterSpacing: ".16em", color: "#e6f3fa" }}>
            <span style={{ color: "rgba(125,211,252,.9)" }}>◈ ILLUSTRATION</span><span>{vue.titre.toUpperCase()}</span>
            {encours && <span style={{ color: "rgba(230,243,250,.84)" }}>· je redessine…</span>}
            <button style={{ ...bouton, marginLeft: "auto", opacity: encours ? 0.5 : 1 }} disabled={!!encours} onClick={() => dessiner(vue.sujet, vue.mode)}>↻ REDESSINER</button>
            <button style={bouton} onClick={() => setVue(null)}>✕ GRAPHE</button>
          </div>
          {/* bac à sable : scripts permis, mais ni l'origine du relais ni la page de Jarvis ne sont joignables */}
          <iframe key={cle} title={vue.titre} src={`${RELAIS}/diagram/${encodeURIComponent(vue.nom)}`} sandbox="allow-scripts allow-downloads"
            style={{ flex: 1, border: 0, margin: "0 24px 24px", borderRadius: 12, background: "#0b1020", colorScheme: "dark" }} />
        </div>)}
    </>
  );
}
