"use client";

/**
 * La Sentinelle 3D de l'écran de démarrage / redémarrage (SystemeVisuels.tsx), chargée depuis /prive/sentinelle.glb.
 * Le fichier est à USAGE PRIVÉ (généré par IA d'après une œuvre de Juan Hernández) : il vit hors dépôt, dans
 * ~/Projects/jarvis-assets/sentinelle/, et overlay.py le sert sous /prive/. Ne jamais le copier dans public/.
 *
 * Le modèle est d'un seul bloc (pas de squelette) : l'ensemble flotte, se balance de gauche à droite et apparaît en fondu,
 * et les TENTACULES ONDULENT par déformation des sommets dans le shader (ondulerTentacules) : la tête reste rigide,
 * l'onde part de la tête et s'amplifie vers les pointes, avec une phase qui dépend de la direction de chaque tentacule. Ses yeux sont les seuls texels rouges de la texture : on en tire un masque
 * émissif, plus une lumière rouge sur l'œil central. Son dos est raté : la vue reste dans un cône de ±40° autour de
 * sa face (+z du glTF), de face ou de trois quarts, jamais de dos.
 * Fond transparent : la pluie Matrix de l'écran passe derrière. `onEchec` est appelé si WebGL ou le fichier manque.
 */
import { useEffect, useRef, useState } from "react";
import * as THREE from "three";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { EffectComposer } from "three/examples/jsm/postprocessing/EffectComposer.js";
import { RenderPass } from "three/examples/jsm/postprocessing/RenderPass.js";
import { UnrealBloomPass } from "three/examples/jsm/postprocessing/UnrealBloomPass.js";
import { OutputPass } from "three/examples/jsm/postprocessing/OutputPass.js";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";

export const URL_SENTINELLE = "/prive/sentinelle.glb";
// œil central, dans le repère du modèle normalisé (rayon ~1, face vers +z) : repéré sur un rendu de face
const OEIL = new THREE.Vector3(0, 0.05, 0.9);
// tête dans le repère BRUT du fichier (amas de sommets le plus dense ; le modèle fait 0.89 de large, tentacules jusqu'à 0.64
// du centre) : rigide jusqu'à TETE_R0, ondulation pleine à partir de TETE_R1
const TETE = new THREE.Vector3(0, 0.03, -0.08), TETE_R0 = 0.23, TETE_R1 = 0.45;

function webglDisponible() {
  try {
    const c = document.createElement("canvas");
    return !!(c.getContext("webgl2") || c.getContext("webgl"));
  } catch { return false; }
}

/** Masque émissif : blanc là où la texture est rouge (les yeux), noir ailleurs. */
function masqueYeux(tex: THREE.Texture): THREE.Texture | null {
  const img = tex.image as CanvasImageSource & { width: number; height: number };
  if (!img?.width) return null;
  const c = document.createElement("canvas");
  c.width = img.width; c.height = img.height;
  const g = c.getContext("2d");
  if (!g) return null;
  g.drawImage(img, 0, 0);
  const px = g.getImageData(0, 0, c.width, c.height);
  const d = px.data;
  for (let i = 0; i < d.length; i += 4) {
    const r = d[i], v = d[i + 1], b = d[i + 2];
    const k = r > 90 && r > 2 * v && r > 2 * b ? Math.min(255, (r - Math.max(v, b)) * 2) : 0;
    d[i] = k; d[i + 1] = 0; d[i + 2] = 0; d[i + 3] = 255;
  }
  g.putImageData(px, 0, 0);
  const m = new THREE.CanvasTexture(c);
  m.flipY = tex.flipY; m.colorSpace = THREE.SRGBColorSpace;
  return m;
}

/** Fait onduler les tentacules d'un modèle d'un seul bloc : décalage des sommets selon leur distance à la tête. */
function ondulerTentacules(m: THREE.MeshStandardMaterial, temps: { value: number }) {
  m.onBeforeCompile = (sh) => {
    sh.uniforms.uT = temps;
    sh.uniforms.uTete = { value: TETE };
    sh.vertexShader = "uniform float uT;\nuniform vec3 uTete;\n" + sh.vertexShader.replace("#include <begin_vertex>", `
      vec3 transformed = vec3(position);
      vec3 rel = position - uTete;
      float r = length(rel);
      float w = smoothstep(${TETE_R0.toFixed(3)}, ${TETE_R1.toFixed(3)}, r);
      vec3 dir = rel / max(r, 1e-4);
      vec3 a1 = normalize(cross(dir, abs(dir.y) > 0.9 ? vec3(1.0, 0.0, 0.0) : vec3(0.0, 1.0, 0.0)));
      vec3 a2 = cross(dir, a1);
      // phase propre à chaque direction (chaque tentacule nage à son rythme), onde qui part de la tête vers la pointe
      float cap = atan(rel.x, rel.z) * 3.0 + rel.y * 9.0;
      float ph = uT * 2.1 - r * 17.0 + cap;
      float amp = w * w * 0.16 * (r - ${TETE_R0.toFixed(3)});   // nulle au bord de la tête, maximale aux pointes
      transformed += (a1 * sin(ph) + a2 * cos(ph * 0.8 + 1.3) * 0.7) * amp;`);
  };
  m.customProgramCacheKey = () => "sentinelle-tentacules";
}

