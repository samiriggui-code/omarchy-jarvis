"use client";

/**
 * Une Sentinelle de Matrix, animée en three.js (scène « sentinelle » de l'outil sentinelle côté Core, et visuel
 * de l'écran de démarrage / redémarrage, SystemeVisuels.tsx).
 * Modèle procédural recopié des rendus de Juan Hernández (~/Downloads/juan-hernandez-*sentinel*) :
 *   - tête ronde en carapace noire bosselée de lobes, tubes latéraux terminés chacun par un œil rouge,
 *     grilles d'aération sur les flancs, petits dômes et feux rouges sur le dessus ;
 *   - un grand œil principal cerclé d'anneaux, décalé, entouré d'une grappe de petits yeux rouges ;
 *   - une « barbe » de petits bras mécaniques à pinces sous la tête ;
 *   - de longs tentacules qui partent dans toutes les directions : perles de métal sombre séparées par des
 *     anneaux rouges lumineux, pince à quatre lames au bout ; une antenne octogonale accrochée à l'un d'eux.
 * Les tentacules sont des InstancedMesh (une perle par instance) dont l'onde part de la tête vers la pointe.
 * `fond` (défaut true) : pluie de code Matrix derrière, cadre 16:9. `fond={false}` : fond transparent, la
 * Sentinelle remplit son conteneur (posée sur l'écran de démarrage).
 */
import { useEffect, useRef, useState } from "react";
import * as THREE from "three";
import { EffectComposer } from "three/examples/jsm/postprocessing/EffectComposer.js";
import { RenderPass } from "three/examples/jsm/postprocessing/RenderPass.js";
import { UnrealBloomPass } from "three/examples/jsm/postprocessing/UnrealBloomPass.js";
import { OutputPass } from "three/examples/jsm/postprocessing/OutputPass.js";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";

export const COULEUR_SENTINELLE = "#ff2d3c";

const NB_TENTACULES = 24, NB_PERLES = 30, NB_BRAS_COURTS = 26, PERLES_BRAS = 4;
// la tête : ellipsoïde de demi-axes (AX, AY, AZ), le visage regarde vers +z
const AX = 1.0, AY = 0.86, AZ = 1.05;

/** Pluie de code Matrix dessinée dans une texture (fond de la scène). */
function pluieMatrix() {
  const W = 512, H = 288, T = 12, cols = Math.floor(W / T);
  const c = document.createElement("canvas");
  c.width = W; c.height = H;
  const g = c.getContext("2d")!;
  g.fillStyle = "#000"; g.fillRect(0, 0, W, H);
  const y = Array.from({ length: cols }, () => Math.random() * H);
  const v = Array.from({ length: cols }, () => 0.6 + Math.random() * 1.6);
  const glyphes = "ｱｲｳｴｵｶｷｸｹｺｻｼｽｾｿﾀﾁﾂﾃﾄﾅﾆﾇﾈﾉﾊﾋﾌﾍﾎﾏﾐﾑﾒﾓﾔﾕﾖﾗﾘﾙﾚﾛﾜﾝ0123456789Z:.=*+-<>";
  const texture = new THREE.CanvasTexture(c);
  texture.colorSpace = THREE.SRGBColorSpace;
  return {
    texture,
    avancer() {
      g.fillStyle = "rgba(0,0,0,0.05)"; g.fillRect(0, 0, W, H);
      g.font = `${T}px monospace`;
      for (let i = 0; i < cols; i++) {
        const ch = glyphes[(Math.random() * glyphes.length) | 0];
        g.fillStyle = Math.random() < 0.06 ? "#7dffa4" : "#0d7a2e";
        g.fillText(ch, i * T, y[i]);
        y[i] += T * 0.5 * v[i];
        if (y[i] > H + Math.random() * 200) y[i] = -T;
      }
      texture.needsUpdate = true;
    },
  };
}

/** Hasard reproductible : la même Sentinelle à chaque affichage. */
function hasard(graine: number) {
  let s = graine >>> 0;
  return () => ((s = (s * 1664525 + 1013904223) >>> 0) / 4294967296);
}

/** Point de la carapace dans la direction d (depuis le centre de la tête). */
function surface(d: THREE.Vector3, out = new THREE.Vector3()) {
  const n = d.clone().normalize();
  const k = 1 / Math.sqrt((n.x / AX) ** 2 + (n.y / AY) ** 2 + (n.z / AZ) ** 2);
  return out.copy(n).multiplyScalar(k);
}

