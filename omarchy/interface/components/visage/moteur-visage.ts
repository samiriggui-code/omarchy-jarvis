/**
 * Le visage de Jarvis (22/12, samir) : un portrait généré, celui de personne, qui prend la place de l'orbe quand on le demande et qui parle.
 * Une seule image et une grille en relief fendue à la bouche (scripts/visage-qui-parle.py) ; tout le reste est calculé par la carte graphique :
 * mâchoire, lèvres, paupières, regard, sourcils, tête. Il naît des points de l'orbe et y retourne. Repère : x à droite, y vers le BAS, en demi-hauteurs.
 */
import * as THREE from "three";

export type Bouche = { ouvert: number; rond: number; large: number; dents: number };
export type Pose = { bouche: Bouche; oeil: number; regard: [number, number]; sourcils: number; sourire: number; tete: [number, number, number] };
type Reperes = { cadre: number[]; coins: number[][]; bouche: number[]; yeux: { haut: number[][]; bas: number[][]; iris: number[] }[]; sourcils: number[][] };
export type MoteurVisage = Awaited<ReturnType<typeof creerVisage>>;

const N9 = "for (int i = 0; i < 8; i++)";
/** La déformation, commune à la peau et aux points de lumière. */
const CHAIR = `uniform vec4 uB; uniform float uZ, uSourire, uSourcils, uOeil; uniform vec3 uTete; uniform vec2 uM, uC; uniform vec3 uH[18]; uniform vec2 uS[2];
float doux(float a, float b, float x) { return smoothstep(a, b, x); } float cloche(vec2 d, vec2 r) { d /= r; return exp(-dot(d, d)); }
float fente(float x) { float s = clamp((x - uM.x) / uC.x, -1., 1.); return mix(uM.y, uC.y, s * s); }
// uH : pour chaque œil, neuf points (x, haut, bas) de la paupière.
vec2 paupiere(int k, float x, out float la) { vec2 r = vec2(0.); la = 0.; int d = k * 9; ${N9} { vec3 a = uH[d + i], b = uH[d + i + 1]; if (x >= a.x && x <= b.x) { r = mix(a.yz, b.yz, (x - a.x) / (b.x - a.x)); la = 1.; } } return r; }
vec3 tourner(vec3 q, float y) { float w = doux(.66, .36, y); vec3 piv = vec3(0., .5, -.12), r = q - piv; float a = uTete.x * w, b = uTete.y * w, c = uTete.z * w;
  r.xz = mat2(cos(a), -sin(a), sin(a), cos(a)) * r.xz; r.yz = mat2(cos(b), -sin(b), sin(b), cos(b)) * r.yz; r.xy = mat2(cos(c), -sin(c), sin(c), cos(c)) * r.xy; return r + piv; }
vec3 bouger(vec3 p, float bas, out float dansOeil) {
  float x = p.x - uM.x, s = x / uC.x, lent = pow(max(0., 1. - s * s), .62), f = fente(p.x), d = abs(p.y - f), ouv = uB.x; vec3 q = p;
  float g = cloche(vec2(x, p.y - f), vec2(.21, .13)), coin = cloche(vec2(abs(x) - uC.x, p.y - uC.y), vec2(.09, .085));
  if (bas > .5) { float men = exp(-pow(abs(p.x) / .335, 4.)); q.y += ouv * .135 * mix(lent, max(lent, men), doux(0., .1, d)) * doux(.66, .4, p.y); q.z -= ouv * .03 * doux(.05, .2, d) * men; q.y -= uB.w * .012 * lent * doux(.09, 0., d); }
  else { q.y -= (ouv * .02 + uB.w * .01 + uB.z * .006) * lent * doux(.13, 0., d); }
  q.y += ouv * .026 * coin; q.x -= ouv * .13 * x * g; // les joues suivent la mâchoire
  q.x -= uB.y * .42 * x * g; q.z += uB.y * .075 * g; q.y += uB.y * .012 * g * (bas > .5 ? 1. : -1.) * lent;
  float et = uB.z * .16 + uSourire * .13; q.x += et * x * g; q.y -= (uSourire * .034 + uB.z * .008) * coin; q.y -= uSourire * .012 * cloche(vec2(abs(p.x) - .24, p.y + .12), vec2(.13, .12));
  dansOeil = 0.;
  for (int k = 0; k < 2; k++) { float la; vec2 h = paupiere(k, p.x, la); if (la > .5) { float haut = h.y - h.x, fer = uOeil; if (p.y < h.x) q.y += fer * haut * doux(.07, 0., h.x - p.y); else if (p.y <= h.y) { q.y += fer * (h.y - p.y); dansOeil = clamp(min(p.y - h.x, h.y - p.y) / .012, 0., 1.); q.z -= fer * .004; } } q.y -= uSourcils * .03 * cloche(p.xy - uS[k], vec2(.15, .06)); }
  // la tête tourne sur le cou (tourner) ; les épaules restent
  return tourner(q, p.y); }
vec4 voir(vec3 p) { float d = 5. - p.z; return vec4(p.x * uK.x * 5., (-p.y + uK.z) * uK.y * 5., 0., d); }
vec3 degrade(float y) { return y > 0. ? mix(vec3(.56,.38,1.), vec3(.35,.84,1.), clamp(y,0.,1.)) : mix(vec3(.56,.38,1.), vec3(1.,.5,.42), clamp(-y,0.,1.)); }`;
const MEL = { transparent: true, depthTest: false, depthWrite: false } as const;

