/* L'orbe de la vue Veille (lot 1, docs/claude/handoff/2026-12-21-veille-orbe/PROMPT.md), d'après la maquette
 * orbe-veille.html : le nuage de l'orbe de Jarvis (même shader, houle.ts), d'où sortent les menaces en faisceaux. Deux
 * états : la vue d'ensemble (on la fait tourner au doigt) et la plongée vers une menace (le nuage s'ouvre, la menace vient
 * en face, sa fiche s'affiche). Ici, rien que la 3D : les étiquettes et la fiche sont dans VeilleVue, qui reçoit à chaque
 * image où se trouvent les têtes des faisceaux à l'écran. */
import * as THREE from "three";
import { FORME_ETAT, HOULE_GLSL, NUAGE_FRAGMENT, NUAGE_VERTEX, ONDES, fibonacci, houle, souffle, versForme } from "@/components/hud/houle";
import { COULEUR, type Menace } from "./types";

export const TETE = 0.46;   // la hauteur d'un faisceau au-dessus de la surface

export type Projection = { id: string; x: number; y: number; z: number; ne: number };
export type Image = { projections: Projection[]; choisie: Projection | null; plonge: number; t: number; L: number; H: number };
/** Ce qu'il faut d'un analyseur audio : celui du HUD n'est pas toujours un AnalyserNode. */
export type Analyseur = { frequencyBinCount: number; getByteFrequencyData(arr: Uint8Array): void };
export type Rappels = { image: (i: Image) => void; vide: () => void; perdu: () => void };
export type OrbeVeille = {
  poser: (menaces: Menace[]) => void;
  choisir: (id: string | null) => void;
  onde: (id: string, energie?: number) => void;
  viser: (id: string) => void;
  voix: (analyser: Analyseur | null) => void;
  etat: (etat: string) => void;   // idle, listening, thinking, speaking : la forme visée (§7)
  detruire: () => void;
};

type Place = { dir: THREE.Vector3; pieds: THREE.Vector3[]; ne: number; rang: number; seme: number };

const ADDITIF = { transparent: true, depthTest: false, depthWrite: false, blending: THREE.CustomBlending,
  blendSrc: THREE.OneFactor, blendDst: THREE.OneFactor } as const;   // toile prémultipliée : on ajoute de la lumière au HUD

// Têtes, pieds et rayons se posent sur la même houle que le nuage, et poussent en naissant.
const COMMUN = HOULE_GLSL + `
attribute vec3 couleur; attribute float haut, ne;
uniform float px;
varying vec3 c; varying float a;
vec4 poser(){
  vec3 d = normalize(position);
  float g = clamp((t - ne)*1.4, 0., 1.); g = 1. - pow(1. - g, 3.);
  vec4 m = modelViewMatrix*vec4(d*(1.03 + houle(d) + haut*g), 1.);
  vec3 n = normalize(normalMatrix*d);
  c = couleur; a = g*mix(.22, 1., smoothstep(-.35, .25, dot(n, normalize(-m.xyz))));
  return m;
}`;
const POINTS_V = COMMUN + `
attribute float gros; varying float g;
void main(){ vec4 m = poser(); g = gros; gl_Position = projectionMatrix*m;
  gl_PointSize = clamp(px*mix(.05, .13, gros)/-m.z, 7., px*.09); }`;
const POINTS_F = `
varying vec3 c; varying float a, g;
void main(){
  vec2 q = gl_PointCoord - .5; float r = length(q), s;
  if (g > .5) s = smoothstep(.07, .0, abs(r - .3)) + smoothstep(.13, .05, r) + .35*smoothstep(.5, .2, r);   // la tête : un anneau
  else { float k = max(abs(q.x), abs(q.y)); s = smoothstep(.06, .0, abs(k - .28)) + .5*smoothstep(.16, .05, k); }   // un pied : un carré
  float al = a*s; if (al < .004) discard;
  gl_FragColor = vec4(c*1.2*al, 0.);
}`;
const LIGNES_V = COMMUN + `void main(){ gl_Position = projectionMatrix*poser(); }`;
const LIGNES_F = `varying vec3 c; varying float a; void main(){ gl_FragColor = vec4(c*a*.72, 0.); }`;

