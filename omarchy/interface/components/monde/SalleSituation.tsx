"use client";

/**
 * La salle de situation (14/10, l'idée d'OSIRIS refaite dans Jarvis) : un globe three.js avec ses couches.
 *   séismes (USGS, M2.5+ sur 24 h)       points rouges, taille selon la magnitude
 *   catastrophes (GDACS, en cours)        anneaux vert / orange / rouge qui pulsent
 *   feux (NASA FIRMS, Europe, 24 h)       points ambre, taille selon la puissance
 *   avions (adsb.lol, 150 km de la maison) points bleus, visibles en zoomant sur la maison
 * Les données viennent UNIQUEMENT du Core (relais GET /monde/situation.json, relu toutes les 30 s ; la première image
 * arrive avec la scène) : la page ne parle à aucun service extérieur. Chaque couche affiche sa source et son heure, ou
 * « injoignable » : rien n'est inventé. Frontières et côtes : Natural Earth 1:110m (public/monde/, voir CREDITS.md).
 */
import { useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { lireRelais } from "@/lib/api";

export const COULEUR_SALLE = "#59ebff";
const ROUGE = "#ff3b4e", AMBRE = "#ffb020", BLEU = "#6b8cff", VERT = "#34d399", ORANGE = "#ff941f";
const NIVEAU: Record<string, string> = { vert: VERT, orange: ORANGE, rouge: ROUGE };

type Etat = { source: string; maj: string | null; perime: boolean; erreur: string | null; total: number };
type Point = { lat: number; lon: number; [k: string]: unknown };
type Couche = Etat & { points: Point[] };
export type Situation = {
  maj: string;
  maison: { lat: number; lon: number; nom: string } | null;
  couches: Record<"seismes" | "catastrophes" | "feux" | "avions", Couche>;
};
type Cle = keyof Situation["couches"];
const COUCHES: { cle: Cle; nom: string; couleur: string }[] = [
  { cle: "seismes", nom: "Séismes", couleur: ROUGE },
  { cle: "catastrophes", nom: "Catastrophes", couleur: ORANGE },
  { cle: "feux", nom: "Feux", couleur: AMBRE },
  { cle: "avions", nom: "Avions", couleur: BLEU },
];

/** Latitude, longitude → point sur la sphère de rayon r (même repère que les frontières). */
function versVec(lat: number, lon: number, r = 1) {
  const phi = (90 - lat) * Math.PI / 180, theta = (lon + 180) * Math.PI / 180;
  return new THREE.Vector3(-r * Math.sin(phi) * Math.cos(theta), r * Math.cos(phi), r * Math.sin(phi) * Math.sin(theta));
}

const heure = (iso: string | null | undefined) => {
  if (!iso) return "?";
  const d = new Date(iso);
  return isNaN(+d) ? String(iso) : d.toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });
};
const etatTexte = (e: Etat | undefined) => !e ? "…" : e.maj === null ? (e.erreur?.startsWith("masqué") || e.erreur?.startsWith("position")
  ? e.erreur : "injoignable") : `${e.source} · ${heure(e.maj)}${e.perime ? " (ancien)" : ""}`;

/** Le fil : ce qui compte, du plus grave au moins grave (rien d'inventé : seulement ce que les couches contiennent). */
function fil(s: Situation | null, visibles: Set<Cle>) {
  if (!s) return [];
  const out: { couleur: string; texte: string; poids: number; lat: number; lon: number }[] = [];
  if (visibles.has("catastrophes")) for (const c of s.couches.catastrophes.points) {
    const n = String(c.niveau);
    if (n !== "vert") out.push({ couleur: NIVEAU[n] || ORANGE, poids: n === "rouge" ? 100 : 60, lat: c.lat, lon: c.lon,
      texte: `${String(c.type)} ${n} · ${String(c.pays || c.titre)}` });
  }
  if (visibles.has("seismes")) for (const q of s.couches.seismes.points) {
    const m = Number(q.mag);
    if (m >= 5) out.push({ couleur: ROUGE, poids: m * 10, lat: q.lat, lon: q.lon,
      texte: `Séisme M${m.toFixed(1)} · ${String(q.lieu)} · ${heure(String(q.heure))}${q.tsunami ? " · tsunami" : ""}` });
  }
  if (visibles.has("avions")) for (const a of s.couches.avions.points) if (a.urgence)
    out.push({ couleur: BLEU, poids: 90, lat: a.lat, lon: a.lon, texte: `Avion ${String(a.vol)} · urgence ${String(a.urgence)}` });
  if (visibles.has("feux")) for (const f of s.couches.feux.points.slice(0, 3)) if (Number(f.mw) >= 100)
    out.push({ couleur: AMBRE, poids: 40, lat: f.lat, lon: f.lon, texte: `Feu de ${Number(f.mw).toFixed(0)} MW · ${f.lat.toFixed(1)}, ${f.lon.toFixed(1)}` });
  return out.sort((a, b) => b.poids - a.poids).slice(0, 8);
}

