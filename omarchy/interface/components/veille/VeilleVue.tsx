"use client";

/**
 * La vue « Veille » (lot 1, docs/claude/handoff/2026-12-21-veille-orbe/PROMPT.md) : la veille de sécurité en plein écran,
 * comme la vue Graphe. Une grande orbe de particules (orbe.ts) d'où sortent les menaces en faisceaux ; on la fait tourner,
 * on plonge vers une menace pour lire sa fiche. Elle remplace l'orbe de Jarvis : jamais deux orbes 3D à la fois.
 *
 * Le Core est seul maître des données (message « veille_etat ») : la page demande l'état en s'ouvrant (« veille:etat ») et
 * ne renvoie que des gestes (« veille:traiter <id> »). Sans données : orbe calme et « Aucune menace ». Le mode démo, affiché
 * comme tel, montre des menaces fictives sans rien envoyer au Core.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import "./veille.css";
import { changer, compter, etatDemo, simuler } from "./demo";
import { creerOrbeVeille, type Analyseur, type Image, type OrbeVeille } from "./orbe";
import { COULEUR, MOT, sourceDe, type EtatVeille, type Menace } from "./types";

const post = (m: string) => (window as any).webkit?.messageHandlers?.jarvis?.postMessage(m);
const nf = new Intl.NumberFormat("fr-FR");
const HAUT = 118, BAS = 96;   // la barre du HUD en haut, nos boutons en bas : les étiquettes restent entre les deux

/** Les étiquettes suivent les têtes des faisceaux, sans se chevaucher ; le trait relie la menace choisie à sa fiche. */
function dessiner(img: Image, choisie: string | null, noms: Map<string, HTMLButtonElement>, trait: SVGPathElement | null,
  fiche: HTMLElement | null, scene: HTMLElement | null) {
  const pris: [number, number][] = [], etroit = img.L < 861;
  const tri = [...img.projections].sort((a, b) => Number(b.id === choisie) - Number(a.id === choisie) || b.z - a.z);
  for (const pr of tri) {
    const b = noms.get(pr.id);
    if (!b) continue;
    const lx = pr.x > img.L - 170 ? pr.x - 160 : pr.x + 12;
    const libre = !pris.some(([a, c]) => Math.abs(a - lx) < 165 && Math.abs(c - pr.y) < 38) && pr.y > HAUT && pr.y < img.H - (etroit ? 200 : BAS) && lx > 0;
    const ok = pr.id !== choisie && pr.z > 0.15 && libre && img.t > pr.ne + 0.5 && !(choisie && (etroit || pr.x > img.L * 0.5));
    if (ok || pr.id === choisie) pris.push([lx, pr.y]);
    b.style.opacity = ok ? "1" : "0";
    b.style.pointerEvents = ok ? "auto" : "none";
    b.tabIndex = ok ? 0 : -1;
    b.style.transform = `translate(${lx.toFixed(1)}px,${(pr.y - 22).toFixed(1)}px)`;
  }
  if (!trait) return;
  const s = img.choisie;
  if (!s || img.plonge <= 0.6 || !fiche || !scene) { trait.style.opacity = "0"; return; }
  const o = scene.getBoundingClientRect(), r = fiche.getBoundingClientRect();
  const fx = etroit ? Math.min(Math.max(s.x, r.left - o.left + 20), r.right - o.left - 20) : r.left - o.left;
  const fy = etroit ? r.top - o.top : r.top - o.top + 34;
  trait.setAttribute("d", etroit ? `M${s.x} ${s.y + 14}V${fy}` : `M${s.x + 16} ${s.y}H${(s.x + fx) / 2}V${fy}H${fx}`);
  trait.style.opacity = String(Math.min(1, (img.plonge - 0.6) * 4));
}

type Refs = {
  toile: React.RefObject<HTMLCanvasElement | null>; scene: React.RefObject<HTMLElement | null>; fiche: React.RefObject<HTMLElement | null>;
  trait: React.RefObject<SVGPathElement | null>; noms: React.RefObject<Map<string, HTMLButtonElement>>; aViser: React.RefObject<string | null>;
};