/** Un tirage reproductible par menace : ses pieds ne bougent pas d'un état à l'autre. */
function graine(id: string) {
  let s = 7;
  for (const ch of id) s = (s * 31 + ch.charCodeAt(0)) % 2147483647;
  s = s || 7;
  return () => { s = (s * 16807) % 2147483647; return s / 2147483647; };
}

/** L'axe d'une menace : les rangs se répartissent en spirale, comme dans la maquette. */
function placer(id: string, rang: number, nb: number, ne: number): Place {
  const y = 0.82 - ((rang * 0.618) % 1) * 1.6, a = rang * 2.4 + 0.5, r = Math.sqrt(Math.max(0, 1 - y * y));
  const dir = new THREE.Vector3(Math.cos(a) * r, y, Math.sin(a) * r).normalize(), alea = graine(id);
  const pieds = Array.from({ length: nb }, () =>
    dir.clone().add(new THREE.Vector3(alea() - 0.5, alea() - 0.5, alea() - 0.5).multiplyScalar(1.05)).normalize());
  return { dir, pieds, ne, rang, seme: nb };
}

function nuage(uniforms: Record<string, THREE.IUniform>) {
  const n = window.innerWidth < 860 ? 20000 : 42000, h = new Float32Array(n);
  for (let i = 0; i < n; i++) h[i] = Math.random();
  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.BufferAttribute(fibonacci(n), 3));
  geo.setAttribute("h", new THREE.BufferAttribute(h, 1));
  const pts = new THREE.Points(geo, new THREE.ShaderMaterial({ uniforms, vertexShader: NUAGE_VERTEX, fragmentShader: NUAGE_FRAGMENT, ...ADDITIF }));
  pts.frustumCulled = false;
  return pts;
}

/** Les faisceaux de toutes les menaces, en deux objets : les rayons (lignes) et les têtes avec leurs pieds (points). */
function faisceaux(menaces: Menace[], places: Map<string, Place>, uniforms: Record<string, THREE.IUniform>) {
  const P: number[] = [], PC: number[] = [], PH: number[] = [], PN: number[] = [], PG: number[] = [];
  const L: number[] = [], LC: number[] = [], LH: number[] = [], LN: number[] = [];
  for (const m of menaces) {
    const pl = places.get(m.id);
    if (!pl) continue;
    const c = new THREE.Color(COULEUR[m.etat]), k = [c.r, c.g, c.b], rayon = m.etat === "traitee" ? k : [1, 0.62, 0.24];
    P.push(...pl.dir.toArray()); PC.push(...k); PH.push(TETE); PN.push(pl.ne); PG.push(1);
    for (const q of pl.pieds) {
      P.push(...q.toArray()); PC.push(...k); PH.push(0); PN.push(pl.ne); PG.push(0);
      L.push(...pl.dir.toArray(), ...q.toArray()); LC.push(...rayon, ...rayon); LH.push(TETE, 0); LN.push(pl.ne, pl.ne);
    }
  }
  const geo = (p: number[], c: number[], h: number[], n: number[]) => {
    const g = new THREE.BufferGeometry(), at = (k: string, v: number[], s: number) => g.setAttribute(k, new THREE.Float32BufferAttribute(v, s));
    at("position", p, 3); at("couleur", c, 3); at("haut", h, 1); at("ne", n, 1);
    return g;
  };
  const gp = geo(P, PC, PH, PN);
  gp.setAttribute("gros", new THREE.Float32BufferAttribute(PG, 1));
  const lignes = new THREE.LineSegments(geo(L, LC, LH, LN), new THREE.ShaderMaterial({ uniforms, vertexShader: LIGNES_V, fragmentShader: LIGNES_F, ...ADDITIF }));
  const points = new THREE.Points(gp, new THREE.ShaderMaterial({ uniforms, vertexShader: POINTS_V, fragmentShader: POINTS_F, ...ADDITIF }));
  for (const o of [lignes, points]) o.frustumCulled = false;
  return [lignes, points] as const;
}

