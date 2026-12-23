/**
 * Le moteur des vues de famille (22/12). UNE seule transition, partout (samir) : la matière jaillit en traînée, se pose, puis le verre prend et les
 * mots arrivent ; pour quitter, tout est aspiré et rentre dans l'orbe. Une vue ne sait pas faire autrement : c'est écrit ici, pas chez elle.
 * Repère : une scène de 1600 × 1000, centrée, qui tient dans n'importe quel écran ; « px » passe de cette scène au monde en trois dimensions.
 */
import * as THREE from "three";
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js";

export { THREE };
export type V3 = THREE.Vector3;
export const V = (x: number, y: number, z = 0) => new THREE.Vector3(x, y, z);
export const borne = (x: number, a = 0, b = 1) => Math.max(a, Math.min(b, x)), mix = (a: number, b: number, k: number) => a + (b - a) * k, lisse = (x: number) => { const u = borne(x); return u * u * (3 - 2 * u); };
/** Un point de la scène (1600 × 1000) dans le monde. */
export const px = (x: number, y: number, z = 0) => V((x / 1600 - 0.5) * 11.968, (0.5 - y / 1000) * 7.48, z);
let graine = 7; export const rnd = () => ((graine = (graine * 16807) % 2147483647) - 1) / 2147483646;

type U = Record<string, THREE.IUniform>;
const FON = `uniform float uT, uPx; uniform vec3 uVers;
vec3 degrade(float y) { return y > 0. ? mix(vec3(.56,.38,1.), vec3(.35,.84,1.), clamp(y,0.,1.)) : mix(vec3(.56,.38,1.), vec3(1.,.5,.42), clamp(-y,0.,1.)); }
float doux(float x) { x = clamp(x,0.,1.); return x*x*x*(x*(x*6.-15.)+10.); }
vec3 teinte(vec3 c, float rouge, float or) { c = mix(c, vec3(1.,.74,.38) * (.75 + .5 * dot(c, vec3(.33))), or); return mix(c, vec3(1.,.2,.17), rouge); }`;
const MEL = { transparent: true, depthWrite: false, depthTest: false, blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneMinusSrcAlphaFactor } as const;
const GRAIN = `varying float vA; varying vec3 vC; void main() { float d = length(gl_PointCoord - .5) * 2., a = smoothstep(1., .2, d) * vA; if (a < .01) discard; gl_FragColor = vec4(vC * a, a); }`;
/** Les volumes de base ; les six derniers nombres : place (x, y, z) puis rotation. */
type P6 = [number?, number?, number?, number?, number?, number?];
const T = (g: THREE.BufferGeometry, ...[x = 0, y = 0, z = 0, rx = 0, ry = 0, rz = 0]: P6) => { g.rotateX(rx); g.rotateY(ry); g.rotateZ(rz); g.translate(x, y, z); return g; };
export const boite = (w: number, h: number, d: number, ...p: P6) => T(new THREE.BoxGeometry(w, h, d), ...p), cyl = (r: number, h: number, n = 40, ...p: P6) => T(new THREE.CylinderGeometry(r, r, h, n), ...p), tore = (r: number, e: number, ...p: P6) => T(new THREE.TorusGeometry(r, e, 8, 64), ...p), boule = (r: number, ...p: P6) => T(new THREE.SphereGeometry(r, 28, 18), ...p);