const lire = async (u: string) => { const r = await fetch(u); if (!r.ok) throw new Error(`${u} ${r.status}`); return r; };
let fichiers: Promise<[Int16Array, Int16Array, Reperes, THREE.Texture]> | null = null;
const charger = () => (fichiers ??= Promise.all([lire("/formes/visage-parle.bin").then(async (r) => new Int16Array(await r.arrayBuffer())), lire("/formes/visage.bin").then(async (r) => new Int16Array(await r.arrayBuffer())), lire("/formes/visage-parle.json").then((r) => r.json() as Promise<Reperes>), new THREE.TextureLoader().loadAsync("/formes/visage-parle.webp")]).catch((e) => { fichiers = null; throw e; }));

export async function creerVisage(toile: HTMLCanvasElement) {
  const [grille, points, R, image] = await charger(); image.colorSpace = THREE.NoColorSpace; image.anisotropy = 4; image.generateMipmaps = true;
  const moteur = new THREE.WebGLRenderer({ canvas: toile, alpha: true, antialias: true, premultipliedAlpha: true }), dpr = Math.min(window.devicePixelRatio || 1, 2), scene = new THREE.Scene(), cam = new THREE.Camera(); moteur.setPixelRatio(dpr); moteur.setClearColor(0, 0);
  const u: Record<string, THREE.IUniform> = {
    uImage: { value: image }, uCadre: { value: new THREE.Vector4(...(R.cadre as [number, number, number, number])) }, uK: { value: new THREE.Vector3(1, 1, 0) }, uT: { value: 0 }, uNe: { value: 0 }, uPlein: { value: 0 }, uPx: { value: dpr }, uOrbe: { value: 0.6 },
    uB: { value: new THREE.Vector4() }, uSourire: { value: 0 }, uSourcils: { value: 0 }, uOeil: { value: 0 }, uRegard: { value: new THREE.Vector2() }, uZ: { value: 0 }, uTete: { value: new THREE.Vector3() }, uM: { value: new THREE.Vector2(...(R.bouche as [number, number])) }, uC: { value: new THREE.Vector2((R.coins[1][0] - R.coins[0][0]) / 2, (R.coins[0][1] + R.coins[1][1]) / 2) },
    uH: { value: R.yeux.flatMap((o) => o.haut.map((h, i) => new THREE.Vector3(h[0], h[1], o.bas[i][1]))) }, uS: { value: R.sourcils.map((s) => new THREE.Vector2(s[0], s[1])) },
  };
  // La peau : deux nappes, qui se touchent à la fente.
  const [NC, NH, NB] = grille, tot = NC * (NH + NB), P = new Float32Array(tot * 3), B = new Float32Array(tot), I: number[] = []; for (let i = 0; i < tot * 3; i++) P[i] = (grille[4 + i] / 32767) * 1.6; for (let i = NC * NH; i < tot; i++) B[i] = 1;
  const nappe = (o: number, n: number) => { for (let j = 0; j < n - 1; j++) for (let i = 0; i < NC - 1; i++) { const a = o + j * NC + i; I.push(a, a + NC, a + 1, a + 1, a + NC, a + NC + 1); } }; nappe(0, NH); nappe(NC * NH, NB);
  u.uZ.value = P[(NC * (NH - 1) + (NC >> 1)) * 3 + 2];
  const peau = new THREE.BufferGeometry(); peau.setAttribute("position", new THREE.BufferAttribute(P, 3)); peau.setAttribute("aBas", new THREE.BufferAttribute(B, 1)); peau.setIndex(I);
  const tete = new THREE.Mesh(peau, new THREE.ShaderMaterial({ ...MEL, uniforms: u, side: THREE.DoubleSide, vertexShader: `uniform vec3 uK; uniform vec4 uCadre; attribute float aBas; varying vec2 vUv, vP; varying float vO; ${CHAIR} void main() { float o; vec3 q = bouger(position, aBas, o); vO = o; vP = position.xy; vUv = vec2((position.x - uCadre.x) / (uCadre.z - uCadre.x), 1. - (position.y - uCadre.y) / (uCadre.w - uCadre.y)); gl_Position = voir(q); }`,
    fragmentShader: `uniform sampler2D uImage; uniform float uPlein, uT, uOeil; uniform vec2 uRegard; uniform vec4 uCadre, uB; varying vec2 vUv, vP; varying float vO; vec3 degrade(float y) { return y > 0. ? mix(vec3(.62,.5,1.), vec3(.42,.86,1.), clamp(y,0.,1.)) : mix(vec3(.62,.5,1.), vec3(1.,.55,.45), clamp(-y,0.,1.)); } float hh(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5); }
      void main() { vec2 uv = vUv - vec2(uRegard.x / (uCadre.z - uCadre.x), -uRegard.y / (uCadre.w - uCadre.y)) * vO; vec4 t = texture2D(uImage, uv); float l = dot(t.rgb, vec3(.33)), bord = smoothstep(.3, .44, abs(vP.x)) + smoothstep(-.62, -.9, vP.y); vec3 c = t.rgb * vec3(.9, .97, 1.06); c = mix(c, l * degrade(-vP.y * 1.05) * 1.25, clamp(bord, 0., 1.) * smoothstep(.42, .9, l) * .8);
        float cil = vO * smoothstep(.35, .95, uOeil); c = mix(c, vec3(.2, .22, .26), cil); float n = hh(floor(vUv * vec2(330., 266.))), k = smoothstep(n * .75, n * .75 + .25, uPlein * 1.02); float a = smoothstep(.2, .95, t.a) * mix(1., smoothstep(.02, .085, l), clamp(bord, 0., 1.) * step(vP.y, .42)) * k; if (a < .004) discard; gl_FragColor = vec4(c * a, a); }` })); (tete.material as THREE.ShaderMaterial).blending = THREE.CustomBlending; (tete.material as THREE.ShaderMaterial).blendSrc = THREE.OneFactor; (tete.material as THREE.ShaderMaterial).blendDst = THREE.OneMinusSrcAlphaFactor; tete.renderOrder = 2; tete.frustumCulled = false;
  // L'intérieur de la bouche : le noir, les dents du haut (fixes), celles du bas (elles suivent la mâchoire), la langue. Il n'apparaît que par la fente.
  const fond = new THREE.PlaneGeometry(1, 1), dedans = new THREE.Mesh(fond, new THREE.ShaderMaterial({ ...MEL, uniforms: u, side: THREE.DoubleSide, vertexShader: `uniform vec3 uK; varying vec2 vQ; ${CHAIR} void main() { float r = uC.x * .99 * (1. - .3 * uB.y + .12 * uB.z); vec3 p = vec3(uM.x + position.x * 2. * r, uM.y + .005 - position.y * (.045 + uB.x * .2) + uB.x * .066, 0.); vQ = vec2(position.x * 2., p.y - uM.y); p.z = uZ - .045 - .05 * position.x * position.x * 4. - uB.x * .02 + uB.y * .05; vec3 q = tourner(p, uM.y); gl_Position = voir(q); }`,
    fragmentShader: `uniform vec4 uB; uniform float uPlein; varying vec2 vQ; float rang(vec2 q, float y0, float h, float n, float sens) { float x = q.x * n, i = floor(x), f = fract(x) - .5, arc = q.x * q.x * h * .75; float y = (q.y - y0) * sens + arc; float e = smoothstep(.5, .4, abs(f)) * .16 + .84; float bout = h * (.97 + .03 * cos(i * 2.4)) - h * .07 * pow(abs(f) * 2., 6.); return smoothstep(0., .007, bout - y) * e * (1. - .62 * q.x * q.x); }
      void main() { float mach = uB.x * .125; vec3 c = mix(vec3(.05, .035, .05), vec3(.012, .01, .016), smoothstep(0., .05, abs(vQ.y - mach * .5))); float lg = smoothstep(1., .55, length(vec2(vQ.x / .74, (vQ.y - mach - .008) / (.024 + mach * .3)))); c = mix(c, vec3(.26, .19, .21), lg * .85); float bas = rang(vQ, mach + .026 - uB.w * mach * .8, .03 + .001, 4.6, -1.) * step(vQ.y, mach + .06); c = mix(c, vec3(.34, .37, .41) * (.55 + .45 * smoothstep(0., .03, vQ.y - mach * .4)), bas * smoothstep(.93, .7, abs(vQ.x)) * step(mach - .002 - uB.w * mach * .8, vQ.y)); float ht = rang(vQ, -.022, .036, 4., 1.); c = mix(c, vec3(.6, .64, .69) * (.72 + .28 * smoothstep(-.01, .02, vQ.y)), ht * smoothstep(.95, .72, abs(vQ.x))); c *= 1. - .5 * smoothstep(.5, 1., abs(vQ.x)); float a = uPlein; gl_FragColor = vec4(c * a, a); }` })); (dedans.material as THREE.ShaderMaterial).blending = THREE.CustomBlending; (dedans.material as THREE.ShaderMaterial).blendSrc = THREE.OneFactor; (dedans.material as THREE.ShaderMaterial).blendDst = THREE.OneMinusSrcAlphaFactor; dedans.renderOrder = 1; dedans.frustumCulled = false;
  // Les points de lumière : la surface de l'orbe d'abord, le visage ensuite ; ils restent un voile quand la peau a pris.
  const n = points.length / 4, Q = new Float32Array(n * 3), E = new Float32Array(n), O = new Float32Array(n * 3), G = new Float32Array(n * 2); let gr = 11; const h = () => ((gr = (gr * 16807) % 2147483647) - 1) / 2147483646; for (let i = 0; i < n; i++) { for (let q = 0; q < 3; q++) Q[i * 3 + q] = (points[i * 4 + q] / 32767) * 1.6; E[i] = points[i * 4 + 3] / 32767; const y = 1 - (2 * (i + 0.5)) / n, r = Math.sqrt(1 - y * y), a = i * 2.399963; O.set([Math.cos(a) * r, y, Math.sin(a) * r], i * 3); G.set([h(), h()], i * 2); }
  const gp = new THREE.BufferGeometry(); gp.setAttribute("position", new THREE.BufferAttribute(Q, 3)); gp.setAttribute("aE", new THREE.BufferAttribute(E, 1)); gp.setAttribute("aO", new THREE.BufferAttribute(O, 3)); gp.setAttribute("aG", new THREE.BufferAttribute(G, 2));
  const grains = new THREE.Points(gp, new THREE.ShaderMaterial({ ...MEL, blending: THREE.AdditiveBlending, uniforms: u, vertexShader: `uniform vec3 uK; uniform float uNe, uPlein, uT, uPx, uOrbe; attribute float aE; attribute vec3 aO; attribute vec2 aG; varying float vA; varying vec3 vC; ${CHAIR} void main() { float o; vec3 q = bouger(position, step(fente(position.x), position.y), o); float v = clamp(uNe * 1.7 - aG.x * .7, 0., 1.); v = v * v * v * (v * (v * 6. - 15.) + 10.); vec3 d = vec3(aO.x, -aO.y, aO.z) * uOrbe + vec3(0., -uK.z * -1., 0.); float vol = sin(v * 3.1416); vec3 p = mix(d, q + vec3(0., 0., .02), v); vec3 k = q - d; p += (cross(vec3(0., 0., 1.), normalize(k + .001)) * length(k) * .3 * (aG.y - .3) + normalize(aO + .01) * .16 * aG.y) * vol; p.xy += .004 * vec2(sin(uT * 1.3 + aG.x * 40.), cos(uT * 1.1 + aG.y * 40.)) * v;
      vA = mix(.55, aE, v) * (1. - .86 * uPlein) * (1. + .6 * vol); vC = mix(degrade(-(p.y - uK.z) * 1.2), vec3(.9, .96, 1.), .35); gl_Position = voir(p); gl_PointSize = uPx * uK.y * 600. * .0042 * (.7 + .6 * aG.y); }`,
    fragmentShader: `varying float vA; varying vec3 vC; void main() { float d = length(gl_PointCoord - .5) * 2., a = smoothstep(1., .2, d) * vA; if (a < .01) discard; gl_FragColor = vec4(vC * a, a); }` })); grains.renderOrder = 3; grains.frustumCulled = false; scene.add(dedans, tete, grains);
  return {
    taille(W: number, H: number) { moteur.setSize(W, H, false); const e = 1.0; (u.uK.value as THREE.Vector3).set((e * H) / W, e, 0.02); u.uPx.value = dpr * (H / 600); },
    orbe(r: number) { u.uOrbe.value = r; },   // le rayon de l'orbe, en demi-toiles
    /** `ne` : 0 l'orbe, 1 le visage en points ; `plein` : la peau a pris. */
    rendre(t: number, p: Pose, ne: number, plein: number) { u.uT.value = t; u.uNe.value = ne; u.uPlein.value = plein; (u.uB.value as THREE.Vector4).set(p.bouche.ouvert, p.bouche.rond, p.bouche.large, p.bouche.dents); u.uOeil.value = p.oeil; (u.uRegard.value as THREE.Vector2).set(p.regard[0], p.regard[1]); u.uSourcils.value = p.sourcils; u.uSourire.value = p.sourire; (u.uTete.value as THREE.Vector3).set(...p.tete); tete.visible = dedans.visible = plein > 0.002; moteur.render(scene, cam); },
    fermer() { peau.dispose(); fond.dispose(); gp.dispose(); [tete, dedans, grains].forEach((m) => (m.material as THREE.Material).dispose()); moteur.dispose(); moteur.forceContextLoss(); },
  };
}

