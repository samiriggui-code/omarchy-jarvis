"use client";

/**
 * La vue « Graphe » : la carte mentale de Jarvis en plein écran (13/12). Elle prend la place de l'orbe, comme le cockpit
 * Maison. Le Core est seul maître des cartes et des liens : la page demande l'état en s'ouvrant (« graphe:etat »), affiche
 * ce qu'il envoie, et ne lui renvoie que des gestes (carte déplacée, rangée, ouverte, retirée). Replier un groupe, filtrer
 * un type ou éclairer les voisines ne regarde que la page : rien n'est enregistré.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Background, MarkerType, ReactFlow, ReactFlowProvider, useNodesState, useReactFlow, type Edge } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import "./graphe.css";
import { GENRES, TYPES, genre, ouverture, type NoeudCarte } from "./cartes";
import { groupe, ranger, voisines } from "./placement";
import type { EtatGraphe } from "./types";

const MONO = "ui-monospace, monospace";
const post = (m: string) => (window as any).webkit?.messageHandlers?.jarvis?.postMessage(m);
const CADRE = { padding: { top: "190px", bottom: "150px", left: "60px", right: "60px" }, maxZoom: 1.1, duration: 500 } as const;   // l'en-tête et la petite orbe
const bouton = { padding: "7px 14px", borderRadius: 18, cursor: "pointer", fontFamily: MONO, fontSize: 11, letterSpacing: ".14em",
  color: "#e6f3fa", background: "rgba(6,10,22,.75)", borderWidth: 1, borderStyle: "solid", borderColor: "rgba(255,255,255,.25)" } as const;
const bascule = (s: Set<string>, v: string) => { const n = new Set(s); if (!n.delete(v)) n.add(v); return n; };

function Vue({ etat: recu, orbe, onJarvis }: { etat: EtatGraphe | null; orbe: React.ReactNode; onJarvis: () => void }) {
  const [noeuds, setNoeuds, onNoeuds] = useNodesState<NoeudCarte>([]);
  const [choisie, setChoisie] = useState<string | null>(null);
  const [plies, setPlies] = useState<Set<string>>(new Set());
  const [eteints, setEteints] = useState<Set<string>>(new Set());   // les types filtrés
  const [sur, setSur] = useState(false);                            // « retirer » demande un second clic
  const connues = useRef<Set<string> | null>(null), recadrer = useRef(false);
  const { fitView } = useReactFlow();
  // Le même état, reçu une fois de plus, ne dérange ni le rangement ni le zoom.
  const cle = JSON.stringify(recu);
  const etat = useMemo(() => recu, [cle]);   // eslint-disable-line react-hooks/exhaustive-deps
  const plier = useCallback((id: string) => setPlies((p) => bascule(p, id)), []);

  // Un mail ou un appel a pu entrer dans le graphe : la vue ouverte redemande son état chaque minute.
  useEffect(() => {
    post("graphe:etat");
    const t = setInterval(() => { if (!document.hidden) post("graphe:etat"); }, 60_000);
    return () => clearInterval(t);
  }, []);

  // Ce qui se montre : ni les types filtrés, ni ce qu'un groupe replié garde pour lui.
  const { vu, groupes } = useMemo(() => {
    if (!etat) return { vu: null, groupes: {} as Record<string, string[]> };
    const gr: Record<string, string[]> = {};
    for (const n of etat.noeuds) { const g = groupe(etat, n.id); if (g.length > 1) gr[n.id] = g; }
    const caches = new Set([...plies].flatMap((id) => gr[id] || []));
    const montres = etat.noeuds.filter((n) => !caches.has(n.id) && !eteints.has(n.type)), ids = new Set(montres.map((n) => n.id));
    return { vu: { ...etat, noeuds: montres, liens: etat.liens.filter((l) => ids.has(l.de) && ids.has(l.vers)) }, groupes: gr };
  }, [etat, plies, eteints]);

  useEffect(() => {
    if (!vu) return;
    let vivant = true;
    ranger(vu).then((places) => {
      if (!vivant) return;
      const avant = connues.current;
      setNoeuds(vu.noeuds.map((c) => ({ id: c.id, type: "carte", position: places[c.id] || { x: 0, y: 0 },
        data: { carte: c, neuve: !avant?.has(c.id), repliable: !!groupes[c.id], caches: plies.has(c.id) ? (groupes[c.id] || []).length : 0, plier } })));
      const bouge = recadrer.current || avant?.size !== vu.noeuds.length || vu.noeuds.some((c) => !avant.has(c.id));
      recadrer.current = false;
      connues.current = new Set(vu.noeuds.map((c) => c.id));
      if (bouge) setTimeout(() => { if (vivant) fitView(CADRE); }, 60);
    }).catch((e) => console.error("graphe : rangement impossible", e));
    return () => { vivant = false; };
  }, [vu, groupes, plies, plier, setNoeuds, fitView]);

  useEffect(() => setSur(false), [choisie]);
  const carte = vu?.noeuds.find((n) => n.id === choisie), g = carte && genre(carte.type);
  const proches = useMemo(() => (vu && carte ? voisines(vu, carte.id) : null), [vu, carte]);
  const eclairees = useMemo(() => proches && carte && new Set([carte.id, ...proches.map((p) => p.carte.id)]), [proches, carte]);
  const affiches = useMemo(() => noeuds.map((n) => ({ ...n, className: eclairees && !eclairees.has(n.id) ? "gr-loin" : "" })), [noeuds, eclairees]);
  const liens = useMemo<Edge[]>(() => (vu?.liens || []).map((l) => {
    const couleur = genre(l.de.split(":")[0]).couleur, touche = !carte || l.de === carte.id || l.vers === carte.id;
    return { id: `${l.de}>${l.vers}`, source: l.de, target: l.vers, label: touche ? l.relation || undefined : undefined, labelBgPadding: [7, 4], labelBgBorderRadius: 7,
      style: { stroke: couleur, strokeWidth: carte && touche ? 2.6 : 1.6, opacity: touche ? 0.8 : 0.12 }, markerEnd: { type: MarkerType.ArrowClosed, color: couleur, width: 18, height: 18 } };
  }), [vu, carte]);
  const presents = Object.keys(GENRES).filter((t) => etat?.noeuds.some((n) => n.type === t));
  const vide = etat && !etat.noeuds.length, action = carte && ouverture(carte);

  return (
    <div className={`gr-vue${(vu?.noeuds.length || 0) <= 40 ? " gr-flou" : ""}`} data-vue-graphe="" style={{ position: "absolute", inset: 0, zIndex: 4 }}>
      <ReactFlow<NoeudCarte> nodes={affiches} edges={liens} nodeTypes={TYPES} onNodesChange={onNoeuds} style={{ background: "transparent", colorScheme: "dark" }}
        onNodeClick={(_e, n) => setChoisie(n.id)} onPaneClick={() => setChoisie(null)}
        onNodeDragStop={(_e, n) => post(`graphe:placer ${n.id} ${n.position.x.toFixed(1)} ${n.position.y.toFixed(1)}`)}
        nodesConnectable={false} deleteKeyCode={null} minZoom={0.15} maxZoom={1.8} proOptions={{ hideAttribution: true }}>
        <Background gap={30} size={1} color="rgba(125,211,252,.13)" />
      </ReactFlow>

      <div style={{ position: "absolute", left: 40, bottom: 34, display: "flex", alignItems: "center", gap: 10, fontFamily: MONO, fontSize: 11, letterSpacing: ".14em", color: "rgba(230,243,250,.6)" }}>
        {!!etat?.noeuds.length && <><button style={bouton} onClick={() => { recadrer.current = true; post("graphe:ranger"); }}>RANGER</button>
          <button style={bouton} onClick={() => fitView(CADRE)}>TOUT VOIR</button>
          <span>{etat.total > etat.noeuds.length ? `${etat.noeuds.length} / ${etat.total}` : etat.total} CARTES</span></>}
      </div>
      {presents.length > 1 && <div style={{ position: "absolute", right: 40, bottom: 34, display: "flex", gap: 8 }}>
        {presents.map((t) => { const { Icone, nom, couleur } = GENRES[t], eteint = eteints.has(t); return (
          <button key={t} data-filtre={t} aria-pressed={!eteint} aria-label={nom} title={nom} onClick={() => setEteints((e) => bascule(e, t))}
            style={{ ...bouton, display: "grid", placeItems: "center", width: 34, height: 34, padding: 0, borderRadius: 11, color: couleur, borderColor: eteint ? "rgba(255,255,255,.14)" : `${couleur}88`, opacity: eteint ? 0.35 : 1 }}>
            <Icone size={15} /></button>); })}
      </div>}
      {(vide || !etat) && <div style={{ position: "absolute", inset: 0, display: "grid", placeItems: "center", pointerEvents: "none" }}>
        <div style={{ textAlign: "center", color: "rgba(230,243,250,.75)", fontFamily: "system-ui, sans-serif", fontSize: 15, lineHeight: 1.7 }}>
          {!etat ? "Lecture du graphe…" : etat.refus || <>Le graphe est vide.<br />Demandez : « fais le graphe de mes cinq derniers mails ».</>}</div></div>}

      {carte && g && (
        <aside data-detail="" style={{ position: "absolute", top: 160, right: 40, width: 360, maxHeight: "60vh", overflowY: "auto", padding: "16px 18px", borderRadius: 14, color: "#e6f3fa",
          fontFamily: "system-ui, sans-serif", background: "rgba(6,10,22,.86)", border: `1px solid ${g.couleur}66`, boxShadow: `0 0 44px ${g.couleur}26, 0 18px 50px rgba(0,0,0,.55)`, backdropFilter: "blur(14px) saturate(160%)" }}>
          <div style={{ display: "flex", alignItems: "center", fontFamily: MONO, fontSize: 10.5, letterSpacing: ".16em", color: g.couleur }}>{g.nom}
            <button aria-label="Fermer" onClick={() => setChoisie(null)} style={{ ...bouton, marginLeft: "auto", padding: "3px 9px" }}>✕</button></div>
          <div style={{ marginTop: 8, fontSize: 17, fontWeight: 600, lineHeight: 1.35 }}>{carte.titre}</div>
          <div style={{ marginTop: 4, fontSize: 12.5, color: "rgba(230,243,250,.6)" }}>{[carte.sous_titre, carte.quand].filter(Boolean).join(" · ")}</div>
          {carte.resume && <p style={{ margin: "12px 0 0", fontSize: 13.5, lineHeight: 1.55 }}>{carte.resume}</p>}
          {!!proches?.length && <div style={{ marginTop: 14, display: "grid", gap: 6 }}>
            {proches.map(({ carte: v, relation }) => { const { Icone, couleur } = genre(v.type); return (
              <button key={v.id} className="gr-voisine" data-voisine={v.id} onClick={() => setChoisie(v.id)}>
                <Icone size={14} color={couleur} /><span>{v.titre}</span><em>{relation}</em></button>); })}</div>}
          <div style={{ display: "flex", gap: 8, marginTop: 14 }}>
            {action && <button style={{ ...bouton, borderColor: g.couleur }} onClick={() => post(`graphe:ouvrir ${carte.id}`)}>{action}</button>}
            <button style={{ ...bouton, marginLeft: "auto", color: sur ? "#ff8f8f" : "rgba(230,243,250,.6)", borderColor: sur ? "#ff8f8f" : bouton.borderColor }}
              onClick={() => { if (!sur) return setSur(true); post(`graphe:retirer ${carte.id}`); setChoisie(null); }}>{sur ? "CONFIRMER" : "RETIRER"}</button></div>
        </aside>
      )}

      <div role="button" aria-label="Revenir à Jarvis" title="Revenir à Jarvis" onClick={onJarvis}
        style={{ position: "absolute", left: "50%", bottom: 30, width: 86, height: 86, transform: "translateX(-50%)", cursor: "pointer" }}>
        <div style={{ position: "absolute", inset: 0, pointerEvents: "none" }}>{orbe}</div></div>
    </div>
  );
}

export default function GrapheVue(p: { etat: EtatGraphe | null; orbe: React.ReactNode; onJarvis: () => void }) {
  return <ReactFlowProvider><Vue {...p} /></ReactFlowProvider>;
}