/** Les gestes : faire tourner l'orbe au doigt en vue d'ensemble ; un simple toucher pendant la plongée revient à l'ensemble. */
function gestes(toile: HTMLCanvasElement, etat: { lacet: number; tangage: number; vit: number; prise: boolean; plonge: () => boolean }, vide: () => void) {
  let prise: [number, number] | null = null, bouge = 0;
  const bas = (e: PointerEvent) => { prise = [e.clientX, e.clientY]; bouge = 0; etat.prise = true; toile.setPointerCapture(e.pointerId); };
  const glisse = (e: PointerEvent) => {
    if (!prise) return;
    const dx = e.clientX - prise[0], dy = e.clientY - prise[1];
    prise = [e.clientX, e.clientY]; bouge += Math.abs(dx) + Math.abs(dy);
    if (!etat.plonge()) { etat.lacet += dx * 0.006; etat.tangage = Math.max(-0.9, Math.min(0.9, etat.tangage + dy * 0.004)); etat.vit = dx * 0.006; }
  };
  const haut = (e: PointerEvent) => { if (prise && bouge < 6 && etat.plonge() && e.type === "pointerup") vide(); prise = null; etat.prise = false; };
  toile.addEventListener("pointerdown", bas);
  toile.addEventListener("pointermove", glisse);
  toile.addEventListener("pointerup", haut);
  toile.addEventListener("pointercancel", haut);
  return () => {
    toile.removeEventListener("pointerdown", bas); toile.removeEventListener("pointermove", glisse);
    toile.removeEventListener("pointerup", haut); toile.removeEventListener("pointercancel", haut);
  };
}

/** Le niveau de la voix de Jarvis (0 à 1, lissé) : l'orbe de veille remplace la sienne, elle respire avec elle. */
function niveauVoix() {
  let an: Analyseur | null = null, data: Uint8Array | null = null, env = 0, brut = 0, avant = 0;
  return {
    brancher: (a: Analyseur | null) => { an = a; },
    lire: (dt: number) => {
      let cible = 0;
      if (an) {
        if (!data || data.length !== an.frequencyBinCount) data = new Uint8Array(an.frequencyBinCount);
        an.getByteFrequencyData(data);
        let s = 0;
        for (let i = 0; i < data.length; i++) s += data[i];
        cible = Math.min(0.85, (s / Math.max(1, data.length) / 255) * 1.9);
      }
      avant = brut; brut = cible;
      env += (cible - env) * (1 - Math.exp(-dt * (cible > env ? 30 : 4)));
      return env;
    },
    /** Une syllabe vient de partir : la force de son onde, sinon 0. */
    syllabe: () => (brut - avant > 0.055 && brut > 0.08 ? Math.min(0.09, 0.045 + brut * 0.06) : 0),
  };
}

const CALME = () => !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