/** Il vit : il cligne, son regard se déplace, sa tête respire ; il hoche en écoutant, lève les yeux en réfléchissant. Même temps, même pose (films). */
export function vivre(t: number, etat: string, b: Bouche, energie: number): Pose {
  const bruit = (x: number, s: number) => Math.sin(x * 1.13 + s) * 0.5 + Math.sin(x * 0.47 + s * 2.3) * 0.35 + Math.sin(x * 2.1 + s * 0.7) * 0.15, h = (n: number) => { const x = Math.sin(n * 127.1 + 311.7) * 43758.5453; return x - Math.floor(x); };
  let oeil = 0; { const pas = 3.4, i = Math.floor(t / pas); for (const k of [i - 1, i]) { const d = t - (k * pas + 0.4 + h(k) * 2.3); if (d > 0 && d < 0.26) oeil = Math.max(oeil, d < 0.09 ? d / 0.09 : 1 - (d - 0.09) / 0.17); } }
  const s = Math.floor(t / 1.7), k = Math.min(1, (t - s * 1.7) / 0.07), R = (n: number, j: number) => (h(n * 3 + j) - 0.5) * (h(n + 9) > 0.45 ? 1 : 0.15), gx = R(s - 1, 1) + (R(s, 1) - R(s - 1, 1)) * k, gy = R(s - 1, 2) + (R(s, 2) - R(s - 1, 2)) * k, reflechit = etat === "thinking" ? 1 : 0, ecoute = etat === "listening" ? 1 : 0, parle = etat === "speaking" ? 1 : 0;
  return { bouche: b, oeil: Math.max(oeil, 0.04 + 0.08 * ecoute * 0), regard: [gx * 0.016 + reflechit * 0.014, gy * 0.007 - reflechit * 0.009], sourcils: 0.12 * bruit(t * 0.9, 3) + 0.35 * reflechit + 0.18 * ecoute + parle * energie * 0.42, sourire: 0.16 + 0.12 * bruit(t * 0.3, 8) + 0.1 * ecoute,
    tete: [bruit(t * (parle ? 0.9 : 0.42), 1) * (0.05 + 0.045 * parle) + 0.07 * reflechit, bruit(t * (parle ? 1.15 : 0.36), 5) * (0.022 + 0.022 * parle) + 0.02 * ecoute * Math.sin(t * 2.2) - 0.035 * reflechit - parle * energie * 0.02, bruit(t * 0.33, 2) * 0.02 + 0.025 * ecoute] };
}
