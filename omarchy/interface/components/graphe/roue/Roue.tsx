"use client";

/**
 * Le check système (22/12, docs/claude/handoff/2026-12-22-check-systeme/) : la roue en 3D (scene.ts), la liste qui défile, la
 * frise des 24 heures et, autour de la carte choisie, le détail en constellation (Detail.tsx).
 * Le Core vérifie (« graphe:controle »), la page montre. Rien n'est corrigé d'ici : la demande à Jarvis part comme une phrase
 * tapée dans la conversation, avec les mêmes accords et les mêmes garde-fous.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import "@/components/polices.css";
import "./roue.css";
import { jouer, type Son } from "@/components/hud/sons";
import { post } from "../espaces";
import { Detail, type Poser } from "./Detail";
import { Eventail } from "./Eventail";
import { SceneRoue, type Analyseur } from "./scene";
import { MOT, RANG, type Chemin, type MessageControle, type Palette, type PointRoue, type Serie, type Systeme, type Verdict } from "./types";

const heure = (i: number) => `${(new Date().getHours() - 23 + i + 48) % 24} h`;
/** La roue s'entend aussi quand Jarvis écoute (le check se lance à la voix) : une note par point, plus marquée quand il y a un souci. */
const son = (s: Son, i = 0) => jouer(s, { i, ecoute: true });
const jour = () => document.documentElement.dataset.theme === "light";
const pire = (a: { v: Verdict }, b: { v: Verdict }) => RANG[b.v] - RANG[a.v];

function palette(el: HTMLElement): Palette {
  const s = getComputedStyle(el), v = (n: string) => s.getPropertyValue(`--${n}`).trim();
  return { ok: v("ok"), warn: v("warn"), crit: v("crit"), rien: v("rien"), pause: v("rien"), jarvis: v("accent"), encre: v("encre"), doux: v("doux"), carte: v("verre2"), attente: v("attente"), metal: v("metal"), secteur: v("secteur") };
}

/** La frise de droite : les 24 dernières heures. Elle suit le point de devant s'il a son propre historique. */
function Frise({ serie, haut }: { serie: Serie; haut: number }) {
  const [k, setK] = useState<number | null>(null), H = Math.max(300, haut), b = serie.b || 0, m = Math.max(...serie.d, b + 1), h = H - 90, y = (i: number) => 46 + (h * (i + 0.5)) / 24, i0 = k ?? 23, co = serie.s ? "var(--warn)" : "var(--accent)", l = k === null ? 56 : 150;
  const X = serie.d.map((v) => 104 - (46 * Math.max(0, v - b)) / (m - b));
  let d = `${X[0]} ${y(0)}`;
  for (let i = 1; i < 24; i++) { const q = (y(i - 1) + y(i)) / 2; d += `C${X[i - 1]} ${q} ${X[i]} ${q} ${X[i]} ${y(i)}`; }
  return (
    <div className="ro-frise" aria-label={`${serie.t}, sur 24 heures`} onPointerLeave={() => setK(null)}
      onPointerMove={(e) => setK(Math.max(0, Math.min(23, Math.floor(((e.clientY - e.currentTarget.getBoundingClientRect().top - 46) / h) * 24))))}>
      <svg>
        <text x={104} y={26} textAnchor="end" fill="var(--doux)" fontSize={13}>{serie.t.split(",")[0]}</text>
        <path d={`M112 ${y(0)}L${d}L112 ${y(23)}Z`} fill={co} opacity={0.2} /><path d={`M${d}`} fill="none" stroke={co} strokeWidth={2.4} strokeDasharray="1 4.5" strokeLinecap="round" />
        {serie.d.map((_, i) => <g key={i}><line x1={i % 3 ? 108 : 102} x2={112} y1={y(i)} y2={y(i)} stroke="var(--doux)" opacity={0.6} />{i % 3 === 0 && Math.abs(i - i0) > 1 && <text x={48} y={y(i) + 4} textAnchor="end" fill="var(--doux)" fontSize={12}>{heure(i)}</text>}</g>)}
        <line x1={60} x2={112} y1={y(i0)} y2={y(i0)} stroke="var(--or)" strokeWidth={1.5} /><rect x={64 - l} y={y(i0) - 15} width={l} height={30} rx={15} fill="var(--verre2)" stroke="var(--or)" strokeWidth={1.5} />
        <text x={64 - l / 2} y={y(i0) + 5} textAnchor="middle" fill="var(--encre)" fontSize={15} fontWeight={600}>{heure(i0)}{k === null ? "" : ` : ${serie.d[i0]}${serie.u}`}</text>
      </svg>
    </div>);
}