export default function SentinelleGLB({ onEchec }: { onEchec: () => void }) {
  const hote = useRef<HTMLDivElement>(null);
  const [visible, setVisible] = useState(false);
  const echec = useRef(onEchec);
  echec.current = onEchec;
  // Contexte WebGL perdu (processus GPU tué ou relancé par Chromium) : le canvas resterait blanc.
  // On reconstruit le rendu entier avec un contexte neuf, 500 ms plus tard.
  const [generation, setGeneration] = useState(0);

  useEffect(() => {
    const el = hote.current;
    if (!el) return;
    if (!webglDisponible()) { echec.current(); return; }
    let vivant = true;
    const jetables: { dispose(): void }[] = [];

    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, powerPreference: "high-performance" });
    } catch { echec.current(); return; }
    let rebuild = 0;
    const onContextLost = (event: Event) => {
      event.preventDefault();
      clearTimeout(rebuild);
      rebuild = window.setTimeout(() => setGeneration((g) => g + 1), 500);
    };
    renderer.domElement.addEventListener("webglcontextlost", onContextLost);
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 1.5));
    renderer.setClearColor(0x000000, 0);
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.0;
    renderer.domElement.style.display = "block";
    el.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    const pmrem = new THREE.PMREMGenerator(renderer);
    const env = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
    scene.environment = env;
    scene.environmentIntensity = 0.3;              // reflets discrets : le modèle reste en métal sombre
    jetables.push(pmrem, env);

    const camera = new THREE.PerspectiveCamera(32, 1, 0.05, 50);
    camera.position.set(0, 0.55, 4.1);
    camera.lookAt(0, -0.05, 0);

    // lumières : clé froide en haut à droite, contre-jour vert Matrix, lueur rouge de l'œil central
    scene.add(new THREE.HemisphereLight("#cfe9dc", "#020403", 0.35));
    const cle = new THREE.DirectionalLight("#eef6f2", 1.6);
    cle.position.set(2.5, 3, 4);
    scene.add(cle);
    const contre = new THREE.DirectionalLight("#3dff7f", 0.9);
    contre.position.set(-3, 1.5, -3);
    scene.add(contre);

    const pivot = new THREE.Group();           // balancement et flottement
    scene.add(pivot);
    const lueur = new THREE.PointLight("#ff2414", 2, 2.2, 1.5);
    lueur.position.copy(OEIL).add(new THREE.Vector3(0, 0, 0.25));
    pivot.add(lueur);

    const composer = new EffectComposer(renderer);
    composer.addPass(new RenderPass(scene, camera));
    const bloom = new UnrealBloomPass(new THREE.Vector2(512, 512), 0.9, 0.4, 0.92);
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

    const emissifs: THREE.MeshStandardMaterial[] = [];
    const temps = { value: 0 };
    new GLTFLoader().load(URL_SENTINELLE, (gltf) => {
      if (!vivant) return;
      const modele = gltf.scene;
      // normalisation : centré, rayon ~1
      const boite = new THREE.Box3().setFromObject(modele);
      const centre = boite.getCenter(new THREE.Vector3()), dim = boite.getSize(new THREE.Vector3());
      const k = 2 / Math.max(dim.x, dim.y, dim.z);
      modele.position.copy(centre).multiplyScalar(-k);
      modele.scale.setScalar(k);
      modele.traverse((o) => {
        const m = (o as THREE.Mesh).material as THREE.MeshStandardMaterial | undefined;
        if (!m || !(o as THREE.Mesh).isMesh) return;
        // texture mate du modèle → métal sombre à reflets
        m.metalness = 0.4; m.roughness = 0.5;
        const masque = m.map ? masqueYeux(m.map) : null;
        if (masque) {
          m.emissiveMap = masque; m.emissive = new THREE.Color("#ff2a10"); m.emissiveIntensity = 2;
          emissifs.push(m); jetables.push(masque);
        }
        ondulerTentacules(m, temps);
        m.needsUpdate = true;
        jetables.push(m, (o as THREE.Mesh).geometry);
        if (m.map) jetables.push(m.map);
      });
      pivot.add(modele);
      setVisible(true);
    }, undefined, () => { if (vivant) echec.current(); });

    const horloge = new THREE.Clock();
    let raf = 0;
    const boucle = () => {
      if (!vivant) return;   // démontée : plus aucun rendu (dispose() fait, un rendu de plus réallouait des textures détruites : erreurs WebGL)
      raf = requestAnimationFrame(boucle);
      const t = horloge.getElapsedTime();
      temps.value = t;
      // de trois quarts (0.35 rad) avec un balancement de ±0.3 rad : jamais au-delà de ~40° de la face
      pivot.rotation.set(0.12 + Math.sin(t * 0.6) * 0.03, 0.35 + Math.sin(t * 0.35) * 0.3, Math.sin(t * 0.5) * 0.04);
      pivot.position.set(Math.sin(t * 0.35) * 0.06, Math.sin(t * 0.9) * 0.07, 0);
      // yeux : respiration lente et éclat bref de temps en temps
      const pulse = 1.6 + Math.sin(t * 2.4) * 0.7 + (Math.sin(t * 0.7) > 0.97 ? 1.2 : 0);
      for (const m of emissifs) m.emissiveIntensity = pulse;
      lueur.intensity = 1.2 + pulse * 0.9;
      composer.render();
    };
    boucle();

    return () => {
      vivant = false;
      clearTimeout(rebuild); renderer.domElement.removeEventListener("webglcontextlost", onContextLost);
      cancelAnimationFrame(raf);
      obs.disconnect();
      composer.dispose();
      bloom.dispose();
      jetables.forEach((o) => o.dispose());
      renderer.dispose();
      renderer.domElement.remove();
    };
  }, [generation]);

  return <div ref={hote} style={{ position: "absolute", inset: 0, opacity: visible ? 1 : 0, transition: "opacity 1.6s ease-out" }} />;
}
