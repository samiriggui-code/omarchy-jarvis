"use client";

/**
 * Un monde ouvert (22/12, idée de samir) : la source choisie a pris la place de l'orbe (Deploiement.tsx) et tend ses fils vers ce qu'elle
 * contient. Les cartes sortent de la forme et y rentrent quand on change de monde. Chacune a la forme de son objet : un cadran pour un
 * chauffage, un écran pour une télé, une page pour une page. Rien d'inventé : ce qui n'a pas été lu n'est pas montré.
 */
import { useEffect, useState, type CSSProperties } from "react";
import "./monde.css";
import { jouer } from "./sons";

export type Objet = { cle: string; genre: string; nom: string; etat?: string; detail?: string; actif?: boolean; valeur?: number | null; consigne?: number | null; bas?: number | null; haut?: number | null; url?: string; site?: string; image?: string; texte?: string; action?: string; date?: string };   // action : « vue:… », « parametres » ou « dire:… » (une phrase adressée à Jarvis)
export type ContenuMonde = { objets: Objet[]; vide?: string; vue?: Record<string, unknown> };   // vue : la forme propre à une grande famille (components/familles)
export const SORTIE_MONDE = 560;   // ms : les cartes rentrent dans la forme avant qu'elle ne parte

/** Les liens d'une recherche, tels que l'outil les rend : [{"title": …, "url": …}], même si le texte a été coupé. */
export function liens(texte: string): { titre: string; url: string }[] {
  const out = new Map<string, { titre: string; url: string }>();
  for (const m of texte.matchAll(/"title"\s*:\s*"((?:[^"\\]|\\.)*)"\s*,\s*"url"\s*:\s*"(https:\/\/[^"\s]+)"/g)) { let titre = m[1]; try { titre = JSON.parse(`"${m[1]}"`); } catch { /* tel quel */ } if (!out.has(m[2])) out.set(m[2], { titre, url: m[2] }); }
  return [...out.values()];
}

const n1 = (x: number) => x.toFixed(1).replace(".", ",");
function Cadran({ o }: { o: Objet }) {
  const a = (t: number) => ((Math.max(10, Math.min(26, t)) - 10) / 16) * 240 - 210, p = (t: number, r: number) => { const g = (a(t) * Math.PI) / 180; return `${60 + Math.cos(g) * r} ${60 + Math.sin(g) * r}`; }, arc = (de: number, vers: number) => `M${p(de, 48)}A48 48 0 ${a(vers) - a(de) > 180 ? 1 : 0} 1 ${p(vers, 48)}`;
  if (o.valeur == null) return null;
  return <svg className="mn-cadran" viewBox="0 0 120 104" role="img" aria-label={`${n1(o.valeur)} degrés`}><path d={arc(10, 26)} className="fond" /><path d={arc(10, Math.max(10.1, o.valeur))} className="plein" />{o.consigne != null && <path d={`M${p(o.consigne, 39)}L${p(o.consigne, 57)}`} className="vise" />}<text x="60" y="66">{n1(o.valeur)}°</text></svg>;
}
function Dedans({ o }: { o: Objet }) {
  const [casse, setCasse] = useState(false);
  useEffect(() => setCasse(false), [o.image]);
  if (o.genre === "chauffage") return <><Cadran o={o} /><div className="mn-t"><b>{o.nom}</b><span className={o.actif ? "vif" : ""}>{o.etat}</span>{o.consigne != null && <small>réglé sur {n1(o.consigne)}°</small>}</div></>;
  if (o.genre === "tele") return <><i className={`mn-ecran${o.actif ? " vif" : ""}`} aria-hidden="true" /><div className="mn-t"><b>{o.nom}</b><span className={o.actif ? "vif" : ""}>{o.etat}</span>{o.detail && <small>{o.detail}</small>}</div></>;
  if (o.genre === "linge") return <><i className={`mn-tambour${o.actif ? " vif" : ""}`} aria-hidden="true" /><div className="mn-t"><b>{o.nom}</b><span className={o.actif ? "vif" : ""}>{o.etat}</span>{o.detail && <small>{o.detail}</small>}</div></>;
  if (o.genre === "box") return <div className="mn-t"><b>{o.nom}</b><span className={o.actif ? "vif" : ""}>{o.etat}</span>{o.bas != null && <small>reçoit {n1(o.bas)}{o.haut != null ? `, envoie ${n1(o.haut)}` : ""}</small>}</div>;
  if (["page", "video", "image"].includes(o.genre)) return <>
    {/* eslint-disable-next-line @next/next/no-img-element */}
    {o.image && !casse && <div className="mn-photo"><img src={o.image} alt="" referrerPolicy="no-referrer" draggable={false} onError={() => setCasse(true)} />{o.genre === "video" && <em aria-hidden="true">▶</em>}</div>}
    <div className="mn-t"><small className="mn-site">{o.genre === "video" ? "Vidéo · " : o.genre === "image" ? "Image · " : ""}{o.site}</small><b className="long">{o.nom}</b>{!o.image && o.texte && <p>{o.texte}</p>}</div></>;
  // eslint-disable-next-line @next/next/no-img-element
  if (o.genre === "personne") return <>{o.image && !casse && <img className="mn-visage" src={o.image} alt="" draggable={false} onError={() => setCasse(true)} />}<div className="mn-t"><b>{o.nom}</b>{o.etat && <span className={o.actif ? "vif" : ""}>{o.etat}</span>}{o.texte && <p>{o.texte}</p>}</div></>;
  if (o.genre === "jauge") return <div className="mn-t"><b>{o.nom}</b><span className={o.actif ? "vif" : ""}>{o.etat}</span>{o.valeur != null && <div className="mn-barre"><i style={{ width: `${Math.max(2, Math.min(100, o.valeur))}%` }} /></div>}</div>;
  return <div className="mn-t"><b className="long">{o.nom}</b>{o.etat && <span className={o.actif ? "vif" : ""}>{o.etat}</span>}{o.detail && <small>{o.detail}</small>}</div>;
}