function semer(geos: THREE.BufferGeometry[], n: number, bords: number) {
  const aire: number[] = [], tri: V3[][] = [], seg: V3[][] = [], lon: number[] = []; let S = 0, L = 0; const a = V(0, 0), b = V(0, 0), c = V(0, 0);
  for (const g0 of geos) { const g = g0.index ? g0.toNonIndexed() : g0, p = g.attributes.position; for (let i = 0; i < p.count; i += 3) { a.fromBufferAttribute(p, i); b.fromBufferAttribute(p, i + 1); c.fromBufferAttribute(p, i + 2); const s = b.clone().sub(a).cross(c.clone().sub(a)); S += s.length() / 2; aire.push(S); tri.push([a.clone(), b.clone(), c.clone(), s.normalize()]); } const e = new THREE.EdgesGeometry(g, 26).attributes.position; for (let i = 0; i < e.count; i += 2) { a.fromBufferAttribute(e, i); b.fromBufferAttribute(e, i + 1); L += a.distanceTo(b); lon.push(L); seg.push([a.clone(), b.clone()]); } }
  const cher = (t: number[], x: number) => { let i = 0, j = t.length - 1; while (i < j) { const m = (i + j) >> 1; if (t[m] < x) i = m + 1; else j = m; } return i; }, P: number[] = [], N: number[] = [], F: number[] = [];
  for (let k = 0; k < n; k++) { if (L && rnd() < bords) { const s = seg[cher(lon, rnd() * L)], u = rnd(); P.push(mix(s[0].x, s[1].x, u), mix(s[0].y, s[1].y, u), mix(s[0].z, s[1].z, u)); N.push(0, 0, 0); F.push(1.25); } else { const t = tri[cher(aire, rnd() * S)]; let u = rnd(), v = rnd(); if (u + v > 1) { u = 1 - u; v = 1 - v; } a.copy(t[0]).addScaledVector(b.copy(t[1]).sub(t[0]), u).addScaledVector(c.copy(t[2]).sub(t[0]), v); P.push(a.x, a.y, a.z); N.push(t[3].x, t[3].y, t[3].z); F.push(0.42); } }
  return { P, N, F };
}

/** Ce que porte une vue : des points (et leur verre) qu'on place, qu'on éclaire et qu'on fait naître. `r` : son retard sur les autres. */
export type Corps = { o: THREE.Object3D; u: U; r: number };
export type Moteur = ReturnType<typeof creerMoteur>;

/** Un seul moteur pour toute la page : une carte graphique, une toile, qui passe d'une vue à l'autre sans rien recompiler. */
let unique: Moteur | null = null;
export const moteur = () => (unique ??= creerMoteur());