function Ligne({ p, onClick }: { p: PointRoue; onClick: () => void }) {
  return <li><button className={`ro-pt v-${p.v}`} data-point={p.code} onClick={onClick}><i /><span>{p.n}</span><code>{p.code}</code><em>{p.r?.d}</em></button></li>;
}

export default function Roue({ messages, analyser, etat, onEclat }: {
  messages: MessageControle[];          // tout ce que le Core a déjà dit de ce check (la page les garde, la vue peut s'ouvrir après)
  analyser: Analyseur | null; etat: string; onEclat: (ouvert: boolean) => void;
}) {
  const boite = useRef<HTMLDivElement>(null), toile = useRef<HTMLCanvasElement>(null), scene = useRef<SceneRoue | null>(null), pts = useRef<PointRoue[]>([]), fil = useRef<HTMLOListElement>(null), lus = useRef(0);
  const [syst, setSyst] = useState<Systeme[]>([]), [, redessiner] = useState(0), [actif, setActif] = useState(-1), [mode, setMode] = useState<"attente" | "check" | "libre">("attente"), [front, setFront] = useState(0);
  const [ouvert, setOuvert] = useState(-1), [glisse, setGlisse] = useState<"" | "loin" | "pres">(""), poser = useRef<Poser | null>(null), eventail = useRef<Poser | null>(null), demande = useRef("");
  const [erreurs, setErreurs] = useState<number[]>([]), [refus, setRefus] = useState(""), [panne, setPanne] = useState(false), [montage, setMontage] = useState(0), [haut, setHaut] = useState(900);
  const [chemins, setChemins] = useState<Record<string, Chemin>>({}), [quand, setQuand] = useState(0), [confies, setConfies] = useState<Set<string>>(new Set());
  const ordres = useRef<MessageControle[]>([]);
  const maj = useCallback(() => redessiner((n) => n + 1), []);

  // Les messages du Core, dans l'ordre. Un nouveau check remet la roue à zéro ; un constat attend que la roue arrive à lui.
  useEffect(() => {
    if (messages.length < lus.current) lus.current = 0;
    for (const m of messages.slice(lus.current)) {
      if (m.kind === "controle_chemin") { if (m.code && m.boites) setChemins((s) => ({ ...s, [m.code!]: { boites: m.boites!, liens: m.liens || [] } })); continue; }
      if (m.phase === "ordre") { ordres.current.push(m); continue; }   // Jarvis pilote la roue : la voix et le geste font ce que fait la main
      if (m.phase === "refus") { setRefus(m.refus || "Refusé"); continue; }
      if (m.phase === "debut" && m.systemes) {
        pts.current = m.systemes.flatMap((s, i) => s.p.map((p) => ({ s: i, code: p.code, n: p.n, r: null, v: "rien" as Verdict, vu: false })));
        setRefus(""); setErreurs([]); setChemins({}); setConfies(new Set()); setOuvert(-1); setActif(-1); setQuand((m.quand || 0) * 1000); setSyst(m.systemes); setMode("check"); setMontage((n) => n + 1); son("familles");
      } else if (m.phase === "points") for (const r of m.points || []) {
        const i = pts.current.findIndex((p) => p.code === r.code), p = pts.current[i];
        if (!p) continue;
        p.r = r; p.v = r.v;
        if (p.vu) scene.current?.carte(i, 1.3);
      } else if (m.phase === "fin") setErreurs(m.erreurs || []);
    }
    lus.current = messages.length; maj();
  }, [messages, maj]);

  const finir = useCallback(() => {
    pts.current.forEach((p) => { if (p.r) p.vu = true; });
    const v = pts.current.reduce((a, p, i) => (RANG[p.v] > RANG[pts.current[a].v] ? i : a), 0);
    setMode("libre"); scene.current?.liberer(v); maj(); son("centre");
  }, [maj]);
  const refermer = useCallback(() => { scene.current?.refermer(); setOuvert((o) => { if (o >= 0) son("ranger"); return -1; }); }, []);
  const ouvrir = useCallback((i: number) => { if (i < 0) return refermer(); if (!scene.current || !pts.current[i]?.r) return; scene.current.ouvrir(i); setOuvert(i); son("trouver", i); }, [refermer]);
  // Confier : la phrase part comme si elle était tapée dans la conversation, la carte plonge dans l'orbe.
  const confier = useCallback(() => {
    const i = scene.current?.front ?? -1, p = pts.current[i], q = demande.current.trim();
    if (!p || !q) return;
    post("ask:" + q); post("kbd:off"); p.v = "jarvis"; setConfies((s) => new Set(s).add(p.code)); scene.current?.confier(); son("aspirer"); setOuvert(-1); maj();
  }, [maj]);

  // La scène vit le temps d'un check. Contexte 3D perdu : elle se reconstruit avec ce qui est déjà vu.
  useEffect(() => {
    if (!montage || !toile.current || !boite.current || !pts.current.length) return;
    try {
      const s = scene.current = new SceneRoue(toile.current, syst, pts.current, palette(boite.current), jour(), { vu: (i) => { maj(); son(RANG[pts.current[i]?.v] >= 2 ? "trouver" : "carte", i); }, systeme: (i) => { setActif(i); son("passage", i); }, devant: (i) => { setFront(i); son("carte", i); }, ouvrir, confier, glisse: setGlisse, place: (q) => { poser.current?.(q); eventail.current?.(q); }, fini: finir, perdu: () => setTimeout(() => setMontage((n) => n + 1), 500) });
      setPanne(false);
      return () => { s.detruire(); if (scene.current === s) scene.current = null; };
    } catch (e) { console.warn("[roue] la 3D n'a pas pu démarrer", e); setPanne(true); pts.current.forEach((p) => { p.vu = true; }); setMode("libre"); }
  }, [montage]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (scene.current) { scene.current.analyseur = analyser; scene.current.etatJarvis = etat; } }, [analyser, etat, montage]);
  useEffect(() => {
    const o = new MutationObserver(() => { if (boite.current) scene.current?.theme(palette(boite.current), jour()); maj(); });
    o.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    const f = () => setHaut((boite.current?.clientHeight || 900) - 150); f(); window.addEventListener("resize", f);
    return () => { o.disconnect(); window.removeEventListener("resize", f); };
  }, [maj]);
  useEffect(() => { onEclat(ouvert >= 0); return () => onEclat(false); }, [ouvert, onEclat]);
  useEffect(() => {
    const f = (e: KeyboardEvent) => {
      if (e.key === "Escape") return refermer();
      if (/^(TEXTAREA|INPUT|BUTTON)$/.test((e.target as HTMLElement).tagName)) return;
      if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); scene.current?.pas(e.key === "ArrowDown" ? 1 : -1); }
      if (e.key === "Enter" && mode === "libre" && ouvert < 0) ouvrir(front);
    };
    window.addEventListener("keydown", f); return () => window.removeEventListener("keydown", f);
  }, [ouvert, mode, front, ouvrir, refermer]);

  useEffect(() => {
    for (const o of ordres.current.splice(0)) {
      if (o.ordre === "fermer") refermer(); else if (o.ordre === "confier") confier(); else if (o.ordre === "resultat") finir(); else if (o.ordre === "suivant") { if (ouvert >= 0) scene.current?.pas(1); else ouvrir(front); }
      else if (o.ordre === "ouvrir") ouvrir(pts.current.findIndex((p) => p.code === o.code));
    }
  });
  const P = pts.current, choisi = ouvert >= 0 ? P[ouvert] : null, chemin = choisi ? chemins[choisi.code] : undefined;
  useEffect(() => { if (choisi && !chemin) post(`graphe:controle chemin ${choisi.code}`); }, [choisi, chemin]);
  const vus = P.filter((p) => p.vu), nb = (v: Verdict) => vus.filter((p) => p.v === v).length, traiter = P.filter((p) => RANG[p.v] >= 2 || p.v === "rien" || p.v === "jarvis").sort(pire), graves = P.filter((p) => RANG[p.v] >= 2).length;
  useEffect(() => { if (mode === "check") fil.current?.scrollTo({ top: 1e6 }); }, [vus.length, mode]);
  const aller = (i: number) => { if (mode !== "libre") return; if (panne) return; if (i === front || ouvert >= 0) ouvrir(i); else scene.current?.vers(i); };
  const suivant = (v: Verdict) => { for (let k = 1; k <= P.length; k++) { const i = (front + k) % P.length; if (P[i].v === v) return scene.current?.vers(i); } };
  const serie = useMemo<Serie | null>(() => { const s = mode === "libre" ? P[ouvert >= 0 ? ouvert : front]?.r?.serie : null; return s && !s.l && s.d.length === 24 ? s : erreurs.length === 24 ? { t: "Erreurs du journal", d: erreurs, u: " erreurs" } : null; }, [mode, front, ouvert, erreurs, P]);
  const titre = mode === "attente" ? (refus ? "Check réservé" : "Je me prépare") : mode === "check" ? (actif >= 0 ? syst[actif]?.n : "Je vérifie tout") : nb("crit") ? `${nb("crit")} panne${nb("crit") > 1 ? "s" : ""} à régler` : graves ? `${graves} point${graves > 1 ? "s" : ""} à surveiller` : "Tout va bien";
  const sous = choisi && !refus ? "Jetez la carte dans l'orbe pour la confier à Jarvis." : refus || (mode === "check" ? (actif >= 0 ? syst[actif]?.q : "En lecture seule, rien n'est modifié") : mode === "libre" ? "Tournez la roue, puis cliquez sur la carte de devant." : "Le Core commence le check");

  return (
    <div ref={boite} className={`ro${choisi ? " ro-e" : ""}`} data-roue={mode} data-glisse={glisse}>
      <canvas key={montage} ref={toile} tabIndex={0} aria-label="Roue des contrôles : flèches haut et bas pour tourner, Entrée pour ouvrir" />
      <div className="ro-titre"><h1>{titre}</h1><p>{sous}</p></div>
      <div className="ro-actions">
        {choisi ? <><button onClick={() => scene.current?.pas(1)}>Suivant</button><button onClick={refermer}>Revenir à la roue</button></> : mode === "check" ? <button onClick={finir}>Aller au résultat</button> : <button onClick={() => { setRefus(""); post("graphe:controle"); }}>{mode === "libre" ? "Refaire le check" : "Lancer le check"}</button>}
      </div>
      {!!P.length && <aside className="ro-liste ro-verre">
        <h2><span>{mode === "libre" ? "À regarder" : "Contrôles"}</span><span>{mode === "libre" ? traiter.length : `${vus.length} / ${P.length}`}</span></h2>
        <ol ref={fil}>
          {mode === "libre" ? traiter.map((p) => <Ligne key={p.code} p={p} onClick={() => aller(P.indexOf(p))} />)
            : vus.map((p, i) => <div key={p.code}>{p.s !== vus[i - 1]?.s && <li className="ro-groupe">{syst[p.s]?.n}<small>{syst[p.s]?.r}</small></li>}<Ligne p={p} onClick={() => {}} /></div>)}
          {mode === "libre" && !traiter.length && <li className="ro-groupe">Rien à traiter.</li>}
        </ol>
        <div className="ro-comptes">{(["ok", "warn", "crit", "rien", "pause"] as Verdict[]).filter((v, i) => i < 3 || nb(v)).map((v) => <button key={v} className={`ro-compte v-${v}`} title="Tourner jusqu'au suivant" onClick={() => mode === "libre" && suivant(v)}><i /><b>{nb(v)}</b>{MOT[v]}</button>)}</div>
        {!!quand && <small style={{ padding: "0 14px 10px" }}>Check de {new Date(quand).toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" })}{confies.size ? `, ${confies.size} confié${confies.size > 1 ? "s" : ""} à Jarvis` : ""}</small>}
      </aside>}
      {serie && <Frise serie={serie} haut={haut} />}
      {choisi && <Eventail points={P} etats={P.map((p) => p.v).join()} choisi={ouvert} poser={eventail} onOuvrir={ouvrir} />}
      {choisi?.r && <Detail key={choisi.code} p={choisi} chemin={chemin} poser={poser} demande={demande} onConfier={confier} />}
    </div>);
}