/** La scène : le nuage, les faisceaux, la caméra et la boucle d'images. Chaque méthode fait une chose. */
class Orbe implements OrbeVeille {
  private rendu: THREE.WebGLRenderer;
  private scene = new THREE.Scene();
  private cam = new THREE.PerspectiveCamera(42, 1, 0.05, 40);
  private monde = new THREE.Group();
  private uniforms: Record<string, THREE.IUniform> = {
    t: { value: 0 }, energie: { value: 0 }, plisForce: { value: 1 }, forme: { value: 0 }, px: { value: 1 }, plonge: { value: 0 }, uLight: { value: 0 },
    ondeDir: { value: Array.from({ length: ONDES }, () => new THREE.Vector3(0, 1, 0)) },
    onde: { value: Array(ONDES).fill(9) }, ondeAmp: { value: Array(ONDES).fill(0) },
  };
  private corps: THREE.Points;
  private places = new Map<string, Place>();
  private liste: Menace[] = [];
  private objets: readonly THREE.Object3D[] = [];
  private choisie: string | null = null;
  private premierePose = true;
  private rangs = 0;
  private g = { lacet: 0.3, tangage: 0.12, vit: 0, prise: false, plonge: () => !!this.choisie };
  private ondes = Array.from({ length: ONDES }, () => ({ angle: 9, amp: 0, vitesse: 1.5 }));
  private evenement = 0;   // l'énergie d'un événement (une menace arrive), qui retombe
  private voixNiveau = niveauVoix();
  private formeEtat = 0;   // la forme visée par l'état de Jarvis
  private recharge = 0;
  private calme = CALME();
  private L = 1;
  private H = 1;
  private premier = true;
  private v = { qLibre: new THREE.Quaternion(), qVise: new THREE.Quaternion(), eu: new THREE.Euler(), p: new THREE.Vector3(),
    oeil: new THREE.Vector3(0, 0, 5), but: new THREE.Vector3(), o1: new THREE.Vector3(), b1: new THREE.Vector3() };
  private raf = 0;
  private arretee = false;
  private avant = performance.now();
  private attente = 0;
  private finGestes: () => void;
  private ro: ResizeObserver;
  private perte: (e: Event) => void;
  private visibilite: () => void;

  constructor(private toile: HTMLCanvasElement, private rappels: Rappels) {
    this.rendu = new THREE.WebGLRenderer({ canvas: toile, antialias: false, alpha: true, premultipliedAlpha: true, powerPreference: "high-performance" });
    this.rendu.setClearColor(0x000000, 0);
    this.perte = (e) => { e.preventDefault(); rappels.perdu(); };
    toile.addEventListener("webglcontextlost", this.perte);
    this.scene.add(this.monde);
    this.corps = nuage(this.uniforms);
    this.monde.add(this.corps);
    this.finGestes = gestes(toile, this.g, rappels.vide);
    this.ro = new ResizeObserver(() => this.taille());
    this.ro.observe(toile.parentElement || toile);
    this.taille();
    this.visibilite = () => {
      cancelAnimationFrame(this.raf);
      if (!document.hidden && !this.arretee) { this.avant = performance.now(); this.raf = requestAnimationFrame(this.image); }
    };
    document.addEventListener("visibilitychange", this.visibilite);
    this.raf = requestAnimationFrame(this.image);
  }

  poser(menaces: Menace[]) {
    this.liste = menaces.filter((m) => m.etat !== "ecartee");
    const t = this.uniforms.t.value as number;
    for (const m of this.liste) {
      const nb = Math.max(1, Math.min(24, m.signaux.length)), pl = this.places.get(m.id);
      if (!pl) this.places.set(m.id, placer(m.id, this.rangs++, nb, this.premierePose ? -99 : t + 0.35));
      else if (pl.seme !== nb) this.places.set(m.id, placer(m.id, pl.rang, nb, pl.ne));
    }
    this.premierePose = false;
    this.jeter(this.objets);
    this.objets = faisceaux(this.liste, this.places, this.uniforms);
    for (const o of this.objets) this.monde.add(o);
  }

  choisir(id: string | null) { this.choisie = id && this.places.has(id) ? id : null; }
  voix(a: Analyseur | null) { this.voixNiveau.brancher(a); }
  etat(e: string) { this.formeEtat = FORME_ETAT[e as keyof typeof FORME_ETAT] ?? 0; }

  private lancer(dir: THREE.Vector3, amp: number, vitesse: number) {
    const i = this.ondes.reduce((k, o, j) => (o.amp < this.ondes[k].amp ? j : k), 0);
    Object.assign(this.ondes[i], { angle: 0, amp, vitesse });
    (this.uniforms.ondeDir.value as THREE.Vector3[])[i].copy(dir);
  }

