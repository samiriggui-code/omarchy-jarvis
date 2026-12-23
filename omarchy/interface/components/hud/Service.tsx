"use client";

/**
 * Le déroulé d'une demande (samir, 22/12), le même pour toutes les familles : l'icône de la famille prend la place de l'orbe, descendue en bas ;
 * Jarvis cherche ; les fenêtres de ce qu'il a trouvé (pour le web : les pages contactées) sortent de l'icône ; en haut, la timeline des infos ;
 * sous l'icône, le résumé. Tout reste jusqu'à la demande suivante, un clic sur l'orbe ou Échap.
 * Rien d'inventé : une info = une page ou un résultat que le Core a vraiment rendu, avec sa date quand elle en a une. Les sources discrètes
 * (mails, mémoire…) ne montrent ici que leur étape.
 */
import { useEffect, useMemo, useRef, useState } from "react";
import "./service.css";
import type { Objet } from "./Monde";
import { jouer } from "./sons";
import { source } from "./sources";
import type { Appel } from "./useJarvisLive";

/** Ce qui n'est pas une recherche pour quelqu'un : un réglage, un geste sur l'écran, une note prise au passage. */
const SANS = new Set(["ecran", "applis", "navigateur", "terminal", "son", "voix", "visages", "parametres", "rappels", "personas", "studio"]);
const GESTES = new Set(["Skill", "open_url", "search_open", "note_write", "memoire_retenir", "connaissances_ajouter", "sentinelle", "afficher_artefact", "dialogue_ia", "graphe"]);
const court = (outil: string) => outil.split("__").pop() || outil;
export const enService = (a: Appel) => { const s = source(a.outil).cle; return !SANS.has(s) && !s.startsWith("o-") && !GESTES.has(court(a.outil)); };

/** La question se lit juste sous la barre du haut, puis la timeline ; la forme se tient dessous, plus petite que dans la constellation, pour laisser sa place au résumé. */
const QUESTION = 104, FIL = 138;
export const placeService = (W: number, H: number, k: number) => ({ x: W / 2, y: Math.max(FIL + (H > 820 && W > 1500 ? 72 : 54) + 159 * k, H * 0.335), r: 118 * k });

export type Trace = { cle: string; question: string; appels: Appel[]; resume: string; depuis: number };
export type Info = { cle: string; titre: string; quand: string; tri: number; url?: string };

const MOIS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."];
/** « 2026-12-22T14:30 » → « 14:30 » si c'est aujourd'hui, sinon « 21 déc. » (avec l'année si ce n'est pas la nôtre). */
export function dire(date: string): { quand: string; tri: number } | null {
  const seul = /^\d{4}-\d{2}-\d{2}$/.test(date), d = new Date(seul ? `${date}T12:00:00` : date); if (!/^\d{4}-\d{2}-\d{2}/.test(date) || isNaN(+d)) return null;
  const ici = new Date(), jour = d.toDateString() === ici.toDateString(), an = d.getFullYear() === ici.getFullYear() ? "" : ` ${d.getFullYear()}`;
  return { quand: jour ? (seul ? "aujourd'hui" : d.toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" })) : `${d.getDate()} ${MOIS[d.getMonth()]}${an}`, tri: +d };
}

const TITRES = ["titre", "title", "nom", "name", "quoi", "objet", "summary", "label"], DATES = ["date", "debut", "début", "start", "quand", "heure", "jour", "published", "publie", "when"];
/** Les infos datées d'une réponse en JSON : tout objet qui a un intitulé et une date. */
export function datees(texte: string): Info[] {
  const out: Info[] = []; let j: unknown; try { j = JSON.parse(texte); } catch { return out; }
  const lire = (v: unknown) => {
    if (out.length > 11 || !v || typeof v !== "object") return; if (Array.isArray(v)) { v.forEach(lire); return; }
    const o = v as Record<string, unknown>, t = TITRES.map((c) => o[c]).find((x) => typeof x === "string" && x) as string | undefined, q = DATES.map((c) => o[c]).find((x) => typeof x === "string" && x) as string | undefined;
    if (t && q) { const d = dire(q), h = q.match(/^(\d{1,2}) ?[h:] ?(\d{2})?/); if (d) out.push({ cle: `${t}${q}`, titre: t, ...d }); else if (h) out.push({ cle: `${t}${q}`, titre: t, quand: `${h[1]}:${h[2] || "00"}`, tri: Number(h[1]) * 60 + Number(h[2] || 0) }); }
    Object.values(o).forEach(lire);
  };
  lire(j); return out;
}

/** Les infos de la demande : les pages à leur date de parution, les résultats datés, sinon les étapes, à l'heure où elles sont arrivées. */
export function infosDe(t: Trace, pages: Objet[], prive: (a: Appel) => boolean): Info[] {
  const heure = (ms: number) => new Date(Date.now() - (performance.now() - ms)).toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
  const P = pages.map((p, i) => { const d = p.date ? dire(p.date) : null; return { cle: p.cle, titre: p.nom, url: p.url, quand: d?.quand || p.site || "", tri: d ? d.tri : 9e15 + i }; });
  const D = t.appels.filter((a) => a.rendu && !prive(a)).flatMap((a) => datees(a.texte)), L = [...P, ...D];
  const l = L.length ? L : t.appels.filter(enService).map((a) => ({ cle: `${a.n}`, titre: `${source(a.outil).nom}${a.rendu ? "" : "…"}`, quand: heure(a.t0), tri: a.n }));
  return [...new Map(l.map((x) => [x.cle, x])).values()].sort((a, b) => a.tri - b.tri).slice(0, 7);
}

export default function Service({ trace, infos, cherche, W, H, k, bas, onOuvrir }: { trace: Trace; infos: Info[]; cherche: boolean; W: number; H: number; k: number; bas: number; onOuvrir: (url: string) => void }) {
  const p = placeService(W, H, k), l = Math.min(780 * k, W * 0.4), haut = p.y + p.r * 1.42 + (cherche ? 86 : 58) * Math.max(0.85, k), corps = useRef<HTMLDivElement>(null), [n, setN] = useState(0), nb = infos.length;
  useEffect(() => { if (nb > n) jouer("trouver", { i: nb }); setN(nb); }, [nb]);   // eslint-disable-line react-hooks/exhaustive-deps
  const phrases = useMemo(() => trace.resume.trim(), [trace.resume]);
  useEffect(() => { corps.current?.scrollTo({ top: 0 }); }, [phrases]);
  return (
    <div className="sv" data-service={trace.cle}>
      {trace.question && <p className="sv-question" style={{ top: QUESTION, width: l }}>{trace.question}</p>}
      {nb > 0 && <ol className="sv-infos" data-infos="" style={{ top: FIL, left: W / 2 - l / 2, width: l }} aria-label="La timeline des infos">
        {infos.map((x, i) => <li key={x.cle} style={{ ["--i" as string]: i }}>{x.url ? <button onClick={() => onOuvrir(x.url!)} title={x.titre}><b>{x.quand}</b><span>{x.titre}</span></button> : <div><b>{x.quand}</b><span>{x.titre}</span></div>}</li>)}
      </ol>}
      {phrases && <section className="sv-resume" data-resume="" data-reponse="" style={{ top: haut, left: W / 2 - Math.min(l, 640 * k) / 2, width: Math.min(l, 640 * k), maxHeight: Math.max(90, bas - haut) }}><h4>Résumé</h4><div ref={corps}>{phrases}</div></section>}
    </div>);
}
