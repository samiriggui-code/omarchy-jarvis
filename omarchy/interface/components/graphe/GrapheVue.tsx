"use client";

/**
 * La vue « Graphe » : la carte mentale de Jarvis en plein écran (13/12). Elle prend la place de l'orbe, comme le cockpit
 * Maison. Le Core est seul maître des cartes et des liens : la page demande l'état en s'ouvrant (« graphe:etat »), affiche
 * ce qu'il envoie, et ne lui renvoie que des gestes (carte déplacée, rangée, ouverte, retirée). Replier un groupe, filtrer
 * un type ou s'approcher d'une carte et de ses voisines ne regarde que la page : rien n'est enregistré.
 * Les espaces de travail s'y ajoutent sans passer par le Core : ils viennent de la surcouche (espaces.ts).
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Background, getViewportForBounds, ReactFlow, ReactFlowProvider, useNodesState, useReactFlow, type Viewport } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import "./graphe.css";
import { GENRES, TYPES, genre, hauteur, largeur, ouverture, type NoeudCarte } from "./cartes";
import { Enregistrer } from "./Enregistrer";
import { Illustrations, type Illustration } from "./Illustrations";
import { avecEspaces, avecVeille, estLocale, post, rappeler, useEspaces } from "./espaces";
import { LIENS, type LienGraphe } from "./LienNoeud";
import { compter, groupe, ranger, voisines } from "./placement";
import type { EtatGraphe } from "./types";

const MONO = "ui-monospace, monospace";
const CADRE = { padding: { top: "190px", bottom: "150px", left: "60px", right: "60px" }, maxZoom: 1.1, duration: 500 } as const;   // l'en-tête et la petite orbe
const PRES = { padding: { top: "190px", bottom: "150px", left: "80px", right: "450px" }, maxZoom: 1.25, duration: 500 } as const;   // à droite, le détail
const bouton = { padding: "7px 14px", borderRadius: 18, cursor: "pointer", fontFamily: MONO, fontSize: 11, letterSpacing: ".14em",
  color: "#e6f3fa", background: "rgba(6,10,22,.75)", borderWidth: 1, borderStyle: "solid", borderColor: "rgba(255,255,255,.25)" } as const;
const bascule = (s: Set<string>, v: string) => { const n = new Set(s); if (!n.delete(v)) n.add(v); return n; };

type Proprietes = { etat: EtatGraphe | null; orbe: React.ReactNode; onJarvis: () => void; illustration: Illustration | null;
  veille: number | null; onVeille: () => void };   // veille : les menaces à traiter (null : pas encore de données)

function Vue({ etat: recu, orbe, onJarvis, illustration, veille, onVeille }: Proprietes) {
  const [noeuds, setNoeuds, onNoeuds] = useNodesState<NoeudCarte>([]);
  const [chemin, setChemin] = useState<string[]>([]);               // les cartes ouvertes l'une depuis l'autre ; la dernière est la choisie
  const choisie = chemin.length ? chemin[chemin.length - 1] : null;
  const [plies, setPlies] = useState<Set<string>>(new Set());
  const [eteints, setEteints] = useState<Set<string>>(new Set());   // les types filtrés
  const [sur, setSur] = useState(false);                            // « retirer » demande un second clic
  const [pose, setPose] = useState(0);                              // de nouvelles cartes sont posées : le gros plan se recalcule
  const { espaces, ouvert, setOuvert, message, places, placer } = useEspaces();
  const connues = useRef<Set<string> | null>(null), recadrer = useRef(false);
  const { fitView, getNodesBounds, getViewport, setViewport } = useReactFlow();
  const cadre = useRef<HTMLDivElement>(null);
  const recul = useRef<Viewport | null>(null), proche = useRef(false);   // la vue d'ensemble à retrouver ; une carte est-elle ouverte ?
  const choisir = useCallback((id: string) => {
    if (id.startsWith("espace:")) setOuvert(id);
    if (!proche.current) recul.current = getViewport();
    proche.current = true;
    setChemin((c) => (c[c.length - 1] === id ? c : [...c, id]));
  }, [getViewport, setOuvert]);
  const toutVoir = useCallback(() => {
    if (!proche.current) return;
    proche.current = false;
    setChemin([]);
    if (recul.current) setViewport(recul.current, { duration: 500 }); else fitView(CADRE);
  }, [fitView, setViewport]);
  // Le même état, reçu une fois de plus, ne dérange ni le rangement ni le zoom.
  const cle = JSON.stringify(recu);
  const etat = useMemo(() => avecVeille(avecEspaces(recu, espaces, ouvert, places), veille, places), [cle, espaces, ouvert, places, veille]);   // eslint-disable-line react-hooks/exhaustive-deps
  const plier = useCallback((id: string) => (id.startsWith("espace:") ? setOuvert((o) => (o === id ? null : id)) : setPlies((p) => bascule(p, id))), [setOuvert]);

  // Un mail ou un appel a pu entrer dans le graphe : la vue ouverte redemande son état chaque minute.
  useEffect(() => {
    const demander = () => { post("graphe:etat"); post("espace:liste"); };
    demander();
    const t = setInterval(() => { if (!document.hidden) demander(); }, 60_000);
    return () => clearInterval(t);
  }, []);

  // Ce qui se montre : ni les types filtrés, ni ce qu'un groupe replié garde pour lui.
  const { vu, groupes, comptes } = useMemo(() => {
    if (!etat) return { vu: null, groupes: {} as Record<string, string[]>, comptes: {} };
    const gr: Record<string, string[]> = {};
    for (const n of etat.noeuds) { const g = groupe(etat, n.id); if (g.length > 1 && !estLocale(n.id)) gr[n.id] = g; }
    // Un espace replié garde ses applis pour lui : elles ne sont même pas dans l'état.
    for (const e of espaces) if (e.applis.length) gr[`espace:${e.id}`] = e.applis.map((_, i) => `appli:${e.id}:${i}`);
    const caches = new Set([...plies].flatMap((id) => gr[id] || []));
    const montres = etat.noeuds.filter((n) => !caches.has(n.id) && !eteints.has(n.type === "appli" ? "espace" : n.type)), ids = new Set(montres.map((n) => n.id));
    return { vu: { ...etat, noeuds: montres, liens: etat.liens.filter((l) => ids.has(l.de) && ids.has(l.vers)) }, groupes: gr, comptes: compter(etat) };
  }, [etat, plies, eteints, espaces]);

  useEffect(() => {
    if (!vu) return;
    let vivant = true;
    ranger(vu, comptes).then((rangees) => {
      if (!vivant) return;
      const avant = connues.current;
      setNoeuds(vu.noeuds.map((c) => ({ id: c.id, type: "carte", position: rangees[c.id] || { x: 0, y: 0 },
        initialWidth: largeur(c), initialHeight: hauteur(c, comptes[c.id]), draggable: c.type !== "appli",
        data: { carte: c, comptes: comptes[c.id] || {}, neuve: !avant?.has(c.id), repliable: !!groupes[c.id], caches: (c.type === "espace" ? c.id !== ouvert : plies.has(c.id)) ? (groupes[c.id] || []).length : 0, plier } })));
      const bouge = recadrer.current || avant?.size !== vu.noeuds.length || vu.noeuds.some((c) => !avant.has(c.id));
      recadrer.current = false;
      connues.current = new Set(vu.noeuds.map((c) => c.id));
      if (!bouge) return;
      setPose((n) => n + 1);
      recul.current = null;   // l'ensemble a changé : en revenir, c'est le recadrer
      setTimeout(() => { if (vivant && !proche.current) fitView(CADRE); }, 60);
    }).catch((e) => console.error("graphe : rangement impossible", e));
    return () => { vivant = false; };
  }, [vu, groupes, comptes, plies, ouvert, plier, setNoeuds, fitView]);

  useEffect(() => setSur(false), [choisie]);
  const carte = vu?.noeuds.find((n) => n.id === choisie), g = carte && genre(carte.type);
  const proches = useMemo(() => (vu && carte ? voisines(vu, carte.id) : null), [vu, carte]);
  const eclairees = useMemo(() => proches && carte && new Set([carte.id, ...proches.map((p) => p.carte.id)]), [proches, carte]);
  // Une carte choisie : la vue s'approche d'elle et de ses voisines. Retirée ou filtrée : retour à l'ensemble.
  const visees = eclairees ? [...eclairees].sort().join(" ") : "";
  useEffect(() => {
    if (!visees || !cadre.current) return;   // calculée ici : fitView attend son tour et passerait après un retour rapide
    const { clientWidth: l, clientHeight: h } = cadre.current;
    setViewport(getViewportForBounds(getNodesBounds(visees.split(" ")), l, h, 0.15, PRES.maxZoom, PRES.padding), { duration: PRES.duration });
  }, [choisie, visees, pose, getNodesBounds, setViewport]);
  useEffect(() => { if (choisie && vu && !carte) toutVoir(); }, [choisie, vu, carte, toutVoir]);
  const reculer = useCallback(() => { if (chemin.length > 1) setChemin((c) => c.slice(0, -1)); else toutVoir(); }, [chemin, toutVoir]);
  useEffect(() => {
    if (!choisie) return;
    const echap = (e: KeyboardEvent) => { if (e.key === "Escape" && !(e.target as HTMLElement).closest?.("input,textarea")) reculer(); };
    window.addEventListener("keydown", echap);
    return () => window.removeEventListener("keydown", echap);
  }, [choisie, reculer]);
  const affiches = useMemo(() => noeuds.map((n) => ({ ...n, className: !eclairees ? "" : n.id === choisie ? "gr-choisie" : eclairees.has(n.id) ? "" : "gr-loin" })), [noeuds, eclairees, choisie]);
  const liens = useMemo<LienGraphe[]>(() => {
    const partent = new Map<string, number>(), arrivent = new Map<string, number>();
    for (const l of vu?.liens || []) { partent.set(l.de, (partent.get(l.de) || 0) + 1); arrivent.set(l.vers, (arrivent.get(l.vers) || 0) + 1); }
    const rang = new Map([...partent.keys()].map((id, i) => [id, i]));
    return (vu?.liens || []).map((l) => ({ id: `${l.de}>${l.vers}`, type: "lien", source: l.de, target: l.vers, label: l.relation || undefined,
      data: { couleur: genre(l.de.split(":")[0]).couleur, decale: ((rang.get(l.de)! % 5) - 2) * 11,
        pres: arrivent.get(l.vers) === 1 ? "cible" : partent.get(l.de) === 1 ? "source" : "milieu",
        etat: !carte ? "" : l.de === carte.id || l.vers === carte.id ? "vif" : "loin" } }));
  }, [vu, carte]);
  const presents = Object.keys(GENRES).filter((t) => t !== "appli" && etat?.noeuds.some((n) => n.type === t));
  const vide = etat && !etat.noeuds.some((n) => n.type !== "veille"), action = carte && ouverture(carte);   // la carte Veille seule : graphe vide

  return (
    <div ref={cadre} className={`gr-vue${(vu?.noeuds.length || 0) <= 40 ? " gr-flou" : ""}`} data-vue-graphe="" style={{ position: "absolute", inset: 0, zIndex: 4 }}>
      <ReactFlow<NoeudCarte, LienGraphe> nodes={affiches} edges={liens} nodeTypes={TYPES} edgeTypes={LIENS} onNodesChange={onNoeuds} style={{ background: "transparent", colorScheme: "dark" }}
        onNodeClick={(_e, n) => choisir(n.id)} onPaneClick={toutVoir}
        onNodeDragStop={(_e, n) => (estLocale(n.id) ? placer(n.id, n.position.x, n.position.y) : post(`graphe:placer ${n.id} ${n.position.x.toFixed(1)} ${n.position.y.toFixed(1)}`))}
        nodesConnectable={false} elevateNodesOnSelect={false} elevateEdgesOnSelect={false} deleteKeyCode={null} minZoom={0.15} maxZoom={1.8} proOptions={{ hideAttribution: true }}>
        <Background gap={30} size={1} color="rgba(125,211,252,.13)" />
      </ReactFlow>

      <div style={{ position: "absolute", left: 40, bottom: 34, display: "flex", alignItems: "center", gap: 10, fontFamily: MONO, fontSize: 11, letterSpacing: ".14em", color: "rgba(230,243,250,.84)" }}>
        {!!etat?.noeuds.length && <>{choisie && <button data-recul="" style={{ ...bouton, borderColor: "rgba(125,211,252,.6)" }} onClick={reculer}>ZOOM ARRIÈRE</button>}
          <button style={bouton} onClick={() => { recadrer.current = true; toutVoir(); placer(null); post("graphe:ranger"); }}>RANGER</button>
          <button style={bouton} onClick={() => { recul.current = null; if (proche.current) toutVoir(); else fitView(CADRE); }}>TOUT VOIR</button>
          <span>{recu && recu.total > recu.noeuds.length ? `${recu.noeuds.length} / ${recu.total}` : etat.total} CARTES</span></>}
        {etat && !etat.refus && <Enregistrer espaces={espaces} style={bouton} />}
        {message && <span role="status" style={{ color: "#c9d1ff" }}>{message}</span>}
      </div>
      {presents.length > 1 && <div style={{ position: "absolute", right: 40, bottom: 34, display: "flex", gap: 8 }}>
        {presents.map((t) => { const { Icone, nom, couleur } = GENRES[t], eteint = eteints.has(t); return (
          <button key={t} data-filtre={t} aria-pressed={!eteint} aria-label={nom} title={nom} onClick={() => setEteints((e) => bascule(e, t))}
            style={{ ...bouton, display: "grid", placeItems: "center", width: 34, height: 34, padding: 0, borderRadius: 11, color: couleur, borderColor: eteint ? "rgba(255,255,255,.14)" : `${couleur}88`, opacity: eteint ? 0.35 : 1 }}>
            <Icone size={15} /></button>); })}
      </div>}
      {(vide || !etat) && <div style={{ position: "absolute", inset: 0, display: "grid", placeItems: "center", pointerEvents: "none" }}>
        <div style={{ textAlign: "center", color: "rgba(230,243,250,.84)", fontFamily: "system-ui, sans-serif", fontSize: 15, lineHeight: 1.7 }}>
          {!etat ? "Lecture du graphe…" : etat.refus || <>Le graphe est vide.<br />Demandez : « fais le graphe de mes cinq derniers mails ».</>}</div></div>}

      {carte && g && (
        <aside data-detail="" style={{ position: "absolute", top: 160, right: 40, width: 360, maxHeight: "60vh", overflowY: "auto", padding: "16px 18px", borderRadius: 14, color: "#e6f3fa",
          fontFamily: "system-ui, sans-serif", background: "rgba(6,10,22,.86)", border: `1px solid ${g.couleur}66`, boxShadow: `0 0 44px ${g.couleur}26, 0 18px 50px rgba(0,0,0,.55)`, backdropFilter: "blur(14px) saturate(160%)" }}>
          <div style={{ display: "flex", alignItems: "center", fontFamily: MONO, fontSize: 10.5, letterSpacing: ".16em", color: g.couleur }}>{g.nom}
            <button aria-label="Fermer" onClick={toutVoir} style={{ ...bouton, marginLeft: "auto", padding: "3px 9px" }}>✕</button></div>
          <div style={{ marginTop: 8, fontSize: 17, fontWeight: 600, lineHeight: 1.35 }}>{carte.titre}</div>
          <div style={{ marginTop: 4, fontSize: 12.5, color: "rgba(230,243,250,.84)" }}>{[carte.sous_titre, carte.quand].filter(Boolean).join(" · ")}</div>
          {carte.resume && <p style={{ margin: "12px 0 0", fontSize: 13.5, lineHeight: 1.55 }}>{carte.resume}</p>}
          {!!proches?.length && <div style={{ marginTop: 14, display: "grid", gap: 6 }}>
            {proches.map(({ carte: v, relation }) => { const { Icone, couleur } = genre(v.type); return (
              <button key={v.id} className="gr-voisine" data-voisine={v.id} onClick={() => choisir(v.id)}>
                <Icone size={14} color={couleur} /><span>{v.titre}</span><em>{relation}</em></button>); })}</div>}
          <div style={{ display: "flex", gap: 8, marginTop: 14 }}>
            {action && <button style={{ ...bouton, borderColor: g.couleur }} onClick={() => (carte.type === "veille" ? onVeille() : post(`graphe:ouvrir ${carte.id}`))}>{action}</button>}
            {carte.type === "espace" && <button data-rappeler="" style={{ ...bouton, borderColor: g.couleur }} onClick={() => rappeler(carte.id)}>RAPPELER</button>}
            {carte.type !== "appli" && carte.type !== "veille" && <button style={{ ...bouton, marginLeft: "auto", color: sur ? "#ff8f8f" : "rgba(230,243,250,.6)", borderColor: sur ? "#ff8f8f" : bouton.borderColor }}
              onClick={() => { if (!sur) return setSur(true); post(carte.type === "espace" ? `espace:supprimer:${carte.id.slice("espace:".length)}` : `graphe:retirer ${carte.id}`); toutVoir(); }}>{sur ? "CONFIRMER" : "RETIRER"}</button>}</div>
        </aside>
      )}

      {!recu?.refus && <Illustrations illustration={illustration} bouton={bouton} />}

      <div role="button" aria-label="Revenir à Jarvis" title="Revenir à Jarvis" onClick={onJarvis}
        style={{ position: "absolute", left: "50%", bottom: 30, width: 86, height: 86, transform: "translateX(-50%)", cursor: "pointer" }}>
        <div style={{ position: "absolute", inset: 0, pointerEvents: "none" }}>{orbe}</div></div>
    </div>
  );
}

export default function GrapheVue(p: Omit<Proprietes, "illustration" | "veille" | "onVeille"> & { illustration?: Illustration | null; veille?: number | null; onVeille?: () => void }) {
  return <ReactFlowProvider><Vue {...p} illustration={p.illustration ?? null} veille={p.veille ?? null} onVeille={p.onVeille ?? (() => {})} /></ReactFlowProvider>;
}