export default function SalleSituation({ initiale, couches, focus }: {
  initiale?: Situation | null; couches?: string[]; focus?: { lat: number; lon: number; nom: string } | null;
}) {
  const hote = useRef<HTMLDivElement>(null);
  const racine = useRef<HTMLDivElement>(null);
  const [largeur, setLargeur] = useState(0);
  const etroit = largeur > 0 && largeur < 760;
  useEffect(() => {                                       // la largeur réelle décide de la mise en page (large ou étroite)
    const el = racine.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setLargeur(el.clientWidth));
    ro.observe(el); setLargeur(el.clientWidth);
    return () => ro.disconnect();
  }, [etroit]);
  const [sit, setSit] = useState<Situation | null>(initiale || null);
  const [visibles, setVisibles] = useState<Set<Cle>>(() => new Set((couches?.length ? couches : COUCHES.map((c) => c.cle)) as Cle[]));
  const api = useRef<{ maj(s: Situation, v: Set<Cle>): void; viser(lat: number, lon: number, d?: number): void } | null>(null);
  const dernier = useRef<{ sit: Situation | null; visibles: Set<Cle> }>({ sit, visibles });
  dernier.current = { sit, visibles };
  // Contexte WebGL perdu (processus GPU tué ou relancé par Chromium) : le canvas resterait blanc.
  // On reconstruit le rendu entier avec un contexte neuf, 500 ms plus tard.
  const [generation, setGeneration] = useState(0);

  // Relecture toutes les 30 s (le Core garde un cache par source : ce n'est pas un appel extérieur par relecture).
  useEffect(() => {
    let vivant = true;
    const lire = () => lireRelais("/monde/situation.json")
      .then((r) => (r.ok ? r.json() : null)).then((d) => { if (vivant && d?.couches) setSit(d); }).catch(() => {});
    if (!initiale) lire();
    const t = setInterval(lire, 30000);
    return () => { vivant = false; clearInterval(t); };
  }, [initiale]);

  // Le globe : créé une fois, ses couches remplacées à chaque nouvelle donnée.
  useEffect(() => {
    const el = hote.current;
    if (!el) return;
    const jetables: { dispose(): void }[] = [];
    const garde = <T extends { dispose(): void }>(o: T) => (jetables.push(o), o);
    const rendu = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    let rebuild = 0;
    const onContextLost = (event: Event) => {
      event.preventDefault();
      clearTimeout(rebuild);
      rebuild = window.setTimeout(() => setGeneration((g) => g + 1), 500);
    };
    rendu.domElement.addEventListener("webglcontextlost", onContextLost);
    rendu.setPixelRatio(Math.min(2, window.devicePixelRatio || 1));
    el.appendChild(rendu.domElement);
    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(40, 16 / 9, 0.01, 100);
    camera.position.copy(versVec(focus?.lat ?? 30, focus?.lon ?? 10, focus ? 1.9 : 3.2));
    const ctrl = new OrbitControls(camera, rendu.domElement);
    Object.assign(ctrl, { enableDamping: true, dampingFactor: 0.08, enablePan: false, minDistance: 1.08, maxDistance: 6,
      autoRotate: !focus, autoRotateSpeed: 0.35, rotateSpeed: 0.5, zoomSpeed: 0.7 });

    // Globe sombre, halo, méridiens et parallèles.
    scene.add(new THREE.Mesh(garde(new THREE.SphereGeometry(0.995, 64, 48)),
      garde(new THREE.MeshBasicMaterial({ color: 0x06101f }))));
    const halo = new THREE.Mesh(garde(new THREE.SphereGeometry(1.06, 64, 48)), garde(new THREE.ShaderMaterial({
      transparent: true, side: THREE.BackSide, blending: THREE.AdditiveBlending, depthWrite: false,
      vertexShader: "varying vec3 n; void main(){ n = normalize(normalMatrix * normal); gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.0); }",
      fragmentShader: "varying vec3 n; void main(){ float i = pow(0.75 - dot(n, vec3(0.0,0.0,1.0)), 3.0); gl_FragColor = vec4(0.35,0.92,1.0,1.0) * i; }",
    })));
    scene.add(halo);
    const grille: number[] = [];
    for (let lat = -60; lat <= 60; lat += 30) for (let lon = -180; lon < 180; lon += 4) {
      grille.push(...versVec(lat, lon, 1.001).toArray(), ...versVec(lat, lon + 4, 1.001).toArray());
    }
    for (let lon = -180; lon < 180; lon += 30) for (let lat = -88; lat < 88; lat += 4) {
      grille.push(...versVec(lat, lon, 1.001).toArray(), ...versVec(lat + 4, lon, 1.001).toArray());
    }
    const gg = garde(new THREE.BufferGeometry());
    gg.setAttribute("position", new THREE.Float32BufferAttribute(grille, 3));
    scene.add(new THREE.LineSegments(gg, garde(new THREE.LineBasicMaterial({ color: 0x59ebff, transparent: true, opacity: 0.07 }))));

    // Frontières et côtes (fichier local de l'interface).
    let vivant = true;
    fetch("/monde/frontieres-110m.json").then((r) => r.json()).then((d: { lignes: number[][][] }) => {
      if (!vivant) return;
      const pos: number[] = [];
      for (const l of d.lignes) for (let i = 1; i < l.length; i++) {
        pos.push(...versVec(l[i - 1][1], l[i - 1][0], 1.002).toArray(), ...versVec(l[i][1], l[i][0], 1.002).toArray());
      }
      const g = garde(new THREE.BufferGeometry());
      g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
      scene.add(new THREE.LineSegments(g, garde(new THREE.LineBasicMaterial({ color: 0x59ebff, transparent: true, opacity: 0.55 }))));
    }).catch(() => {});

    // Vu de près (zoom sur la maison), le 1:110m ne montre presque plus rien : l'Europe au 1:10m (côtes, pays, régions
    // et départements) est chargée à la première approche et n'apparaît que sous DETAIL_D (14/10).
    const DETAIL_D = 1.7;
    let detail: THREE.Group | null = null, detailDemande = false;
    const chargerDetail = () => {
      detailDemande = true;
      fetch("/monde/europe-10m.json").then((r) => r.json()).then((d: { cotes: number[][][]; pays: number[][][]; regions: number[][][] }) => {
        if (!vivant) return;
        detail = new THREE.Group();
        for (const [lignes, opacite, h] of [[d.regions, 0.28, 1.0021], [d.pays, 0.75, 1.0024], [d.cotes, 0.8, 1.0023]] as [number[][][], number, number][]) {
          const pos: number[] = [];
          for (const l of lignes) for (let i = 1; i < l.length; i++) {
            pos.push(...versVec(l[i - 1][1], l[i - 1][0], h).toArray(), ...versVec(l[i][1], l[i][0], h).toArray());
          }
          const g = garde(new THREE.BufferGeometry());
          g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
          detail.add(new THREE.LineSegments(g, garde(new THREE.LineBasicMaterial({ color: 0x59ebff, transparent: true, opacity: opacite }))));
        }
        detail.visible = camera.position.length() < DETAIL_D;
        scene.add(detail);
      }).catch(() => {});
    };

    // Les couches : un groupe par couche, refait à chaque donnée.
    const groupes = new Map<Cle, THREE.Group>();
    const anneaux: { m: THREE.Mesh; phase: number }[] = [];
    const disque = garde(new THREE.CircleGeometry(1, 20));
    const anneau = garde(new THREE.RingGeometry(0.8, 1, 32));
    const mats = new Map<string, THREE.MeshBasicMaterial>();
    const mat = (c: string, o = 0.9) => {
      const k = `${c}:${o}`;
      if (!mats.has(k)) mats.set(k, garde(new THREE.MeshBasicMaterial({ color: c, transparent: true, opacity: o, side: THREE.DoubleSide,
        depthWrite: false, blending: THREE.AdditiveBlending })));
      return mats.get(k)!;
    };
    const poser = (g: THREE.Group, geo: THREE.BufferGeometry, m: THREE.Material, lat: number, lon: number, taille: number, h = 1.004) => {
      const mesh = new THREE.Mesh(geo, m);
      const p = versVec(lat, lon, h);
      mesh.position.copy(p);
      mesh.lookAt(p.clone().multiplyScalar(2));
      mesh.scale.setScalar(taille);
      g.add(mesh);
      return mesh;
    };
    let maison: THREE.Group | null = null;
    const maj = (s: Situation, v: Set<Cle>) => {
      for (const g of groupes.values()) scene.remove(g);
      groupes.clear(); anneaux.length = 0;
      const c = s.couches;
      const gs = new THREE.Group();
      for (const q of c.seismes.points) poser(gs, disque, mat(ROUGE, 0.75), q.lat, q.lon, 0.004 + 0.0028 * Math.max(0, Number(q.mag) - 2.5));
      const gc = new THREE.Group();
      for (const k of c.catastrophes.points) {
        const coul = NIVEAU[String(k.niveau)] || ORANGE, t = k.niveau === "rouge" ? 0.05 : k.niveau === "orange" ? 0.035 : 0.022;
        anneaux.push({ m: poser(gc, anneau, mat(coul, 0.85), k.lat, k.lon, t, 1.006), phase: Math.random() * 6 });
        poser(gc, disque, mat(coul, 0.9), k.lat, k.lon, t * 0.25, 1.006);
      }
      const gf = new THREE.Group();
      for (const f of c.feux.points) poser(gf, disque, mat(AMBRE, 0.7), f.lat, f.lon, 0.0025 + Math.min(0.008, Number(f.mw || 0) / 20000));
      const ga = new THREE.Group();
      for (const a of c.avions.points) poser(ga, disque, mat(a.urgence ? ROUGE : BLEU, 0.95), a.lat, a.lon, 0.0018, 1.0012 + Math.min(0.004, Number(a.alt || 0) / 3e6));
      for (const [cle, g] of [["seismes", gs], ["catastrophes", gc], ["feux", gf], ["avions", ga]] as [Cle, THREE.Group][]) {
        g.visible = v.has(cle); groupes.set(cle, g); scene.add(g);
      }
      if (maison) scene.remove(maison);
      maison = null;
      if (s.maison) {
        maison = new THREE.Group();
        poser(maison, disque, mat(COULEUR_SALLE, 1), s.maison.lat, s.maison.lon, 0.006, 1.007);
        anneaux.push({ m: poser(maison, anneau, mat(COULEUR_SALLE, 0.6), s.maison.lat, s.maison.lon, 0.03, 1.007), phase: 0 });
        scene.add(maison);
      }
    };
    const viser = (lat: number, lon: number, d = 1.6) => { ctrl.autoRotate = false; camera.position.copy(versVec(lat, lon, d)); };
    api.current = { maj, viser };
    if (dernier.current.sit) maj(dernier.current.sit, dernier.current.visibles);   // globe refait (nouveau centre) : couches remises

    const redim = () => {
      const w = el.clientWidth || 800, h = el.clientHeight || 450;
      rendu.setSize(w, h, false); camera.aspect = w / h; camera.updateProjectionMatrix();
    };
    const ro = new ResizeObserver(redim); ro.observe(el); redim();
    let raf = 0;
    const debut = performance.now();
    const boucle = () => {
      if (!vivant) return;   // démontée : plus aucun rendu (dispose() fait, un rendu de plus réallouait des textures détruites : erreurs WebGL)
      raf = requestAnimationFrame(boucle);
      const t = (performance.now() - debut) / 1000;
      for (const a of anneaux) {
        const k = 1 + 0.35 * Math.sin(t * 2.2 + a.phase);
        a.m.scale.setScalar((a.m.userData.base ??= a.m.scale.x) * k);
      }
      ctrl.update();
      const proche = camera.position.length() < DETAIL_D;
      if (proche && !detailDemande) chargerDetail();
      if (detail) detail.visible = proche;
      rendu.render(scene, camera);
    };
    boucle();
    return () => {
      vivant = false; clearTimeout(rebuild); rendu.domElement.removeEventListener("webglcontextlost", onContextLost); cancelAnimationFrame(raf); ro.disconnect(); ctrl.dispose();
      jetables.forEach((j) => j.dispose()); rendu.dispose(); rendu.domElement.remove(); api.current = null;
    };
  }, [focus, etroit, generation]);   // la mise en page change de zone du globe : on le recrée dedans

  useEffect(() => { if (sit) api.current?.maj(sit, visibles); }, [sit, visibles]);

  const evenements = useMemo(() => fil(sit, visibles), [sit, visibles]);
  const basculer = (c: Cle) => setVisibles((v) => { const n = new Set(v); if (n.has(c)) n.delete(c); else n.add(c); return n; });
  const mono: React.CSSProperties = { fontFamily: "ui-monospace, monospace", letterSpacing: "0.08em" };

  // Large (≥ 760 px) : le globe en fond, couches et fil par-dessus. Étroit (une colonne de l'interface, ~520 px, car
  // la scène ne couvre jamais l'orbe) : globe en haut, couches puis fil en dessous — sinon tout se superposait (14/10).
  const titre = (
    <div style={{ position: "absolute", top: 12, left: 14, fontSize: 10, letterSpacing: "0.3em", color: COULEUR_SALLE }}>
      SALLE DE SITUATION · {sit ? `MAJ ${heure(sit.maj)}` : "CHARGEMENT…"}{focus ? ` · ${focus.nom.toUpperCase()}` : ""}
    </div>
  );
  const boutons = (
    <>
      {COUCHES.map((c) => {
        const e = sit?.couches[c.cle], on = visibles.has(c.cle);
        return (
          <button key={c.cle} onClick={() => basculer(c.cle)} style={{ ...mono, display: "flex", alignItems: "center", gap: 8, cursor: "pointer",
            background: on ? "rgba(6,16,30,.75)" : "rgba(6,16,30,.35)", border: `1px solid ${on ? c.couleur : "#33445588"}`, borderRadius: 4,
            padding: "4px 8px", color: on ? "#e6f6ff" : "#7a8a99", fontSize: 11, textAlign: "left" }}>
            <span style={{ width: 8, height: 8, borderRadius: 4, background: c.couleur, opacity: on ? 1 : 0.3, flex: "none" }} />
            <span style={{ minWidth: etroit ? 0 : 92, flex: etroit ? 1 : undefined }}>{c.nom}</span>
            <span style={{ minWidth: 30, textAlign: "right", color: c.couleur }}>{e ? e.total : "…"}</span>
            {!etroit && <span style={{ fontSize: 9, color: e && e.maj === null ? ROUGE : "#7fa3b8" }}>{etatTexte(e)}</span>}
          </button>
        );
      })}
      {sit?.maison && <button onClick={() => api.current?.viser(sit.maison!.lat, sit.maison!.lon, 1.12)} style={{ ...mono, cursor: "pointer",
        background: "rgba(6,16,30,.6)", border: `1px solid ${COULEUR_SALLE}66`, borderRadius: 4, padding: "4px 8px", color: COULEUR_SALLE, fontSize: 10 }}>
        ◎ ZOOM SUR LA MAISON</button>}
    </>
  );
  const evts = (
    <>
      <div style={{ fontSize: 10, letterSpacing: "0.3em", color: COULEUR_SALLE }}>FIL DES ÉVÈNEMENTS</div>
      {evenements.length === 0 && <div style={{ fontSize: 11, color: "#7fa3b8" }}>{sit ? "Rien de notable dans les couches affichées." : "…"}</div>}
      {evenements.map((e, i) => (
        <button key={i} onClick={() => api.current?.viser(e.lat, e.lon)} style={{ ...mono, cursor: "pointer", textAlign: "left", flex: "none",
          background: "rgba(6,16,30,.72)", border: "none", borderLeft: `3px solid ${e.couleur}`, padding: "6px 8px", color: "#e6f6ff", fontSize: 11,
          display: "-webkit-box", WebkitLineClamp: 3, WebkitBoxOrient: "vertical", overflow: "hidden" }}>
          {e.texte}
        </button>
      ))}
    </>
  );
  const pied = "USGS · GDACS · NASA FIRMS · adsb.lol · Natural Earth — données publiques relayées par le Core, rien d\u2019inventé";

  if (etroit) return (
    <div ref={racine} style={{ width: "100%", display: "flex", flexDirection: "column", gap: 8, color: "#d8f6ff", ...mono }}>
      <div style={{ position: "relative", width: "100%", aspectRatio: "1 / 1", overflow: "hidden", borderRadius: 4,
        background: "radial-gradient(ellipse at 50% 50%, #071a2e 0%, #02060d 72%)" }}>
        <div ref={hote} style={{ position: "absolute", inset: 0 }} />
        {titre}
      </div>
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 6 }}>{boutons}</div>
      <div style={{ display: "flex", flexDirection: "column", gap: 6, maxHeight: 260, overflowY: "auto", pointerEvents: "auto" }}>{evts}</div>
      <div style={{ fontSize: 9, color: "#5d7d92" }}>{pied}</div>
    </div>
  );
  return (
    <div ref={racine} style={{ position: "relative", width: "100%", aspectRatio: "16 / 9", background: "radial-gradient(ellipse at 40% 50%, #071a2e 0%, #02060d 70%)",
      overflow: "hidden", color: "#d8f6ff", ...mono }}>
      <div ref={hote} style={{ position: "absolute", inset: 0 }} />
      {titre}
      <div style={{ position: "absolute", top: 34, left: 14, display: "grid", gap: 6 }}>{boutons}</div>
      <div style={{ position: "absolute", right: 12, top: 12, bottom: 12, width: 300, display: "flex", flexDirection: "column", gap: 6, overflowY: "auto" }}>{evts}</div>
      <div style={{ position: "absolute", left: 14, bottom: 10, fontSize: 9, color: "#5d7d92" }}>{pied}</div>
    </div>
  );
}