/** L'orbe 3D montée sur la toile et tenue à jour (menaces, choix, voix). Contexte WebGL perdu : une toile neuve. */
function useOrbe(menaces: Menace[], choisie: string | null, analyser: Analyseur | null, etatJarvis: string, setChoisie: (id: string | null) => void, r: Refs) {
  const [montage, setMontage] = useState(0), [panne, setPanne] = useState(false);
  const orbe = useRef<OrbeVeille | null>(null), etatRef = useRef({ menaces, choisie, analyser, etatJarvis });
  etatRef.current = { menaces, choisie, analyser, etatJarvis };
  useEffect(() => {
    if (!r.toile.current) return;
    let o: OrbeVeille;
    try {
      o = creerOrbeVeille(r.toile.current, {
        image: (img) => dessiner(img, etatRef.current.choisie, r.noms.current, r.trait.current, r.fiche.current, r.scene.current),
        vide: () => setChoisie(null),
        perdu: () => { setTimeout(() => setMontage((n) => n + 1), 500); },
      });
    } catch (e) { console.warn("[veille] la 3D n'a pas pu démarrer", e); setPanne(true); return; }
    const { menaces: ms, choisie: ch, analyser: an, etatJarvis: ej } = etatRef.current;
    o.poser(ms); o.choisir(ch); o.voix(an); o.etat(ej);
    orbe.current = o;
    return () => { o.detruire(); orbe.current = null; };
  }, [montage]);   // eslint-disable-line react-hooks/exhaustive-deps
  // Les menaces changent : les faisceaux se reconstruisent ; une menace qui vient d'arriver lance son onde.
  const cle = menaces.map((x) => `${x.id}:${x.etat}:${x.signaux.length}`).join(" ");
  useEffect(() => {
    const o = orbe.current;
    if (!o) return;
    o.poser(etatRef.current.menaces);
    if (r.aViser.current) { o.onde(r.aViser.current, 1); o.viser(r.aViser.current); r.aViser.current = null; }
  }, [cle]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { orbe.current?.choisir(choisie); }, [choisie]);
  useEffect(() => { orbe.current?.voix(analyser); }, [analyser]);
  useEffect(() => { orbe.current?.etat(etatJarvis); }, [etatJarvis]);
  return { orbe, montage, panne };
}

/** Le bouton du mode démo ne se montre que pour les essais (`?demo` ou `?ws` dans l'adresse) : chez soi, il se confondait avec les vraies alertes. */
const DEMO = typeof window !== "undefined" && /[?&](demo|ws)\b/.test(window.location.search);

/** Le mode démo : ses données fictives, les signaux lus qui montent, la simulation d'une menace. Rien ne part au Core. */
function useDemo(setChoisie: React.Dispatch<React.SetStateAction<string | null>>, aViser: React.RefObject<string | null>) {
  const [demo, setDemo] = useState<EtatVeille | null>(null), [simulation, setSimulation] = useState(false);
  useEffect(() => {
    if (!demo) return;
    const t = setInterval(() => setDemo((d) => d && compter({ ...d, compteurs: { ...d.compteurs, lus: d.compteurs.lus + 1 + Math.floor(Math.random() * 4) } })), 1200);
    return () => clearInterval(t);
  }, [demo !== null]);   // eslint-disable-line react-hooks/exhaustive-deps
  const lancer = useCallback(() => {
    if (!demo) return;
    setChoisie(null);
    const { etat: e, nouvelle } = simuler(demo);
    aViser.current = nouvelle.id;
    setDemo(e);
    setSimulation(true);
    setTimeout(() => {   // l'agent a relié les signaux, Claude tranche
      setDemo((d) => d && changer(d, nouvelle.id, "confirmee", "Claude", "menace confirmée"));
      setSimulation(false);
      setChoisie((c) => c ?? nouvelle.id);
    }, 2600);
  }, [demo, setChoisie, aViser]);
  const traiter = (x: Menace) => setDemo((d) => d && changer(d, x.id, "traitee", "Jarvis", `${x.titre.toLowerCase()} : traitée`));
  const basculer = () => { setChoisie(null); setDemo((d) => (d ? null : etatDemo())); };
  return { demo, simulation, lancer, traiter, basculer };
}

/** Le titre, le bandeau du mode démo, les quatre compteurs et le journal des agents. */
function Tableau({ vu, demo, recu }: { vu: EtatVeille | null; demo: boolean; recu: EtatVeille | null }) {
  const c = vu?.compteurs, chiffre = (n: number | undefined) => (c ? nf.format(n || 0) : "—");
  const sous = demo ? "Données de démonstration" : !recu ? "En attente des données du Core" : recu.refus || "Données réelles";
  return <>
    <div className="ve-tete"><h1>Veille</h1><p>{sous}</p></div>
    {demo && <div className="ve-demo" role="status">MODE DÉMO · DONNÉES FICTIVES</div>}
    <dl className="ve-chiffres">
      <div><dt>Signaux lus aujourd&apos;hui</dt><dd>{chiffre(c?.lus)}</dd></div>
      <div><dt>Écartés comme bruit</dt><dd style={{ color: "var(--ve-doux)" }}>{chiffre(c?.ecartes)}</dd></div>
      <div><dt>Reliés à une menace</dt><dd style={{ color: "var(--ve-orange)" }}>{chiffre(c?.relies)}</dd></div>
      <div><dt>Menaces à traiter</dt><dd style={{ color: "var(--ve-rouge)" }}>{chiffre(c?.ouvertes)}</dd></div>
    </dl>
    {!!vu?.journal.length && <ul className="ve-journal" aria-label="Activité des agents">
      {vu.journal.slice(0, 6).map((l, i) => <li key={i} style={{ opacity: 1 - i * 0.14 }}><b>{l.qui}</b> {l.quoi}</li>)}</ul>}
  </>;
}

