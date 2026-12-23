"use client";

/**
 * La timeline de l'interface Jarvis (22/12), la sœur de celle du check système : les 24 dernières heures au bord gauche, une bosse par
 * heure où des fiches ont été montrées. Au repos, un simple filet dans la marge ; on s'approche (ou on la touche), elle s'ouvre, et
 * l'heure visée donne ses fiches : un clic y revient, qu'elles soient à l'écran, rangées ou fermées depuis.
 * Rien de ce qui se dit n'y est gardé : seulement le titre d'une fiche et son heure, dans ce navigateur.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import "./timeline.css";
import type { PanelSpec } from "./Stage";

export type Moment = { t: number; id: string; titre: string; c: string };
const CLE = "jarvis-timeline", JOUR = 86_400_000, HEURE = 3_600_000;
/** Jamais dans la timeline : mot de passe, caméra et visages, applications (leur fenêtre part avec elles). */
const HORS = /^(pw-|live-|face-|snap-|enrs-|md-appli-|md-streaming|md-camera)/;

/** Note chaque fiche qui arrive ; garde les dernières en mémoire pour pouvoir les remontrer. */
export function useMoments(panels: PanelSpec[]) {
  const [moments, setMoments] = useState<Moment[]>([]), memoire = useRef(new Map<string, PanelSpec>());
  useEffect(() => { try { const m = JSON.parse(localStorage.getItem(CLE) || "[]"); if (Array.isArray(m)) setMoments(m.filter((x) => x && x.t > Date.now() - JOUR && x.titre)); } catch { /* rien de gardé : elle repart de maintenant */ } }, []);
  useEffect(() => {
    const t = Date.now(), vus = panels.filter((p) => p.title && !p.visite && !HORS.test(p.id));
    vus.forEach((p) => { memoire.current.delete(p.id); memoire.current.set(p.id, p); });
    for (const id of [...memoire.current.keys()].slice(0, -30)) memoire.current.delete(id);
    setMoments((m) => {
      const neufs = vus.filter((p) => !m.some((x) => x.id === p.id && t - x.t < HEURE)).map((p) => ({ t, id: p.id, titre: p.title!, c: p.color }));
      if (!neufs.length) return m;
      const n = [...m, ...neufs].filter((x) => x.t > t - JOUR).slice(-200);
      try { localStorage.setItem(CLE, JSON.stringify(n)); } catch { /* pas de stockage */ }
      return n;
    });
  }, [panels]);
  return { moments, souvenir: useCallback((id: string) => memoire.current.get(id), []) };
}

export default function Timeline({ moments, H, ou, onRevenir }: {
  moments: Moment[]; H: number;
  ou: (id: string) => string;                    // « à l'écran », « rangée », « fermée » ; vide : on ne peut plus y revenir
  onRevenir: (id: string) => void;
}) {
  const ferme = useRef<ReturnType<typeof setTimeout> | undefined>(undefined), [ouverte, setOuverte] = useState(false), [k, setK] = useState(23), [t, setT] = useState(0);
  useEffect(() => { setT(Date.now()); const i = setInterval(() => setT(Date.now()), 60_000); return () => clearInterval(i); }, [moments]);
  if (!moments.length || !t) return null;
  const debut = new Date(t).setMinutes(0, 0, 0) - 23 * HEURE, h = H - 40, y = (i: number) => 20 + (h * (i + 0.5)) / 24, heures = Array.from({ length: 24 }, (_, i) => moments.filter((m) => Math.floor((m.t - debut) / HEURE) === i));
  const max = Math.max(3, ...heures.map((x) => x.length)), X = heures.map((x) => 8 + (44 * x.length) / max), nom = (i: number) => `${new Date(debut + i * HEURE).getHours()} h`;
  let d = `${X[0]} ${y(0)}`;
  for (let i = 1; i < 24; i++) { const q = (y(i - 1) + y(i)) / 2; d += `C${X[i - 1]} ${q} ${X[i]} ${q} ${X[i]} ${y(i)}`; }
  const la = [...heures[k]].reverse().slice(0, 7), viser = (e: React.PointerEvent<HTMLDivElement>) => { const r = e.currentTarget.getBoundingClientRect(); if (e.clientX - r.left < 112) setK(Math.max(0, Math.min(23, Math.floor(((e.clientY - r.top - 20) / h) * 24)))); };
  return (
    <div className="tl" data-timeline="" data-ouverte={ouverte || undefined} aria-label="Les fiches des 24 dernières heures" style={{ height: H }}
      onPointerEnter={(e) => { clearTimeout(ferme.current); setOuverte(true); if (!ouverte) viser(e); }} onPointerMove={viser} onPointerDown={viser} onPointerLeave={(e) => { if (e.pointerType === "mouse") { clearTimeout(ferme.current); ferme.current = setTimeout(() => { setOuverte(false); setK(23); }, 450); } }}>
      <svg aria-hidden="true">
        <g className="tl-relief"><path d={`M0 ${y(0)}L${d}L0 ${y(23)}Z`} className="tl-aire" /><path d={`M${d}`} className="tl-trait" vectorEffect="non-scaling-stroke" /></g>
        {heures.map((x, i) => <g key={i}><line x1={0} x2={i % 3 ? 4 : 9} y1={y(i)} y2={y(i)} className="tl-cran" />{i % 3 === 0 && Math.abs(i - k) > 1 && <text x={64} y={y(i) + 4} className="tl-heure">{nom(i)}</text>}
          {x.length > 0 && <circle cx={5} cy={y(i)} r={3.2} fill={x[x.length - 1].c} />}</g>)}
        <g className="tl-ici"><line x1={0} x2={56} y1={y(k)} y2={y(k)} /><rect x={52} y={y(k) - 15} width={56} height={30} rx={15} /><text x={80} y={y(k) + 5} textAnchor="middle">{nom(k)}</text></g>
      </svg>
      {ouverte && la.length > 0 && (
        <div className="tl-liste" style={{ top: Math.max(0, Math.min(H - la.length * 48 - 16, y(k) - 28)) }}>
          {la.map((m) => { const o = ou(m.id); return (
            <button key={`${m.id}${m.t}`} data-moment={m.id} disabled={!o} style={{ ["--c" as string]: m.c }} onClick={() => { onRevenir(m.id); setOuverte(false); }}>
              <i /><b>{m.titre}</b><span>{new Date(m.t).toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" })}{o ? ` · ${o}` : ""}</span></button>); })}
        </div>)}
    </div>);
}
