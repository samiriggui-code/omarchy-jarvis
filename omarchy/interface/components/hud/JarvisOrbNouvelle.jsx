import React, { useRef, useEffect, useState } from "react";
import * as THREE from "three";
import { FORME_ETAT, NUAGE_FRAGMENT, NUAGE_VERTEX, ONDES, fibonacci, souffle, versForme } from "./houle";

/**
 * La nouvelle orbe de Jarvis (21/12, docs/claude/handoff/2026-12-21-veille-orbe/SPEC-ORBE.md), d'après la maquette de
 * veille : spirale de Fibonacci, grande houle qui ne s'arrête jamais, plis, ondes déclenchées par la voix, corps creux au
 * bord lumineux, mélange additif sur le fond transparent du HUD. Les sept couleurs de l'ancienne orbe sont gardées.
 *
 * Mêmes props que l'ancienne (JarvisOrbAncienne.jsx) : analyser, tempo, sensitivity, size, background, lightMode ; en plus,
 * `etat` (idle, listening, thinking, speaking) : au repos l'orbe est une sphère exacte (SPEC-ORBE.md §7), et le niveau
 * sonore seul ne dit pas qu'il est au repos. Sans `etat`, la forme suit la voix.
 * Essais : `?orbe_points=20000` et `?orbe_ratio=1.5` dans l'adresse (budget GPU, §5).
 */

function nombreDePoints() {
  const q = new URLSearchParams(window.location.search);
  const n = Number(q.get("orbe_points"));
  if (n >= 5000 && n <= 120000) return Math.round(n);
  return window.innerWidth < 860 ? 20000 : 42000;
}

function ratioMax() {
  const r = Number(new URLSearchParams(window.location.search).get("orbe_ratio"));
  return r >= 0.5 && r <= 2 ? r : 2;
}

function construireGeometrie(n) {
  const h = new Float32Array(n);
  for (let i = 0; i < n; i++) h[i] = Math.random();
  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.BufferAttribute(fibonacci(n), 3));
  geo.setAttribute("h", new THREE.BufferAttribute(h, 1));
  return geo;
}

// Lissage indépendant du nombre d'images : la même attaque (rapide) et retombée (lente) à 30 ou 60 images/s.
const ATTAQUE = 43, RETOMBEE = 4.5;   // ≈ 0,5 et 0,07 par image à 60 images/s, comme l'ancienne orbe
const lisser = (cur, cible, dt) => cur + (cible - cur) * (1 - Math.exp(-dt * (cible > cur ? ATTAQUE : RETOMBEE)));