  /** Une onde part de la menace et traverse l'orbe. */
  onde(id: string, energie = 0) {
    const pl = this.places.get(id);
    if (!pl) return;
    this.lancer(pl.dir, 0.22, 1.5);
    this.evenement = Math.max(this.evenement, energie);
  }

  /** L'orbe tourne pour montrer la menace. */
  viser(id: string) {
    const pl = this.places.get(id);
    if (pl) { this.g.lacet = -Math.atan2(pl.dir.x, pl.dir.z) + 0.55; this.g.tangage = 0.1; this.g.vit = 0; }
  }

  detruire() {
    this.arretee = true;
    cancelAnimationFrame(this.raf);
    document.removeEventListener("visibilitychange", this.visibilite);
    this.toile.removeEventListener("webglcontextlost", this.perte);
    this.finGestes(); this.ro.disconnect();
    this.jeter([...this.objets, this.corps]);
    this.rendu.dispose();
  }

  private jeter(objets: readonly THREE.Object3D[]) {
    for (const o of objets) { this.monde.remove(o); const x = o as THREE.Points; x.geometry.dispose(); (x.material as THREE.Material).dispose(); }
  }

  private taille() {
    const r = (this.toile.parentElement || this.toile).getBoundingClientRect(), d = Math.min(window.devicePixelRatio || 1, 2);
    this.L = Math.max(1, r.width); this.H = Math.max(1, r.height);
    this.rendu.setPixelRatio(d); this.rendu.setSize(this.L, this.H, false);
    this.cam.aspect = this.L / this.H; this.cam.updateProjectionMatrix();
    this.uniforms.px.value = this.H * d;
  }

  private image = (ms: number) => {
    if (this.arretee) return;
    this.raf = requestAnimationFrame(this.image);
    const dt = Math.min(0.05, Math.max(0, (ms - this.avant) / 1000));
    this.avant = ms;
    this.attente += dt;
    const vif = this.avancer(dt);
    if (!vif && this.attente < 1 / 30 - 0.004) return;   // rien ne presse : 30 images/s suffisent
    const pas = this.attente;
    this.attente = 0;
    this.cadrer(pas);
    this.rappels.image(this.projeter());
    this.rendu.render(this.scene, this.cam);
  };

  /** Le temps, l'énergie, les ondes et la plongée avancent ; vrai si quelque chose bouge vite (pas d'économie). */
  private avancer(dt: number) {
    const u = this.uniforms, v = this.voixNiveau.lire(dt);
    this.evenement *= Math.exp(-dt * 0.9);
    if (this.evenement < 0.003) this.evenement = 0;   // 0 net : sans lui, l'orbe ne redeviendrait jamais une sphère exacte
    const energie = Math.max(this.evenement, v);
    u.energie.value = energie;
    u.plisForce.value = 1 + v;
    const t = (u.t.value as number) + dt * (this.calme ? 0.15 : 0.55 + energie * 0.5);
    u.t.value = t;
    // Règle du §7 : une sphère exacte au repos. La voix de samir (écoute), la réflexion, la voix de Jarvis (parole) et une
    // alerte la déforment, comme l'orbe de Jarvis ; elle revient à la sphère dès que tout se tait.
    const cibleForme = Math.max(this.formeEtat, Math.min(1, this.evenement * 1.3)), pl = u.plonge.value as number;
    const syllabe = this.voixNiveau.syllabe();
    this.recharge -= dt;
    if (this.formeEtat > 0 && syllabe > 0 && this.recharge <= 0) {
      this.lancer(this.v.p.randomDirection(), syllabe, 3);
      this.recharge = 0.1;
    }
    u.forme.value = versForme(u.forme.value as number, cibleForme, dt);
    const ronde = cibleForme === 0 && pl < 0.01 && !this.choisie;
    let actif = false;
    this.ondes.forEach((o, i) => {
      if (o.amp > 0) {
        o.angle += dt * o.vitesse;
        if (ronde) o.amp *= Math.exp(-dt * 5);   // au repos, les ondes qui courent s'éteignent
        if (o.angle > Math.PI + 0.5 || o.amp < 0.003) { o.angle = 9; o.amp = 0; } else actif = true;
      }
      (u.onde.value as number[])[i] = o.angle; (u.ondeAmp.value as number[])[i] = o.amp;
    });
    const cible = this.choisie ? 1 : 0;
    u.plonge.value = pl + (cible - pl) * (1 - Math.exp(-dt * 2.6));
    this.monde.scale.setScalar(souffle(t));   // elle respire en restant ronde
    const naissance = [...this.places.values()].some((x) => t < x.ne + 1);
    return actif || naissance || this.g.prise || Math.abs(cible - pl) > 0.01 || energie > 0.08 || (u.forme.value as number) > 0;
  }