function creerMoteur() {
  const R = new THREE.WebGLRenderer({ antialias: true, alpha: true, powerPreference: "high-performance" }), cam = new THREE.PerspectiveCamera(28, 1.6, 0.1, 100), dpr = Math.min(window.devicePixelRatio || 1, 1.5); cam.position.z = 15; R.setPixelRatio(dpr); R.setClearColor(0, 0);
  // uDe : d'où la matière sort ; uVers : l'orbe, où elle rentre ; uAsp : l'aspiration, de 0 à 1.
  const G: U = { uT: { value: 0 }, uPx: { value: 1.75 * dpr }, uVers: { value: V(0, -2.86) }, uAsp: { value: 0 }, uDe: { value: V(0, -2.86) } };
  let W = 1600, H = 1000, e = 1, scene = new THREE.Scene();
  const nuageDe = (P: number[], { N, F, D, R: ray = 1, taille = 1, plus = "", de }: { N?: number[]; F?: number[]; D?: number[]; R?: number; taille?: number; plus?: string; de?: V3 } = {}): Corps => {
    const n = P.length / 3, g = new THREE.BufferGeometry(), A = (k: string, v: ArrayLike<number>, s: number) => g.setAttribute(k, new THREE.Float32BufferAttribute(v, s)); A("position", P, 3); A("aN", N || new Float32Array(n * 3), 3); A("aF", F || new Float32Array(n).fill(1), 1); A("aD", D || new Float32Array(n), 1); A("aG", Array.from({ length: n * 4 }, rnd), 4);
    const u: U = { ...G, ...(de ? { uDe: { value: de } } : {}), uNe: { value: 0 }, uR: { value: ray }, uEcl: { value: 1 }, uRouge: { value: 0 }, uOr: { value: 0 }, uTaille: { value: taille }, uX: { value: 0 } };
    const m = new THREE.ShaderMaterial({ ...MEL, uniforms: u, vertexShader: `${FON} attribute vec3 aN; attribute float aF, aD; attribute vec4 aG; uniform float uNe, uR, uEcl, uRouge, uOr, uTaille, uX, uAsp; uniform vec3 uDe; ${plus.includes("//H") ? plus.split("//H")[0] : ""} varying float vA; varying vec3 vC;
      void main() { vec3 pos = position; float aa = 1.; ${plus.includes("//H") ? plus.split("//H")[1] : plus}
        vec4 w = modelMatrix * vec4(pos, 1.); vec3 o = modelMatrix[3].xyz, ax = normalize(aG.yzw - .5 + .001);
        float va = doux(uNe * 1.8 - aG.x * .8), vol = sin(va * 3.1416); vec3 d = w.xyz - uDe, tour = cross(vec3(0., 0., 1.), normalize(d + .001)); vec3 p = mix(uDe + ax * (.25 + .45 * aG.y), w.xyz, va) + (tour * length(d) * .2 * (.5 + aG.y) + ax * .32) * vol;
        float vb = doux(uAsp * 1.7 - aG.x * .7), voi = sin(vb * 3.1416); vec3 q = uVers - p, tq = cross(vec3(0., 0., 1.), normalize(q + .001)); p = mix(p, uVers + ax * .22, vb) + tq * length(q) * .24 * voi;
        float s = length(modelMatrix[0].xyz); vec4 c = viewMatrix * vec4(p, 1.); float l = 1.; if (length(aN) > .1) { vec3 n = normalize(mat3(viewMatrix) * mat3(modelMatrix) * aN); l = .45 + .8 * pow(1. - abs(n.z), 1.6); }
        vC = teinte(mix(degrade((p.y - o.y) / (uR * s)), vec3(.9,.96,1.), .2 + .2 * aF), uRouge, uOr); vA = clamp(aF * l * aa * uEcl * (1. + .5 * (vol + voi)) * smoothstep(0., .06, uNe) * mix(.1, 1., smoothstep(0., .3, va)) * smoothstep(1., .8, vb), 0., 1.);
        gl_Position = projectionMatrix * c; gl_PointSize = uPx * uTaille * (1.1 + .8 * aG.y) * 15. / -c.z; }`, fragmentShader: GRAIN });
    const o = new THREE.Points(g, m); o.frustumCulled = false; o.renderOrder = 3; return { o, u, r: 0 };
  };
  const objetDe = (geos: THREE.BufferGeometry[], n = 6000, { bords = 0.62, R: ray = 1, verre = 1, de }: { bords?: number; R?: number; verre?: number; de?: V3 } = {}): Corps => {
    const s = semer(geos, n, bords), g = new THREE.Group(), p = nuageDe(s.P, { N: s.N, F: s.F, R: ray, de }); g.add(p.o);
    if (verre) { const v = new THREE.Mesh(mergeGeometries(geos.map((x) => { const y = x.index ? x.toNonIndexed() : x; Object.keys(y.attributes).forEach((k) => k !== "position" && k !== "normal" && y.deleteAttribute(k)); return y; })), new THREE.ShaderMaterial({ ...MEL, side: THREE.DoubleSide, uniforms: { ...p.u, uV: { value: verre } }, vertexShader: `varying vec3 vN, vV; varying float vY; uniform float uR; void main() { vec4 w = modelMatrix * vec4(position, 1.); vY = (w.y - modelMatrix[3].y) / (uR * length(modelMatrix[0].xyz)); vec4 c = viewMatrix * w; vN = mat3(viewMatrix) * mat3(modelMatrix) * normal; vV = -c.xyz; gl_Position = projectionMatrix * c; }`,
      fragmentShader: `${FON} uniform float uNe, uEcl, uRouge, uOr, uV, uAsp; varying vec3 vN, vV; varying float vY; void main() { float f = pow(1. - abs(dot(normalize(vN), normalize(vV))), 2.2), k = smoothstep(.7, 1., uNe) * smoothstep(.22, 0., uAsp) * uEcl * uV; vec3 c = teinte(degrade(vY), uRouge, uOr); float a = (.05 + .26 * f + .13 * uRouge) * k; gl_FragColor = vec4(c * a * 1.25, a * .8); }` })); v.frustumCulled = false; v.renderOrder = 2; g.add(v); }
    return { o: g, u: p.u, r: 0 };
  };
  /** Un courant de lumière le long d'un chemin ; `uA` : jusqu'où il est arrivé. */
  const courantDe = (n = 1400, { large = 0.1, vit = 0.25, plein = 0 } = {}) => {
    const K = 28, P = Array.from({ length: K }, () => V(0, 0)), poser = (l: V3[]) => { const c = new THREE.CatmullRomCurve3(l); for (let i = 0; i < K; i++) c.getPoint(i / (K - 1), P[i]); };
    const g = new THREE.BufferGeometry(); g.setAttribute("position", new THREE.Float32BufferAttribute(new Float32Array(n * 3), 3)); g.setAttribute("aG", new THREE.Float32BufferAttribute(Array.from({ length: n * 4 }, rnd), 4));
    const u: U = { ...G, uP: { value: P }, uA: { value: 0 }, uEcl: { value: 1 }, uL: { value: large }, uV: { value: vit }, uRouge: { value: 0 }, uOr: { value: 0 }, uPlein: { value: plein }, uNe: { value: 1 } };
    const o = new THREE.Points(g, new THREE.ShaderMaterial({ ...MEL, uniforms: u, vertexShader: `${FON} attribute vec4 aG; uniform vec3 uP[${K}]; uniform float uA, uEcl, uL, uV, uRouge, uOr, uPlein, uAsp; varying float vA; varying vec3 vC; vec3 ici(float x) { x = clamp(x, 0., .9999) * ${K - 1}.; int i = int(x); return mix(uP[i], uP[i + 1], fract(x)); }
      void main() { float x = fract(aG.x + uT * uV * (.6 + .8 * aG.y)); vec3 p = ici(x), q = normalize(ici(min(1., x + .02)) - ici(max(0., x - .02)) + .0001), h = normalize(cross(q, vec3(.2, .3, 1.))); float r = (aG.z - .5) * 2., e = uL * (.35 + .65 * sin(x * 3.1416)); p += h * r * abs(r) * e + cross(q, h) * (aG.w - .5) * e + h * sin(x * 9. + aG.w * 6.3 + uT * .8) * e * .45; float vb = doux(uAsp * 1.7 - aG.x * .7); p = mix(p, uVers, vb);
        vA = clamp(step(x, uA) * uEcl * (.25 + .75 * (1. - abs(r))) * smoothstep(0., .04, x) * mix(1., smoothstep(1., .9, x), uPlein) * (.6 + .4 * sin(aG.w * 40. + uT * 3.)) * smoothstep(1., .9, vb), 0., 1.); vC = teinte(mix(mix(vec3(.35,.84,1.), vec3(.62,.42,1.), x), vec3(1.), .25), uRouge, uOr); vec4 c = viewMatrix * vec4(p, 1.); gl_Position = projectionMatrix * c; gl_PointSize = uPx * (1. + 1.2 * aG.y) * 15. / -c.z; }`, fragmentShader: GRAIN })); o.frustumCulled = false; o.renderOrder = 4; return { o, u, r: 0, poser };
  };
  return {
    toile: R.domElement, G, nuage: nuageDe, objet: objetDe, courant: courantDe,
    ajouter: <C extends Corps>(c: C, dans?: THREE.Object3D): C => { (dans || scene).add(c.o); return c; }, groupe: () => { const g = new THREE.Group(); scene.add(g); return g; },
    taille(w: number, h: number) { if (w === W && h === H && e !== 1) return; W = w; H = h; e = Math.min(w / 1600, h / 1000); R.setSize(w, h, false); cam.aspect = w / h; cam.fov = (2 * Math.atan((3.74 * h) / (1000 * e) / 15) * 180) / Math.PI; cam.updateProjectionMatrix(); G.uPx.value = 1.75 * dpr * Math.max(0.75, e); },
    get e() { return e; }, get W() { return W; }, get H() { return H; },
    /** Du monde aux pixels de la page. */
    ecran(v: V3): [number, number] { const p = v.clone().project(cam); return [((p.x + 1) / 2) * W, ((1 - p.y) / 2) * H]; },
    /** De la scène (1600 × 1000) aux pixels de la page, et retour. */
    page: (x: number, y: number): [number, number] => [W / 2 + (x - 800) * e, H / 2 + (y - 500) * e], scene: (X: number, Y: number): [number, number] => [(X - W / 2) / e + 800, (Y - H / 2) / e + 500],
    rendre() { R.render(scene, cam); },
    vider() { scene.traverse((o) => { const m = o as THREE.Mesh; m.geometry?.dispose(); }); scene = new THREE.Scene(); R.clear(); },
  };
}