export default function Monde({ contenu, couleur, part, centre, W, H, k, haut, seul, onObjet }: {
  contenu: ContenuMonde | null; couleur: string; part: boolean;       // part : les cartes rentrent
  centre: { x: number; y: number; r: number }; W: number; H: number; k: number; haut: number;
  seul?: "L" | "R" | null;             // une fiche tient l'autre côté : toutes les cartes de celui-ci
  onObjet: (o: Objet) => void;
}) {
  // Une goutte par carte, au moment où elle sort de la forme.
  const nb = contenu?.objets.length || 0;
  useEffect(() => { if (part || !nb) return; const m = Array.from({ length: Math.min(12, nb) }, (_, i) => setTimeout(() => jouer("carte", { i, cote: i % 2 ? 0.6 : -0.6 }), 1250 + i * 100)); return () => m.forEach(clearTimeout); }, [nb, part]);
  if (!contenu) return null;
  const web = contenu.objets.some((o) => ["page", "video", "image"].includes(o.genre)), gens = contenu.objets.some((o) => o.genre === "personne"), liste = contenu.objets.slice(0, seul ? 4 : web ? 6 : gens ? 12 : 8), l = Math.max(210, Math.min(web ? 360 : 300, W * (web ? 0.185 : 0.15))), bas = H - 250 * k;
  const places = liste.map((o, i) => { const g = seul ? seul === "L" : i % 2 === 0, rang = seul ? i : i >> 1, n = seul ? liste.length : Math.ceil((liste.length - (g ? 0 : 1)) / 2), y = haut + ((rang + 0.5) * (bas - haut)) / Math.max(1, n), loin = n > 4 ? (rang % 2 ? 0.415 : 0.245) : rang % 2 === (g ? 0 : 1) ? 0.375 : 0.305, x = W / 2 + (g ? -1 : 1) * Math.min(W * loin, W / 2 - l / 2 - 44); return { o, x, y, g, i }; });
  return (
    <div className="mn" data-monde="" data-part={part || undefined} style={{ ["--c" as string]: couleur }}>
      <svg aria-hidden="true">{places.map(({ o, x, y, g, i }) => { const a = Math.atan2(y - centre.y, x - centre.x), px = centre.x + Math.cos(a) * centre.r * 1.18, py = centre.y + Math.sin(a) * centre.r * 1.05, qx = x + ((g ? 1 : -1) * l) / 2, m = (qx - px) * 0.5, d = `M${px.toFixed(1)} ${py.toFixed(1)}C${(px + m).toFixed(1)} ${py.toFixed(1)} ${(qx - m).toFixed(1)} ${y.toFixed(1)} ${qx.toFixed(1)} ${y.toFixed(1)}`; return <g key={o.cle} style={{ ["--i" as string]: i }} className={o.actif || web ? "vif" : ""}><path className="mn-fil" d={d} pathLength={100} /><path className="mn-lum" d={d} pathLength={100} /><circle cx={qx} cy={y} r={3.6} /></g>; })}</svg>
      {places.map(({ o, x, y, i }) => <button key={o.cle} className={`mn-carte g-${o.genre}`} data-objet={o.cle} data-actif={o.actif || undefined} onClick={() => onObjet(o)} style={{ left: x - l / 2, top: y, width: l, ["--i" as string]: i, ["--dx" as string]: `${centre.x - x}px`, ["--dy" as string]: `${centre.y - y}px` } as CSSProperties}><Dedans o={o} /></button>)}
      {!liste.length && contenu.vide && <p className="mn-vide" style={{ top: centre.y + centre.r * 1.42 + 116 }}>{contenu.vide}</p>}
    </div>);
}