  /** La caméra : la vue d'ensemble, ou la menace choisie amenée en face, à gauche de sa fiche. */
  private cadrer(dt: number) {
    const { g, v, cam } = this, pl = this.choisie ? this.places.get(this.choisie) : undefined, etroit = this.L < 861;
    if (!pl) { g.lacet += g.vit + (this.calme || g.prise ? 0 : dt * 0.09); g.vit *= 0.93; }
    v.eu.set(g.tangage, g.lacet, 0); v.qLibre.setFromEuler(v.eu);
    if (pl) {
      v.qVise.setFromUnitVectors(pl.dir, v.p.set(-0.35, 0.62, 0.7).normalize());
      v.b1.set(etroit ? -0.35 : 0.25, etroit ? 0.28 : 0.55, 0.45); v.o1.set(etroit ? -0.35 : 0.3, etroit ? 0.45 : 0.7, etroit ? 4.2 : 3.3);
    } else {
      const z = etroit ? Math.max(5.3, (4.1 / Math.min(cam.aspect, 1)) * 0.72) : 4.6;
      v.b1.set(0, etroit ? -0.28 : 0, 0); v.o1.set(0, v.b1.y, z);
    }
    const f = this.premier ? 1 : 1 - Math.exp(-dt * 3);
    this.premier = false;
    this.monde.quaternion.slerp(pl ? v.qVise : v.qLibre, pl ? f : Math.min(1, f * 2.5));
    v.oeil.lerp(v.o1, f); v.but.lerp(v.b1, f); cam.position.copy(v.oeil); cam.lookAt(v.but);
    this.monde.updateMatrixWorld(); cam.updateMatrixWorld();
  }

  /** Où sont les têtes à l'écran : VeilleVue y pose les étiquettes et le trait vers la fiche. */
  private projeter(): Image {
    const u = this.uniforms, t = u.t.value as number, e = u.energie.value as number, f = u.forme.value as number, p = this.v.p;
    let sel: Projection | null = null;
    const projections = this.liste.flatMap((m) => {
      const pl = this.places.get(m.id);
      if (!pl) return [];
      p.copy(pl.dir).multiplyScalar((1.03 + TETE + houle(pl.dir, t, e, f)) * this.monde.scale.x).applyQuaternion(this.monde.quaternion);
      const z = p.z;
      p.project(this.cam);
      const pr = { id: m.id, x: ((p.x + 1) * this.L) / 2, y: ((1 - p.y) * this.H) / 2, z, ne: pl.ne };
      if (m.id === this.choisie) sel = pr;
      return [pr];
    });
    return { projections, choisie: sel, plonge: this.uniforms.plonge.value as number, t, L: this.L, H: this.H };
  }
}

export function creerOrbeVeille(toile: HTMLCanvasElement, rappels: Rappels): OrbeVeille {
  return new Orbe(toile, rappels);
}