function Fiche({ m, cadre, plusieurs, traiter, suivante }: { m: Menace; cadre: React.RefObject<HTMLElement | null>; plusieurs: boolean;
  traiter: () => void; suivante: () => void }) {
  return (
    <section ref={cadre} className="ve-fiche" aria-live="polite" style={{ ["--c" as string]: COULEUR[m.etat] }}>
      <p className="ve-etat">{MOT[m.etat]}</p><h2>{m.titre}</h2><p>{m.resume}</p>
      <dl><dt>Source</dt><dd>{sourceDe(m)}</dd><dt>Cible</dt><dd>{m.cible || "—"}</dd>
        <dt>Signaux reliés</dt><dd>{m.signaux.length}</dd><dt>Confiance</dt><dd>{m.confiance} %</dd></dl>
      <div className="ve-actes">
        {m.etat !== "traitee" && <button className="ve-traiter" onClick={traiter}>Marquer traitée</button>}
        {plusieurs && <button onClick={suivante}>Suivante</button>}</div>
    </section>);
}

export default function VeilleVue({ etat, analyser, etatJarvis }: { etat: EtatVeille | null; analyser: Analyseur | null; etatJarvis: string }) {
  const [choisie, setChoisie] = useState<string | null>(null);
  const r: Refs = { toile: useRef(null), scene: useRef(null), fiche: useRef(null), trait: useRef(null), noms: useRef(new Map()), aViser: useRef(null) };
  const d = useDemo(setChoisie, r.aViser);
  const vu = d.demo ?? etat;
  const menaces = useMemo(() => (vu?.menaces || []).filter((x) => x.etat !== "ecartee"), [vu]);
  const m = menaces.find((x) => x.id === choisie);
  const { orbe, montage, panne } = useOrbe(menaces, choisie, analyser, etatJarvis, setChoisie, r);
  useEffect(() => { if (choisie && !m) setChoisie(null); }, [choisie, m]);

  // Un signal a pu arriver : la vue ouverte redemande son état chaque minute (comme le graphe).
  useEffect(() => {
    post("veille:etat");
    const t = setInterval(() => { if (!document.hidden) post("veille:etat"); }, 60_000);
    return () => clearInterval(t);
  }, []);
  useEffect(() => {
    if (!choisie) return;
    const echap = (e: KeyboardEvent) => { if (e.key === "Escape" && !(e.target as HTMLElement).closest?.("input,textarea")) setChoisie(null); };
    window.addEventListener("keydown", echap);
    return () => window.removeEventListener("keydown", echap);
  }, [choisie]);

  const urgente = () => (menaces.find((x) => x.etat === "confirmee") || menaces[0])?.id ?? null;
  const suivante = () => { const i = menaces.findIndex((x) => x.id === choisie); setChoisie(menaces[(i + 1) % menaces.length]?.id ?? null); };
  const traiter = (x: Menace) => { if (!d.demo) return post(`veille:traiter ${x.id}`); d.traiter(x); orbe.current?.onde(x.id); };   // le Core décide

  return (
    <section ref={r.scene} className={`ve-vue${m ? " ve-plonge" : ""}`} data-vue-veille="" data-demo={d.demo ? "" : undefined}>
      {!panne && <canvas key={montage} ref={r.toile} className="ve-toile" aria-label="Orbe de veille : chaque faisceau est une menace" />}
      <svg className="ve-fil" aria-hidden="true"><path ref={r.trait} fill="none" strokeWidth={1.5} stroke={m ? COULEUR[m.etat] : "none"} /></svg>
      <div>{menaces.map((x) => (
        <button key={x.id} className="ve-nom" data-menace={x.id} style={{ ["--c" as string]: COULEUR[x.etat], opacity: 0 }} tabIndex={-1}
          ref={(b) => { if (b) r.noms.current.set(x.id, b); else r.noms.current.delete(x.id); }} onClick={() => setChoisie(x.id)}>
          {x.titre}<small>{x.etat === "traitee" ? "traitée" : `${x.confiance} %`}</small></button>))}</div>
      <Tableau vu={vu} demo={!!d.demo} recu={etat} />
      {!menaces.length && <div className="ve-rien" role="status">{!vu ? "En attente du Core" : etat?.refus && !d.demo ? "Veille fermée" : "Aucune menace"}</div>}
      {panne && <p className="ve-panne">La 3D n&apos;a pas pu démarrer dans ce navigateur.</p>}
      {m && <Fiche m={m} cadre={r.fiche} plusieurs={menaces.length > 1} traiter={() => traiter(m)} suivante={suivante} />}
      <div className="ve-barre">
        {!!menaces.length && <button onClick={() => setChoisie(m ? null : urgente())}>{m ? "VUE D'ENSEMBLE" : "PLONGER"}</button>}
        {d.demo && <button className="ve-simuler" disabled={d.simulation} onClick={d.lancer}>SIMULER UNE MENACE</button>}
        {DEMO && <button onClick={d.basculer} aria-pressed={!!d.demo}>{d.demo ? "QUITTER LA DÉMO" : "MODE DÉMO"}</button>}
      </div>
    </section>
  );
}