export default function OrbeNouvelle({
  analyser = null,
  tempo = 0.5,
  sensitivity = 1,
  size = null,
  background = "#060b18",
  lightMode = 0,
  etat = null,
}) {
  const mountRef = useRef(null);
  const paramsRef = useRef({ analyser, tempo, sensitivity, lightMode, etat });
  paramsRef.current.analyser = analyser;
  paramsRef.current.tempo = tempo;
  paramsRef.current.sensitivity = sensitivity;
  paramsRef.current.lightMode = lightMode;
  paramsRef.current.etat = etat;
  // Contexte WebGL perdu : on reconstruit l'orbe entière avec un contexte neuf, 500 ms plus tard (comme l'ancienne).
  const [generation, setGeneration] = useState(0);

  useEffect(() => {
    const mount = mountRef.current;
    const renderer = new THREE.WebGLRenderer({ antialias: false, alpha: true, premultipliedAlpha: true });
    let rebuild = 0;
    const onContextLost = (event) => {
      event.preventDefault();
      clearTimeout(rebuild);
      rebuild = setTimeout(() => setGeneration((g) => g + 1), 500);
    };
    renderer.domElement.addEventListener("webglcontextlost", onContextLost);
    if (background === "transparent") renderer.setClearColor(0x000000, 0);
    else renderer.setClearColor(new THREE.Color(background), 1);
    const ratio = () => Math.min(window.devicePixelRatio || 1, ratioMax());
    renderer.setPixelRatio(ratio());
    renderer.domElement.style.display = "block";
    mount.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(40, 1, 0.1, 100);
    const uniforms = {
      t: { value: 0 },
      energie: { value: 0 },
      plisForce: { value: 1 },
      forme: { value: 0 },    // 0 : une sphère exacte (repos) ; 1 : houle, plis et poussière entiers (§7)
      ondeDir: { value: Array.from({ length: ONDES }, () => new THREE.Vector3(0, 1, 0)) },
      onde: { value: Array(ONDES).fill(9) },
      ondeAmp: { value: Array(ONDES).fill(0) },
      px: { value: 1 },
      plonge: { value: 0 },   // la plongée de la vue Veille ; l'orbe de Jarvis n'y plonge jamais
      uLight: { value: paramsRef.current.lightMode ? 1 : 0 },
    };
    const mat = new THREE.ShaderMaterial({
      uniforms, vertexShader: NUAGE_VERTEX, fragmentShader: NUAGE_FRAGMENT,
      transparent: true, depthTest: false, depthWrite: false,
      blending: THREE.CustomBlending, blendSrc: THREE.OneFactor,
      blendDst: paramsRef.current.lightMode ? THREE.OneMinusSrcAlphaFactor : THREE.OneFactor,
    });
    const cloud = new THREE.Points(construireGeometrie(nombreDePoints()), mat);
    cloud.frustumCulled = false;
    cloud.rotation.x = 0.32;
    scene.add(cloud);

    function resize() {
      const w = Math.max(1, mount.clientWidth), hh = Math.max(1, mount.clientHeight);
      renderer.setPixelRatio(ratio());
      renderer.setSize(w, hh);
      uniforms.px.value = hh * ratio();
      camera.aspect = w / hh;
      // Recul : la houle, les ondes et la poussière dépassent plus que l'ancienne orbe (rayon jusqu'à ~1,55).
      const demi = THREE.MathUtils.degToRad(camera.fov) / 2;
      camera.position.set(0, 0, 1.58 / (Math.tan(demi) * Math.min(1, camera.aspect)));
      camera.updateProjectionMatrix();
    }
    resize();
    const ro = new ResizeObserver(resize);
    ro.observe(mount);

    const L = { bass: 0, mid: 0, treble: 0, env: 0, raw: 0, rawPrev: 0 };
    let data = null, horloge = 0;

    // Les niveaux de la voix : mêmes bandes et mêmes plafonds que l'ancienne orbe ; seul le lissage dépend du temps.
    function readLevels(dt) {
      const P = paramsRef.current, an = P.analyser;
      L.rawPrev = L.raw;
      if (an) {
        if (!data || data.length !== an.frequencyBinCount) data = new Uint8Array(an.frequencyBinCount);
        an.getByteFrequencyData(data);
        const n = data.length, bE = Math.floor(n * 0.12), mE = Math.floor(n * 0.5);
        let b = 0, m = 0, tr = 0;
        for (let i = 0; i < bE; i++) b += data[i];
        for (let i = bE; i < mE; i++) m += data[i];
        for (let i = mE; i < n; i++) tr += data[i];
        const s = Math.min(1.8, Math.max(0.6, P.sensitivity));
        b = Math.min(0.85, (b / Math.max(1, bE) / 255) * 1.7 * s);
        m = Math.min(0.85, (m / Math.max(1, mE - bE) / 255) * 1.9 * s);
        tr = Math.min(0.85, (tr / Math.max(1, n - mE) / 255) * 2.2 * s);
        L.bass = lisser(L.bass, b, dt);
        L.mid = lisser(L.mid, m, dt);
        L.treble = lisser(L.treble, tr, dt);
        L.raw = b * 0.5 + m * 0.35 + tr * 0.15;
        L.env = lisser(L.env, Math.min(0.85, L.raw), dt);
      } else {
        L.bass = lisser(L.bass, 0.02, dt);
        L.mid = lisser(L.mid, 0.02, dt);
        L.treble = lisser(L.treble, 0.015, dt);
        L.raw = 0.02;
        L.env = lisser(L.env, 0.02 + Math.max(0, Math.sin(horloge * 0.3)) * 0.015, dt);
      }
    }

    // Trois ondes au plus : une syllabe en lance une depuis un point au hasard.
    const ondes = Array.from({ length: ONDES }, () => ({ angle: 9, amp: 0, active: false }));
    function lancerOnde(force) {
      const i = Math.max(0, ondes.findIndex((o) => !o.active));
      const slot = ondes.some((o) => !o.active) ? ondes[i] : ondes.reduce((a, b) => (a.amp < b.amp ? a : b));
      const k = ondes.indexOf(slot);
      slot.active = true; slot.angle = 0; slot.amp = force;
      const th = Math.random() * Math.PI * 2, z = Math.random() * 2 - 1, r = Math.sqrt(1 - z * z);
      uniforms.ondeDir.value[k].set(Math.cos(th) * r, z, Math.sin(th) * r);
    }

    const calme = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ? 0.3 : 1;   // plus lent, jamais figé
    // Une carte approche ou plonge dans l'orbe (Constellation.tsx) : elle frémit, puis redevient une sphère.
    let elan = 0, tenu = 0;
    const toucher = (e) => { const f = Number(e.detail?.force) || 0; if (f >= 1) { tenu = 0; elan = 1; lancerOnde(0.16); lancerOnde(0.1); } else tenu = f; };
    window.addEventListener("jarvis-orbe", toucher);
    let raf = 0, arretee = false, avant = performance.now(), attente = 0, recharge = 0;

    function image(ms) {
      if (arretee) return;
      raf = requestAnimationFrame(image);
      const dt = Math.min(0.05, Math.max(0, (ms - avant) / 1000));
      avant = ms;
      const P = paramsRef.current;
      horloge += dt;
      readLevels(dt);

      // Au repos (voix basse), 30 images/s suffisent : on saute une image sur deux. Les ondes lentes du repos suivent.
      const repos = L.env < 0.14;
      attente += dt;
      if (repos && attente < 1 / 30 - 0.004) return;
      const pas = attente;
      attente = 0;

      // La forme visée : celle de l'état de Jarvis (§7) ; au repos, une sphère exacte.
      const cible = P.etat in FORME_ETAT ? FORME_ETAT[P.etat] : Math.min(1, L.env * 1.3);
      elan = tenu ? tenu : elan * Math.exp(-pas * 2.6); if (elan < 0.02) elan = 0;
      uniforms.forme.value = versForme(uniforms.forme.value, Math.max(cible, elan), pas);
      const auRepos = cible === 0 && elan === 0;

      // Le temps de la houle avance toujours, plus vite avec la voix.
      uniforms.t.value += pas * (0.35 + L.env * 1.2) * P.tempo * calme;

      recharge -= pas;
      if (!auRepos && L.raw - L.rawPrev > 0.055 && recharge <= 0 && L.raw > 0.08) {   // au repos, aucune onde
        lancerOnde(Math.min(0.09, 0.045 + L.raw * 0.05 + L.treble * 0.03));
        recharge = 0.1;
      }
      for (let i = 0; i < ONDES; i++) {
        const o = ondes[i];
        if (o.active) {
          o.angle += pas * 3;   // comme la maquette : une syllabe traverse l'orbe en une seconde
          o.amp *= Math.exp(-pas * (auRepos ? 5 : 0.5));   // au repos, celles qui courent s'éteignent
          if (o.angle > Math.PI + 0.5 || o.amp < 0.003) { o.active = false; o.angle = 9; o.amp = 0; }
        }
        uniforms.onde.value[i] = o.angle;
        uniforms.ondeAmp.value[i] = o.amp;
      }

      uniforms.energie.value = L.env;
      uniforms.plisForce.value = 1 + L.treble;
      const clair = P.lightMode ? 1 : 0;
      if (uniforms.uLight.value !== clair) {
        uniforms.uLight.value = clair;
        mat.blendDst = clair ? THREE.OneMinusSrcAlphaFactor : THREE.OneFactor;
      }
      cloud.rotation.y += pas * (0.09 + L.env * 0.2) * P.tempo * calme;
      const sc = souffle(horloge) * (1 + L.bass * 0.045);   // uniforme : l'orbe respire et reste ronde
      cloud.scale.set(sc, sc, sc);
      renderer.render(scene, camera);
    }

    // Page cachée : la boucle s'arrête ; elle reprend au retour, sans saut de temps.
    const visibilite = () => {
      cancelAnimationFrame(raf);
      if (!document.hidden && !arretee) { avant = performance.now(); raf = requestAnimationFrame(image); }
    };
    document.addEventListener("visibilitychange", visibilite);
    raf = requestAnimationFrame(image);

    return () => {
      arretee = true;
      clearTimeout(rebuild);
      window.removeEventListener("jarvis-orbe", toucher);
      document.removeEventListener("visibilitychange", visibilite);
      renderer.domElement.removeEventListener("webglcontextlost", onContextLost);
      cancelAnimationFrame(raf);
      ro.disconnect();
      renderer.dispose();
      mat.dispose();
      cloud.geometry.dispose();
      mount.removeChild(renderer.domElement);
    };
    // background ne change pas en cours de vie (comme l'ancienne orbe, qui le lisait au montage)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [generation]);

  const style = size
    ? { width: size, height: size, background, position: "relative", zIndex: 10 }
    : { width: "100%", height: "100%", minWidth: 120, minHeight: 120, aspectRatio: "1 / 1", background, position: "relative", zIndex: 10 };
  return <div ref={mountRef} data-orbe="nouvelle" style={style} />;
}
