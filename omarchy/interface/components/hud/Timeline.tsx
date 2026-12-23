"use client";

/**
 * La timeline de l'interface Jarvis (22/12) : au bord gauche, le relief des 24 dernières heures ; ouverte, la mémoire de Jarvis, du plus
 * récent (en bas) au plus ancien. On remonte en défilant : le Core envoie les jours d'avant au fur et à mesure (« graphe:monde fil »),
 * jusqu'au premier échange gardé. Un échange se déplie d'un clic ; une fiche encore connue se rouvre.
 * La page ne garde que le titre et l'heure des fiches : les échanges restent dans le fil du Core.
 */
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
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
    setMoments((anciens) => {
      // La même fiche redemandée dans la minute : un seul moment, qui rouvre la plus récente.
      let suivi = false;
      const m = anciens.map((x) => { const p = t - x.t < 60_000 ? vus.find((p) => p.id !== x.id && p.title === x.titre && !anciens.some((y) => y.id === p.id)) : undefined; if (!p) return x; suivi = true; return { ...x, id: p.id }; });
      const neufs = vus.filter((p) => !m.some((x) => x.id === p.id && t - x.t < HEURE)).map((p) => ({ t, id: p.id, titre: p.title!, c: p.color }));
      if (!neufs.length && suivi) { try { localStorage.setItem(CLE, JSON.stringify(m)); } catch { /* pas de stockage */ } return m; }
      if (!neufs.length) return anciens;
      const n = [...m, ...neufs].filter((x) => x.t > t - JOUR).slice(-200);
      try { localStorage.setItem(CLE, JSON.stringify(n)); } catch { /* pas de stockage */ }
      return n;
    });
  }, [panels]);
  return { moments, souvenir: useCallback((id: string) => memoire.current.get(id), []) };
}

type Echange = { t: number; qui: string; dit: string; rep: string };
type JourFil = { jour: string; moments: Echange[] };
type Ligne = { t: number; fiche?: Moment; ech?: Echange };
const demander = (avant: string) => (window as any).webkit?.messageHandlers?.jarvis?.postMessage(`graphe:monde fil${avant ? ` ${avant}` : ""}`);
const p2 = (n: number) => String(n).padStart(2, "0"), cleJour = (t: number) => { const d = new Date(t); return `${d.getFullYear()}-${p2(d.getMonth() + 1)}-${p2(d.getDate())}`; };
const heure = (t: number) => new Date(t).toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });
const nomJour = (j: string) => (j === cleJour(Date.now()) ? "Aujourd'hui" : j === cleJour(Date.now() - JOUR) ? "Hier" : new Date(`${j}T12:00`).toLocaleDateString("fr-FR", { weekday: "long", day: "numeric", month: "long", year: "numeric" }));

/** Le fil gardé par le Core, paquet par paquet : le plus récent à l'ouverture, les jours d'avant quand on remonte. */
function useFil(ouverte: boolean) {
  const [jours, setJours] = useState<JourFil[]>([]), [suite, setSuite] = useState<string | null>(null), [refus, setRefus] = useState(""), attend = useRef(false), connus = useRef(0);
  connus.current = jours.length;
  useEffect(() => {
    const f = (e: Event) => {
      const m = (e as CustomEvent).detail as { avant?: string; jours?: JourFil[]; suite?: string; refus?: string }; attend.current = false; setRefus(m.refus || "");
      if (m.refus) { setJours([]); setSuite(""); return; }
      const neufs = m.jours || [], la = new Set(neufs.map((j) => j.jour));
      if (m.avant || !connus.current) setSuite(m.suite || "");   // un simple rafraîchissement du jour ne fait pas oublier où on en est
      setJours((js) => [...js.filter((j) => !la.has(j.jour)), ...neufs].sort((a, b) => (a.jour < b.jour ? -1 : 1)));
    };
    window.addEventListener("jarvis-fil", f); return () => window.removeEventListener("jarvis-fil", f);
  }, []);
  useEffect(() => { if (ouverte) { demander(""); const i = setInterval(() => demander(""), 20_000); return () => clearInterval(i); } const i = setTimeout(() => demander(""), 4000); return () => clearTimeout(i); }, [ouverte]);   // ouverte, elle suit la conversation
  const remonter = useCallback(() => { if (!suite || attend.current) return; attend.current = true; setTimeout(() => { attend.current = false; }, 5000); demander(suite); }, [suite]);
  return { jours, suite, refus, remonter };
}