export default function Sentinelle({ fond = true }: { fond?: boolean }) {
  const hote = useRef<HTMLDivElement>(null);
  // Contexte WebGL perdu (processus GPU tué ou relancé par Chromium) : le canvas resterait blanc.
  // On reconstruit le rendu entier avec un contexte neuf, 500 ms plus tard.
  const [generation, setGeneration] = useState(0);

  useEffect(() => {
    const el = hote.current;
    if (!el) return;
    const jetables: { dispose(): void }[] = [];
    const garde = <T extends { dispose(): void }>(o: T) => (jetables.push(o), o);
    const alea = hasard(1999);

    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: !fond, powerPreference: "high-performance" });
    let rebuild = 0;
    const onContextLost = (event: Event) => {
      event.preventDefault();
      clearTimeout(rebuild);
      rebuild = window.setTimeout(() => setGeneration((g) => g + 1), 500);
    };
    renderer.domElement.addEventListener("webglcontextlost", onContextLost);
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 1.5));
    renderer.setClearColor(0x000000, fond ? 1 : 0);
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.1;
    el.appendChild(renderer.domElement);
    renderer.domElement.style.display = "block";

    const scene = new THREE.Scene();
    scene.fog = new THREE.FogExp2("#020a05", fond ? 0.045 : 0.03);
    const pmrem = garde(new THREE.PMREMGenerator(renderer));
    const env = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
    scene.environment = env;
    jetables.push(env);

    const camera = new THREE.PerspectiveCamera(38, 16 / 9, 0.1, 100);

    // ── lumières : clé froide, contre-jour vert (Matrix), rouge des yeux ──
    scene.add(new THREE.HemisphereLight("#bfe8d4", "#050505", 0.4));
    const cle = new THREE.DirectionalLight("#e8f2ee", 1.9);
    cle.position.set(4, 6, 6);
    scene.add(cle);
    const contre = new THREE.DirectionalLight("#5dffa0", fond ? 1.6 : 0.4);
    contre.position.set(-5, 2, -6);
    scene.add(contre);
    const dessous = new THREE.DirectionalLight("#8aa0b0", 0.5);
    dessous.position.set(0, -6, 3);
    scene.add(dessous);

    // ── fond : pluie de code et poussière (seulement dans la scène de l'outil) ──
    const pluie = fond ? pluieMatrix() : null;
    let poussiere: THREE.Points | null = null;
    if (pluie) {
      jetables.push(pluie.texture);
      scene.background = pluie.texture;
      const nPoussiere = 500, pos = new Float32Array(nPoussiere * 3);
      for (let i = 0; i < nPoussiere; i++) pos.set([(Math.random() - .5) * 18, (Math.random() - .5) * 10, (Math.random() - .5) * 14], i * 3);
      const geoP = garde(new THREE.BufferGeometry());
      geoP.setAttribute("position", new THREE.BufferAttribute(pos, 3));
      poussiere = new THREE.Points(geoP, garde(new THREE.PointsMaterial({ color: "#3dff8a", size: 0.025, transparent: true, opacity: 0.6 })));
      scene.add(poussiere);
    }

    // ── matériaux : métal noir à reflets, acier clair des pinces, rouges lumineux ──
    const carapace = garde(new THREE.MeshStandardMaterial({ color: "#1c1f21", metalness: 0.85, roughness: 0.42 }));
    const metal = garde(new THREE.MeshStandardMaterial({ color: "#2a2e30", metalness: 0.92, roughness: 0.3 }));
    const metalSombre = garde(new THREE.MeshStandardMaterial({ color: "#0d0f10", metalness: 0.85, roughness: 0.48 }));
    const metalClair = garde(new THREE.MeshStandardMaterial({ color: "#7d8385", metalness: 0.95, roughness: 0.22 }));
    const oeilMat = garde(new THREE.MeshStandardMaterial({ color: "#200000", emissive: "#ff0d00", emissiveIntensity: 1.6, roughness: 0.15 }));
    const anneauMat = garde(new THREE.MeshStandardMaterial({ color: "#2a0000", emissive: "#d0000c", emissiveIntensity: 0.8, roughness: 0.4 }));

    const sentinelle = new THREE.Group();
    scene.add(sentinelle);
    const tete = new THREE.Group();
    sentinelle.add(tete);
    const Z = new THREE.Vector3(0, 0, 1), HAUT = new THREE.Vector3(0, 1, 0);
    /** Pose un objet dont l'axe +z suit la normale de la carapace au point P. */
    const poser = (o: THREE.Object3D, P: THREE.Vector3) => { o.position.copy(P); o.lookAt(P.clone().multiplyScalar(2)); tete.add(o); return o; };

    // ── carapace : sphère déformée en lobes longitudinaux (s'effacent sur le visage), bosses organiques ──
    const geoCrane = garde(new THREE.SphereGeometry(1, 112, 72));
    {
      const pa = geoCrane.attributes.position as THREE.BufferAttribute, v = new THREE.Vector3();
      for (let i = 0; i < pa.count; i++) {
        v.fromBufferAttribute(pa, i);
        const az = Math.atan2(v.y, v.x), avant = v.z;
        const lobes = Math.pow(0.5 + 0.5 * Math.cos(az * 8 + 0.4 + v.z * 0.8), 2.5) * 0.13 * (1 - THREE.MathUtils.smoothstep(avant, 0.3, 0.7));
        const bosses = 0.06 * Math.sin(5.1 * v.x + 2.3 * v.z) * Math.sin(4.3 * v.y - 1.7 * v.z) * (1 - THREE.MathUtils.smoothstep(avant, 0.5, 0.85));
        const r = 1 + lobes + bosses - (avant < -0.6 ? (-0.6 - avant) * 0.2 : 0);
        pa.setXYZ(i, v.x * r * AX, v.y * r * AY, v.z * r * AZ);
      }
      geoCrane.computeVertexNormals();
    }
    tete.add(new THREE.Mesh(geoCrane, carapace));

    // ── grand œil principal, décalé vers le bas à droite, dans un boîtier cerclé d'anneaux ──
    const geoOeil = garde(new THREE.SphereGeometry(1, 20, 14));
    const geoTore = garde(new THREE.TorusGeometry(1, 0.22, 10, 36));
    const geoBoitier = garde(new THREE.CylinderGeometry(1, 1.12, 1, 36).rotateX(Math.PI / 2));
    {
      const g = poser(new THREE.Group(), surface(new THREE.Vector3(0.24, -0.2, 1)));
      const boitier = new THREE.Mesh(geoBoitier, metalSombre);
      boitier.scale.set(0.3, 0.3, 0.16);
      g.add(boitier);
      for (const [r, m, z] of [[0.3, metalClair, 0.07], [0.235, metal, 0.1], [0.185, metalClair, 0.12]] as const) {
        const t = new THREE.Mesh(geoTore, m);
        t.scale.set(r, r, r * 0.9);
        t.position.z = z;
        g.add(t);
      }
      const lentille = new THREE.Mesh(geoOeil, oeilMat);
      lentille.scale.set(0.15, 0.15, 0.09);
      lentille.position.z = 0.1;
      g.add(lentille);
    }

    // ── grappe de petits yeux rouges sur le visage, chacun dans une orbite ──
    const yeux: [number, number, number][] = [[-0.22, 0.05, .09], [-0.05, 0.22, .07], [0.2, 0.2, .06], [0.45, 0.02, .075], [0.48, -0.3, .055],
      [0.28, -0.5, .06], [0.02, -0.46, .065], [-0.2, -0.3, .08], [-0.45, -0.12, .06], [-0.42, 0.26, .05], [-0.15, 0.42, .045],
      [0.12, 0.45, .05], [0.38, 0.38, .045], [-0.6, 0.08, .045], [0.62, -0.12, .045], [-0.35, -0.5, .045], [0.05, 0.02, .05]];
    for (const [x, y, r] of yeux) {
      const g = poser(new THREE.Group(), surface(new THREE.Vector3(x, y, Math.sqrt(Math.max(0.05, 1 - x * x - y * y)))));
      const orbite = new THREE.Mesh(geoTore, metalSombre);
      orbite.scale.set(r * 1.35, r * 1.35, r * 1.6);
      g.add(orbite);
      const o = new THREE.Mesh(geoOeil, oeilMat);
      o.scale.set(r * 0.85, r * 0.85, r * 0.5);
      o.position.z = r * 0.05;
      g.add(o);
    }

    // ── tubes latéraux couchés sur la carapace, de l'arrière vers l'avant, un œil au bout ──
    const geoTube = garde(new THREE.CapsuleGeometry(1, 1, 6, 16));
    for (const a of [25, 62, 118, 155, 205, 335]) {
      const ar = (a * Math.PI) / 180;
      const n = new THREE.Vector3(Math.cos(ar) * 0.8, Math.sin(ar) * 0.8, 0.25).normalize();
      const P = surface(n);
      const t = Z.clone().addScaledVector(n, -n.z).normalize();              // tangente vers le visage
      const g = new THREE.Group();
      g.position.copy(P).addScaledVector(n, 0.1).addScaledVector(t, -0.15);
      g.quaternion.setFromUnitVectors(HAUT, t);
      tete.add(g);
      const tube = new THREE.Mesh(geoTube, metal);
      tube.scale.set(0.14, 0.5, 0.14);
      g.add(tube);
      for (let k = 0; k < 4; k++) {                                          // cerclages
        const c = new THREE.Mesh(geoTore, metalSombre);
        c.scale.set(0.15, 0.15, 0.12);
        c.rotation.x = Math.PI / 2;
        c.position.y = -0.42 + k * 0.17;
        g.add(c);
      }
      const o = new THREE.Mesh(geoOeil, oeilMat);
      o.scale.setScalar(0.085);
      o.position.y = 0.68;
      g.add(o);
    }

    // ── grilles d'aération sur les flancs ──
    const geoLame = garde(new THREE.BoxGeometry(0.34, 0.035, 0.06));
    for (const cote of [-1, 1]) {
      const g = poser(new THREE.Group(), surface(new THREE.Vector3(cote * 0.95, 0.12, 0.05)));
      for (let k = 0; k < 7; k++) {
        const lame = new THREE.Mesh(geoLame, k % 2 ? metal : metalClair);
        lame.position.set(0, -0.2 + k * 0.065, 0.01);
        lame.rotation.y = Math.PI / 2;
        g.add(lame);
      }
    }

    // ── dômes et feux rouges sur le dessus ──
    for (let k = 0; k < 9; k++) {
      const a = (k / 9) * Math.PI * 2 + 0.3;
      const P = surface(new THREE.Vector3(Math.cos(a) * 0.55, 0.85, Math.sin(a) * 0.55 - 0.15));
      const dome = new THREE.Mesh(geoOeil, k % 3 ? metalSombre : metal);
      dome.scale.set(0.07, 0.07, 0.05);
      poser(dome, P);
      if (k % 2 === 0) {
        const feu = new THREE.Mesh(geoOeil, oeilMat);
        feu.scale.setScalar(0.03);
        poser(feu, surface(new THREE.Vector3(Math.cos(a + 0.35) * 0.75, 0.6, Math.sin(a + 0.35) * 0.75 + 0.2)).multiplyScalar(1.02));
      }
    }

    const lueur = new THREE.PointLight("#ff2a18", 6, 6, 1.6);
    lueur.position.set(0.1, -0.1, 2.0);
    tete.add(lueur);

    // ── tentacules et bras courts : perles instanciées (toutes les instances partent à zéro : un bras plus court
    //    que le maximum laisse des instances inutilisées, qui ne doivent pas s'afficher) ──
    const geoPerle = garde(new THREE.SphereGeometry(1, 14, 10));
    const geoCollier = garde(new THREE.CylinderGeometry(1, 1, 1, 16));
    const geoLameP = garde(new THREE.ConeGeometry(1, 1, 4));
    const totalP = NB_TENTACULES * NB_PERLES + NB_BRAS_COURTS * PERLES_BRAS;
    const total = NB_TENTACULES + NB_BRAS_COURTS;
    const perleMat = garde(new THREE.MeshStandardMaterial({ color: "#ffffff", metalness: 0.92, roughness: 0.28 }));
    const perles = new THREE.InstancedMesh(geoPerle, perleMat, totalP);         // teinte par instance (instanceColor)
    const anneaux = new THREE.InstancedMesh(geoCollier, anneauMat, totalP);      // anneaux rouges lumineux
    const colliers = new THREE.InstancedMesh(geoCollier, metalSombre, totalP);   // jointures sombres des bras courts
    const moyeux = new THREE.InstancedMesh(geoCollier, metalClair, total);       // moyeu de la pince
    const lames = new THREE.InstancedMesh(geoLameP, metalClair, total * 4);
    const ZERO = new THREE.Matrix4().makeScale(0, 0, 0);
    for (const m of [perles, anneaux, colliers, moyeux, lames]) {
      for (let i = 0; i < m.count; i++) m.setMatrixAt(i, ZERO);
      m.instanceMatrix.setUsage(THREE.DynamicDrawUsage); m.frustumCulled = false; sentinelle.add(m);
    }
    const teinteTentacule = new THREE.Color("#2c3134"), teinteBras = new THREE.Color("#5d6366");

    type Bras = { base: THREE.Vector3; dir: THREE.Vector3; n: number; long: number; r0: number; ph: number; amp: number;
      boucle: number; court: boolean; lat: THREE.Vector3; lat2: THREE.Vector3 };
    const bras: Bras[] = [];
    const repere = (b: Omit<Bras, "lat" | "lat2">): Bras => {
      const ref = Math.abs(b.dir.y) > 0.9 ? new THREE.Vector3(1, 0, 0) : HAUT;
      const lat = new THREE.Vector3().crossVectors(b.dir, ref).normalize();
      return { ...b, lat, lat2: new THREE.Vector3().crossVectors(lat, b.dir).normalize() };
    };
    // Tentacules épais (comme sur les photos : un tuyau d'un huitième de la largeur de la tête), plantés sur l'arrière
    // et les flancs. La plupart traînent en arrière et vers le bas en une masse ; quelques-uns, libres, partent sur
    // les côtés ou se recourbent vers le haut en grandes boucles.
    for (let i = 0; i < NB_TENTACULES; i++) {
      const a = (i / NB_TENTACULES) * Math.PI * 2 + alea() * 0.25;
      const recul = 0.15 + alea() * 0.8;                                        // 0.15 = flanc, ~1 = plein arrière
      const n = new THREE.Vector3(Math.cos(a) * (1 - recul * 0.6), Math.sin(a) * (1 - recul * 0.6), -0.1 - recul).normalize();
      const base = surface(n).multiplyScalar(0.94);
      const libre = i % 4 === 1;
      const dir = libre
        ? n.clone().add(new THREE.Vector3(Math.cos(a) * 0.9, Math.sin(a) * 0.7 + 0.2, 0.1)).normalize()
        : n.clone().multiplyScalar(0.55).add(new THREE.Vector3(Math.cos(a) * 0.25, -0.35 + Math.sin(a) * 0.2, -0.85)).normalize();
      bras.push(repere({ base, dir, n: NB_PERLES - ((alea() * 7) | 0), long: 0.19, r0: 0.11, ph: alea() * 6.28,
        amp: libre ? 0.7 : 0.5 + alea() * 0.35, boucle: (alea() - 0.5) * (libre ? 4 : 2.2), court: false }));
    }
    // la barbe : une forêt de petits bras d'acier articulés sous la tête, pinces vers le bas et l'avant
    for (let i = 0; i < NB_BRAS_COURTS; i++) {
      const a = alea() * Math.PI * 2, rr = 0.15 + alea() * 0.55;
      const n = new THREE.Vector3(Math.cos(a) * rr, -1, 0.25 + Math.sin(a) * rr * 0.9).normalize();
      const dir = new THREE.Vector3(Math.cos(a) * 0.4, -1, 0.3 + alea() * 0.4).normalize();
      bras.push(repere({ base: surface(n).multiplyScalar(0.93), dir, n: PERLES_BRAS, long: 0.16 + alea() * 0.06, r0: 0.03, ph: alea() * 6.28,
        amp: 0.1, boucle: (alea() - 0.5) * 0.4, court: true }));
    }

    // ── antenne octogonale accrochée à un tentacule ──
    const antenne = new THREE.Group();
    {
      const coupe = new THREE.Mesh(garde(new THREE.ConeGeometry(0.55, 0.2, 8, 1, true)), garde(new THREE.MeshStandardMaterial({
        color: "#22272a", metalness: 0.9, roughness: 0.4, side: THREE.DoubleSide })));
      coupe.rotation.x = Math.PI;
      antenne.add(coupe);
      const geoRayon = garde(new THREE.BoxGeometry(0.02, 0.02, 0.56));
      for (let k = 0; k < 8; k++) {
        const r = new THREE.Mesh(geoRayon, metalClair);
        r.rotation.set(0.35, (k / 8) * Math.PI * 2, 0, "YXZ");
        r.position.set(Math.sin((k / 8) * Math.PI * 2) * 0.26, -0.05, Math.cos((k / 8) * Math.PI * 2) * 0.26);
        antenne.add(r);
      }
      const pointe = new THREE.Mesh(geoLameP, metalClair);
      pointe.scale.set(0.05, 0.4, 0.05);
      pointe.position.y = 0.05;
      antenne.add(pointe);
      sentinelle.add(antenne);
    }
    const BRAS_ANTENNE = 5, PERLE_ANTENNE = 11;

    { let i = 0; for (const b of bras) for (let k = 0; k < b.n; k++) perles.setColorAt(i++, b.court ? teinteBras : teinteTentacule); }
    const M = new THREE.Matrix4(), Q = new THREE.Quaternion(), Q2 = new THREE.Quaternion(), S = new THREE.Vector3();
    const p = new THREE.Vector3(), prec = new THREE.Vector3(), d = new THREE.Vector3(), lat = new THREE.Vector3();
    const milieu = new THREE.Vector3();

    function poserBras(t: number) {
      let ip = 0, ib = 0, il = 0;
      bras.forEach((b, ix) => {
        prec.copy(b.base);
        for (let k = 1; k <= b.n; k++) {
          const u = k / b.n;
          // l'onde voyage de la base vers la pointe (la nage), et s'amplifie vers la pointe
          const w = t * (b.court ? 2.6 : 1.5) - k * (b.court ? 0.6 : 0.24) + b.ph;
          const ampl = b.amp * Math.pow(u, 1.4);
          p.copy(b.base).addScaledVector(b.dir, k * b.long * 0.92)
            .addScaledVector(b.lat, Math.sin(w) * ampl + b.boucle * u * u)
            .addScaledVector(b.lat2, Math.cos(w * 0.8 + b.ph) * ampl * 0.8);
          if (!b.court) p.y -= Math.pow(u, 2) * 0.5;                                    // ils pendent un peu
          d.subVectors(p, prec);
          const len = d.length(), r = b.r0 * (1 - u * 0.3);
          milieu.addVectors(p, prec).multiplyScalar(0.5);
          Q.setFromUnitVectors(HAUT, d.normalize());
          // perle de métal (noire sur les tentacules, acier sur les bras courts)
          M.compose(milieu, Q, S.set(r, len * (b.court ? 0.62 : 0.72), r));
          perles.setMatrixAt(ip, M);
          // jointure : fin anneau rouge lumineux entre chaque perle des tentacules, collier sombre sur les bras courts
          M.compose(prec, Q, b.court ? S.set(r * 1.3, len * 0.25, r * 1.3) : S.set(r * 0.9, len * 0.09, r * 0.9));
          anneaux.setMatrixAt(ip, b.court ? ZERO : M);
          colliers.setMatrixAt(ip, b.court ? M : ZERO);
          if (ix === BRAS_ANTENNE && k === PERLE_ANTENNE) { antenne.position.copy(p); antenne.quaternion.copy(Q); }
          ip++;
          prec.copy(p);
        }
        // pince : moyeu d'acier et lames qui s'ouvrent et se ferment
        const rp = b.r0 * (b.court ? 1.1 : 0.75);
        d.set(0, 1, 0).applyQuaternion(Q);
        milieu.copy(prec).addScaledVector(d, rp * 0.8);
        M.compose(milieu, Q, S.set(rp * 1.5, rp * 2.4, rp * 1.5));
        moyeux.setMatrixAt(ib++, M);
        const nl = b.court ? 2 : 4, ouvre = 0.45 + Math.sin(t * (b.court ? 2.6 : 1.8) + b.ph) * 0.25;
        for (let g = 0; g < 4; g++) {
          if (g >= nl) { lames.setMatrixAt(il++, ZERO); continue; }
          const ag = (g / nl) * Math.PI * 2;
          lat.set(Math.cos(ag), 0, Math.sin(ag)).applyQuaternion(Q);
          d.set(0, 1, 0).applyQuaternion(Q).addScaledVector(lat, ouvre).normalize();
          const lg = rp * (b.court ? 3.5 : 4.2);
          milieu.copy(prec).addScaledVector(d, rp * 1.2 + lg * 0.5).addScaledVector(lat, rp * 0.6);
          Q2.setFromUnitVectors(HAUT, d);
          M.compose(milieu, Q2, S.set(rp * 0.6, lg, rp * 0.2));
          lames.setMatrixAt(il++, M);
        }
      });
      for (const m of [perles, anneaux, colliers, moyeux, lames]) m.instanceMatrix.needsUpdate = true;
    }

    // ── rendu avec halo (le halo garde la transparence du fond quand il n'y a pas de pluie) ──
    const composer = new EffectComposer(renderer);
    composer.addPass(new RenderPass(scene, camera));
    const bloom = new UnrealBloomPass(new THREE.Vector2(512, 512), 0.8, 0.45, 1.0);
    composer.addPass(bloom);
    composer.addPass(new OutputPass());

    const taille = () => {
      const w = Math.max(1, el.clientWidth), h = Math.max(1, el.clientHeight);
      renderer.setSize(w, h, false);
      renderer.domElement.style.width = "100%";
      renderer.domElement.style.height = "100%";
      composer.setSize(w, h);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
    };
    const obs = new ResizeObserver(taille);
    obs.observe(el);
    taille();

    const horloge = new THREE.Clock();
    let raf = 0, image = 0, arretee = false;
    const boucle = () => {
      if (arretee) return;   // démontée : plus aucun rendu (dispose() fait, un rendu de plus réallouait des textures détruites : erreurs WebGL)
      raf = requestAnimationFrame(boucle);
      const t = horloge.getElapsedTime();
      // caméra en balancier lent devant la Sentinelle (jamais derrière, dans les tentacules), légèrement plongeante ;
      // sans fond (écran de démarrage) : vue de trois quarts plongeante, comme sur les rendus de référence
      const ac = fond ? Math.sin(t * 0.13) * 1.2 : 0.6 + Math.sin(t * 0.13) * 0.35, D = fond ? 10 : 12;
      camera.position.set(Math.sin(ac) * D, (fond ? 1.4 : 2.6) + Math.sin(t * 0.21) * 0.6, Math.cos(ac) * D + 1);
      camera.lookAt(0, fond ? -0.3 : -0.9, -1.4);
      // la Sentinelle flotte, se dandine et tourne la tête vers la caméra par moments
      sentinelle.position.set(Math.sin(t * 0.4) * 0.35, Math.sin(t * 0.9) * 0.22, Math.sin(t * 0.25) * 0.4);
      sentinelle.rotation.set(Math.sin(t * 0.7) * 0.08, Math.sin(t * 0.33) * 0.35, Math.sin(t * 0.5) * 0.1);
      tete.rotation.set(Math.sin(t * 1.3) * 0.05, Math.sin(t * 0.8) * 0.12, 0);
      // yeux : respiration et balayage ; les anneaux des tentacules battent plus doucement
      const pulse = 1.5 + Math.sin(t * 3.1) * 0.35 + (Math.sin(t * 0.7) > 0.96 ? 1.2 : 0);
      oeilMat.emissiveIntensity = pulse;
      anneauMat.emissiveIntensity = 0.7 + Math.sin(t * 2.2) * 0.2;
      lueur.intensity = 3 + pulse * 1.4;
      poserBras(t);
      if (poussiere) poussiere.rotation.y = t * 0.02;
      if (pluie && image++ % 2 === 0) pluie.avancer();
      composer.render();
    };
    boucle();

    return () => {
      arretee = true;
      clearTimeout(rebuild); renderer.domElement.removeEventListener("webglcontextlost", onContextLost);
      cancelAnimationFrame(raf);
      obs.disconnect();
      composer.dispose();
      bloom.dispose();
      perles.dispose(); anneaux.dispose(); colliers.dispose(); moyeux.dispose(); lames.dispose();
      jetables.forEach((o) => o.dispose());
      renderer.dispose();
      renderer.domElement.remove();
    };
  }, [fond, generation]);

  return fond
    ? <div ref={hote} style={{ aspectRatio: "16 / 9", width: "100%", background: "#010402", overflow: "hidden" }} />
    : <div ref={hote} style={{ position: "absolute", inset: 0 }} />;
}