export default function Timeline({ moments, H, ou, onRevenir }: {
  moments: Moment[]; H: number;
  ou: (id: string) => string;                    // « à l'écran », « rangée », « fermée » ; vide : on ne peut plus y revenir
  onRevenir: (id: string) => void;
}) {
  const ferme = useRef<ReturnType<typeof setTimeout> | undefined>(undefined), boite = useRef<HTMLDivElement>(null), liste = useRef<HTMLDivElement>(null), haut = useRef({ h: 0, bas: true });
  const [ouverte, setOuverte] = useState(false), [tenue, setTenue] = useState(false), [deplie, setDeplie] = useState(0), [t, setT] = useState(0);
  const { jours, suite, refus, remonter } = useFil(ouverte), fermer = useCallback(() => { setOuverte(false); setTenue(false); setDeplie(0); }, []);
  useEffect(() => { setT(Date.now()); const i = setInterval(() => setT(Date.now()), 60_000); return () => clearInterval(i); }, [moments]);
  const groupes = useMemo(() => {
    const m = new Map<string, Ligne[]>(jours.map((j) => [j.jour, j.moments.map((ech) => ({ t: ech.t, ech }))]));
    moments.forEach((fiche) => { const j = cleJour(fiche.t); m.set(j, [...(m.get(j) || []), { t: fiche.t, fiche }]); });
    return [...m.entries()].sort((a, b) => (a[0] < b[0] ? -1 : 1)).map(([jour, l]) => ({ jour, lignes: l.sort((a, b) => a.t - b.t) }));
  }, [jours, moments]);
  // À l'ouverture : en bas, sur maintenant. Des jours arrivent au-dessus : ce qu'on lisait ne bouge pas.
  useLayoutEffect(() => {
    const el = liste.current; if (!el) { haut.current = { h: 0, bas: true }; return; }
    if (haut.current.bas) el.scrollTop = el.scrollHeight; else if (el.scrollHeight !== haut.current.h) el.scrollTop += el.scrollHeight - haut.current.h;
    haut.current.h = el.scrollHeight;
    if (suite && el.scrollHeight <= el.clientHeight + 80) remonter();
  }, [groupes, ouverte, suite, remonter]);
  useEffect(() => {
    if (!ouverte) return;
    const touche = (e: KeyboardEvent) => { if (e.key === "Escape") fermer(); }, dehors = (e: PointerEvent) => { if (!boite.current?.contains(e.target as Node)) fermer(); };
    window.addEventListener("keydown", touche); window.addEventListener("pointerdown", dehors); return () => { window.removeEventListener("keydown", touche); window.removeEventListener("pointerdown", dehors); };
  }, [ouverte, fermer]);
  if (!t) return null;
  const debut = new Date(t).setMinutes(0, 0, 0) - 23 * HEURE, h = H - 40, y = (i: number) => 20 + (h * (i + 0.5)) / 24, tous = groupes.flatMap((g) => g.lignes), heures = Array.from({ length: 24 }, (_, i) => tous.filter((m) => Math.floor((m.t - debut) / HEURE) === i).length);
  const max = Math.max(3, ...heures), X = heures.map((n) => 6 + (30 * n) / max);
  let d = `${X[0]} ${y(0)}`;
  for (let i = 1; i < 24; i++) { const q = (y(i - 1) + y(i)) / 2; d += `C${X[i - 1]} ${q} ${X[i]} ${q} ${X[i]} ${y(i)}`; }
  const defiler = (e: React.UIEvent<HTMLDivElement>) => { const el = e.currentTarget; haut.current.bas = el.scrollHeight - el.scrollTop - el.clientHeight < 40; haut.current.h = el.scrollHeight; if (el.scrollTop < 600) remonter(); };
  return (
    <div ref={boite} className="tl" data-timeline="" data-ouverte={ouverte || undefined} style={{ height: H }}
      onPointerEnter={(e) => { clearTimeout(ferme.current); if (e.pointerType === "mouse") ferme.current = setTimeout(() => setOuverte(true), 180); }}
      onPointerLeave={(e) => { clearTimeout(ferme.current); if (e.pointerType === "mouse" && !tenue) ferme.current = setTimeout(fermer, 700); }}>
      <button className="tl-bord" aria-label="Ouvrir la mémoire de Jarvis" aria-expanded={ouverte} onClick={() => { clearTimeout(ferme.current); setOuverte(true); setTenue(true); }}>
        <svg aria-hidden="true"><path d={`M0 ${y(0)}L${d}L0 ${y(23)}Z`} className="tl-aire" /><path d={`M${d}`} className="tl-trait" />
          {heures.map((_, i) => <g key={i}><line x1={0} x2={i % 3 ? 5 : 11} y1={y(i)} y2={y(i)} className="tl-cran" />{i % 3 === 2 && <text x={16} y={y(i) + 4} className="tl-heure">{new Date(debut + i * HEURE).getHours()} h</text>}</g>)}</svg>
      </button>
      {ouverte && (
        <section className="tl-panneau" aria-label="La mémoire de Jarvis, du plus ancien au plus récent" onPointerDown={() => setTenue(true)}>
          <div className="tl-liste" ref={liste} onScroll={defiler} onWheel={() => setTenue(true)} tabIndex={0}>
            <p className="tl-fin">{refus || (suite === null ? "Je relis ma mémoire…" : suite ? "Je remonte dans le temps…" : "Le début de ma mémoire.")}</p>
            {groupes.map((g) => <div key={g.jour} data-jour={g.jour}><h3>{nomJour(g.jour)}</h3>
              {g.lignes.map((l, i) => {
                if (l.fiche) { const f = l.fiche, o = ou(f.id); return <button key={`f${f.id}${l.t}`} className="tl-l tl-fiche" data-moment={f.id} disabled={!o} onClick={() => { onRevenir(f.id); fermer(); }}><time>{heure(l.t)}</time><div><b>{f.titre}</b><span>{o ? `Fiche ${o} : la revoir` : "Fiche montrée"}</span></div></button>; }
                const e = l.ech!, la = deplie === l.t; return <button key={`e${l.t}-${i}`} className="tl-l" data-echange="" aria-expanded={la} onClick={() => setDeplie(la ? 0 : l.t)}><time>{heure(l.t)}</time><div><b>{e.dit}</b>{e.rep && <span>{e.rep}</span>}</div></button>; })}
            </div>)}
          </div>
          <button className="tl-bas" onClick={() => { haut.current.bas = true; liste.current?.scrollTo({ top: 1e9, behavior: "smooth" }); }}>Revenir à maintenant</button>
        </section>)}
    </div>);
}
