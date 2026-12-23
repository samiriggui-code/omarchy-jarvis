/**
 * La matière de Jarvis (22/12) : les mêmes points de lumière que l'orbe, qui en jaillissent et DEVIENNENT ce qu'il consulte, puis y
 * retournent. Une source = un nuage de points dont chacun connaît son départ (la surface de l'orbe), sa trajectoire et sa place dans la
 * forme ; tout le mouvement est calculé par la carte graphique. L'orbe elle-même n'est pas touchée.
 * Repère : les pixels de la page (caméra orthographique) ; la perspective est faite dans le shader, forme par forme.
 */
import * as THREE from "three";
import { OBJETS, semer, solide as modele, type Peau } from "./solides";

const TAU = Math.PI * 2, h = (n: number) => { const x = Math.sin(n * 127.1 + 311.7) * 43758.5453; return x - Math.floor(x); };

const QUI: Record<string, string> = {
  maison: "villa", agenda: "portail", journee: "portail", rappels: "nautile", mails: "vagues", messages: "vagues", son: "vagues", voix: "vagues", memoire: "constellation", reseau: "grappe", documents: "calques", notes: "calques", ecole: "eprouvette", recettes: "tornade", meteo: "relief", comptes: "cite", bourse: "cite", web: "planete", navigateur: "planete", monde: "planete", actus: "planete", ciel: "petales",
  cinema: "ecrans", videos: "ecrans", studio: "ecrans", camera: "obturateur", ecran: "obturateur", visages: "visage", personas: "visage", agents: "arbre", expert: "atome", satellites: "parabole", projets: "noyau_cube", github: "grappe", schemas: "arbre", atelier: "eclats", applis: "modules", serveurs: "grappe", terminal: "modules", automatisations: "halo", securite: "lames_coeur", sante: "cite", parametres: "toupie",
};
/** Faites de blocs : ce sont leurs arêtes qui se lisent. */
const BLOCS = new Set(["villa", "noyau_maison", "modules", "grappe", "eclats", "cite", "fabrique", "noyau_cube", "hypercube", "nautile"]), enBlocs = (f: string) => BLOCS.has(f) || f.startsWith("ap_");
export const N_POINTS = 22000;
const nuages = new Map<string, THREE.BufferGeometry>();
/** Le visage : un portrait qui n'est celui de personne, mis en points (scripts/visage-en-points.py). Tant qu'il n'est pas chargé, le modèle de solides.ts. */
let portrait: Int16Array | null = null, demande: Promise<void> | null = null;
const chargerPortrait = () => (demande ||= fetch("/formes/visage.bin").then((r) => (r.ok ? r.arrayBuffer() : Promise.reject(new Error(String(r.status))))).then(async (b) => { await chargerTete().catch(() => { /* sans relief : le visage reste en points */ }); portrait = new Int16Array(b); [...nuages.keys()].filter((k) => k.startsWith("visage")).forEach((k) => nuages.delete(k)); }).catch(() => { /* le modèle suffit */ }));
/** Le nuage d'une forme : tiré sur son objet (arêtes et faces), plus un socle rond qui le pose dans l'espace. Calculé une fois. */
function nuage(forme: string, peau: Peau): THREE.BufferGeometry {
  let g = nuages.get(forme + peau); if (g) return g;
  const nS = Math.round(N_POINTS * 0.05), nO = N_POINTS - nS, o = semer(forme, nO, enBlocs(forme) ? 0.68 : 0.34, peau), p = new Float32Array(N_POINTS * 3), c = new Float32Array(N_POINTS * 3), qu = new Float32Array(N_POINTS * 2), ph = new Float32Array(N_POINTS), gr = new Float32Array(N_POINTS * 4), so = new Float32Array(N_POINTS); p.set(o.p); c.set(o.n); qu.set(o.q);
  if (forme === "visage" && portrait) for (let i = 0, k = portrait.length / 4; i < nO; i++) { const j = (i % k) * 4; for (let q = 0; q < 3; q++) p[i * 3 + q] = (portrait[j + q] / 32767) * 1.6; qu[i * 2] = -portrait[j + 3] / 32767; qu[i * 2 + 1] = 0; }
  for (let i = 0; i < nO; i++) ph[i] = (p[i * 3 + 1] + 1) / 2; for (let i = nO; i < N_POINTS; i++) { const q = 0.5 + Math.floor(h(i * 2.3) * 4) * 0.2, a = h(i * 1.7) * TAU; p.set([Math.cos(a) * q, 1.18, Math.sin(a) * q], i * 3); ph[i] = q / 1.4; so[i] = 1; }
  for (let a = N_POINTS - 1; a > 0; a--) { const b = Math.floor(h(a * 0.917 + 3) * (a + 1)); for (const [t, n] of [[p, 3], [c, 3], [qu, 2], [ph, 1], [so, 1]] as [Float32Array, number][]) for (let q = 0; q < n; q++) { const x = t[a * n + q]; t[a * n + q] = t[b * n + q]; t[b * n + q] = x; } }   // mélangés : en tirer une partie garde la forme entière
  for (let j = 0; j < N_POINTS * 4; j++) gr[j] = h(j * 0.731 + 17);
  g = new THREE.BufferGeometry(); g.setAttribute("position", new THREE.BufferAttribute(p, 3)); g.setAttribute("aNorm", new THREE.BufferAttribute(c, 3)); g.setAttribute("aQui", new THREE.BufferAttribute(qu, 2)); g.setAttribute("aPhase", new THREE.BufferAttribute(ph, 1)); g.setAttribute("aSocle", new THREE.BufferAttribute(so, 1)); g.setAttribute("aGrain", new THREE.BufferAttribute(gr, 4)); nuages.set(forme + peau, g); return g;
}

/** Une vraie photo détourée (« photo:<adresse> ») : ses points sont pris sur l'image, puis elle apparaît, comme le portrait. Un appareil réel se
 * reconnaît à sa photo (samir, 22/12). Tant qu'elle n'est pas lue, rien ne se montre ; illisible, la forme de secours donnée après « | ». */
type Photo = { points: THREE.BufferGeometry; plan: THREE.BufferGeometry; image: THREE.Texture };
const photos = new Map<string, Promise<Photo>>();
/** Un détourage laisse parfois des trous dans l'objet (touches d'une télécommande) : ce qui n'est pas relié au dehors redevient plein. */
const boucher = (b: ImageBitmap): HTMLCanvasElement => { const c = document.createElement("canvas"), w = (c.width = b.width), H = (c.height = b.height), x = c.getContext("2d", { willReadFrequently: true })!; x.drawImage(b, 0, 0); const im = x.getImageData(0, 0, w, H), d = im.data, vu = new Uint8Array(w * H), pile: number[] = [], voir = (k: number) => { if (!vu[k] && d[k * 4 + 3] < 250) { vu[k] = 1; pile.push(k); } };
  for (let i = 0; i < w; i++) { voir(i); voir((H - 1) * w + i); } for (let j = 0; j < H; j++) { voir(j * w); voir(j * w + w - 1); } while (pile.length) { const k = pile.pop()!, i = k % w; if (d[k * 4 + 3] > 40) continue; if (i > 0) voir(k - 1); if (i < w - 1) voir(k + 1); if (k >= w) voir(k - w); if (k < w * (H - 1)) voir(k + w); }
  for (let k = 0; k < w * H; k++) if (!vu[k]) d[k * 4 + 3] = 255; x.putImageData(im, 0, 0); return c; };
const lirePhoto = (url: string): Promise<Photo> => { let p = photos.get(url); if (!p) { p = fetch(url).then((r) => (r.ok ? r.blob() : Promise.reject(new Error(String(r.status))))).then((b) => createImageBitmap(b)).then((brut) => {
  const img = boucher(brut);
  const E = 0.98 / Math.max(img.width / 1.12, img.height), lx = img.width * E, ly = img.height * E, q = Math.min(1, 300 / Math.max(img.width, img.height)), w = Math.max(1, Math.round(img.width * q)), H = Math.max(1, Math.round(img.height * q)), t = document.createElement("canvas"); t.width = w; t.height = H; const x = t.getContext("2d", { willReadFrequently: true })!; x.drawImage(img, 0, 0, w, H); const d = x.getImageData(0, 0, w, H).data;
  // Le contour d'abord (c'est lui qui se lit en points), puis la surface, plus claire là où l'image l'est.
  const plein = (i: number, j: number) => i >= 0 && j >= 0 && i < w && j < H && d[(j * w + i) * 4 + 3] > 120, bord: number[] = [], face: number[] = []; for (let j = 0; j < H; j++) for (let i = 0; i < w; i++) if (plein(i, j)) { const k = j * w + i; (plein(i - 1, j) && plein(i + 1, j) && plein(i, j - 1) && plein(i, j + 1) ? face : bord).push(k); }
  const nS = Math.round(N_POINTS * 0.05), nO = N_POINTS - nS, p3 = new Float32Array(N_POINTS * 3), no = new Float32Array(N_POINTS * 3), qu = new Float32Array(N_POINTS * 2), ph = new Float32Array(N_POINTS), so = new Float32Array(N_POINTS), gr = new Float32Array(N_POINTS * 4);
  for (let i = 0; i < N_POINTS; i++) { const o = i % 20 !== 7, l = h(i * 1.91 + 3) < 0.24 && bord.length ? bord : face.length ? face : bord, k = l[Math.floor(h(i * 1.37 + 5) * l.length)] ?? 0; no[i * 3 + 2] = 1;
    if (o || !nS) { const lum = (d[k * 4] * 0.3 + d[k * 4 + 1] * 0.59 + d[k * 4 + 2] * 0.11) / 255; p3.set([((k % w) + h(i * 2.7)) / w * 2 * lx - lx, (Math.floor(k / w) + h(i * 3.3)) / H * 2 * ly - ly, (h(i * 4.1) - 0.5) * 0.09], i * 3); qu[i * 2] = -(l === bord ? 0.95 : 0.24 + 0.66 * lum); ph[i] = (p3[i * 3 + 1] + 1) / 2; }
    else { const r = 0.5 + Math.floor(h(i * 2.3) * 4) * 0.2, a = h(i * 1.7) * TAU; p3.set([Math.cos(a) * r, 1.18, Math.sin(a) * r], i * 3); ph[i] = r / 1.4; so[i] = 1; } }
  void nO; for (let j = 0; j < N_POINTS * 4; j++) gr[j] = h(j * 0.731 + 17);
  const points = new THREE.BufferGeometry(); points.setAttribute("position", new THREE.BufferAttribute(p3, 3)); points.setAttribute("aNorm", new THREE.BufferAttribute(no, 3)); points.setAttribute("aQui", new THREE.BufferAttribute(qu, 2)); points.setAttribute("aPhase", new THREE.BufferAttribute(ph, 1)); points.setAttribute("aSocle", new THREE.BufferAttribute(so, 1)); points.setAttribute("aGrain", new THREE.BufferAttribute(gr, 4));
  const plan = new THREE.PlaneGeometry(2 * lx, 2 * ly, 1, 1), u = plan.attributes.uv; for (let i = 0; i < u.count; i++) u.setY(i, plan.attributes.position.getY(i) > 0 ? 1 : 0); plan.setAttribute("aMat", new THREE.BufferAttribute(new Float32Array(u.count * 3), 3));
  const image = new THREE.Texture(img); image.flipY = false; image.premultiplyAlpha = false; image.anisotropy = 4; image.needsUpdate = true; return { points, plan, image }; }); p.catch(() => photos.delete(url)); photos.set(url, p); } return p; };

/** Où l'objet en est : le bas se solidifie d'abord, avec un grain. Le même calcul fait partir chaque particule quand sa matière est là. */
const PRISE = /* glsl */ `
vec3 degrade(float y) { return y < .5 ? mix(vec3(.35, .84, 1.), vec3(.56, .38, 1.), clamp(y * 2., 0., 1.)) : mix(vec3(.56, .38, 1.), vec3(1., .5, .42), clamp(y * 2. - 1., 0., 1.)); }   // le dégradé de l'orbe, de haut en bas
float grain3(vec3 p) { return fract(sin(dot(floor(p), vec3(12.9898, 78.233, 37.719))) * 43758.5453); }
float seuil(vec3 p) { return clamp((1. - (p.y + 1.05) / 2.1) * .72 + .28 * mix(grain3(p * 9.), grain3(p * 23.), .5), 0., .999); }
vec3 tourner(vec3 q, vec2 r) { float c = cos(r.x), s = sin(r.x), k = cos(r.y), w = sin(r.y); q = vec3(q.x * c + q.z * s, q.y, -q.x * s + q.z * c); return vec3(q.x, q.y * k - q.z * w, q.y * w + q.z * k); }`;
const VERT = /* glsl */ `${PRISE}
attribute float aPhase, aSocle; attribute vec3 aNorm; attribute vec2 aQui; uniform float uSolide; varying float vB; attribute vec4 aGrain;
uniform vec3 uOrbe, uLieu; uniform vec3 uC; uniform float uMarbre, uRiviere, uEclat, uT, uNe, uPart, uTaille, uVif, uDpr, uTrouve; uniform vec2 uRot; varying float vA, vS, vL, vH, vF;
float doux(float x) { x = clamp(x, 0., 1.); return x * x * x * (x * (x * 6. - 15.) + 10.); }
void main() {
  // la forme : elle tourne, la lumière la parcourt
  float ici = smoothstep(-.02, .1, uSolide * 1.1 - seuil(position));                       // figé sur sa surface, ou encore en l'air
  vec3 q = tourner(position + (aGrain.xyz - .5) * (.075 + .05 * sin(uT * 2. + aGrain.w * 6.3)) * (1. - ici) * (1. - aSocle), uRot), n = tourner(aNorm, uRot);
  vec2 fin = uLieu.xy + q.xy / (1. - q.z * .3) * uTaille;
  // le départ : la surface de l'orbe, du côté de la forme
  vec2 dir = uLieu.xy - uOrbe.xy; float L = max(length(dir), 1.); dir /= L; vec2 cote = vec2(-dir.y, dir.x); float a = (aGrain.y - .5) * 2.3; vec2 dep = uOrbe.xy + (dir * cos(a) + cote * sin(a)) * uOrbe.z;
  // le trajet : chaque point a son heure et son détour ; les fils se tressent
  float va = doux(uNe * 1.75 - aGrain.x * .75), re = doux(uPart * 1.6 - aGrain.z * .6), u = va * (1. - re), flux = step(aGrain.w, .2) * step(.02, uNe);
  float sens = aGrain.z < mix(.5, .06, uTrouve) ? 1. : -1., f = fract(aGrain.x + uT * (.22 + .2 * aGrain.y) * mix(1., 1.5, uTrouve)); float uf = sens > 0. ? f : 1. - f;
  u = mix(u, uf * step(uf, va + .001) * (1. - re), flux);
  float brin = floor(aGrain.y * 5.) / 5. * 6.283, tresse = sin(u * 9. + brin + uT * .8) * L * .035, arc = uLieu.z * L * .2 + (aGrain.y - .5) * L * .1 * (1. - flux);
  vec2 ctl = mix(dep, uLieu.xy, .5) + cote * arc; vec2 but = mix(fin, uLieu.xy, flux);
  vec2 p = mix(mix(dep, ctl, u), mix(ctl, but, u), u) + cote * tresse * sin(u * 3.1416) * mix(1., 1., flux);
  float bord = flux * smoothstep(uTaille * 1.0, uTaille * 1.35, length(p - uLieu.xy)) + (1. - flux);   // la rivière s'arrête au seuil de la forme
  float onde = aPhase < 0. ? 0. : exp(-mod(uT * (.12 + .3 * uVif) - aPhase + 8., 1.) * 9.);
  vL = onde * (1. - flux) * (.35 + .65 * uVif); vS = u; vH = (p.y - uOrbe.y) / max(uOrbe.z, 1.) * .5 + .5;
  float devant = .5 + .5 * q.z, vol = sin(clamp(u, 0., 1.) * 3.1416);
  vA = mix((.26 + .7 * devant * devant) * mix(.8, 1., uVif) + .8 * vL, (.42 + .55 * max(uVif, uTrouve)) * (.4 + .6 * vol) * smoothstep(18., 70., uTaille), flux) * bord * smoothstep(0., .04, u) * mix(1., .75, vol * (1. - flux));
  // Solide mais transparent, comme l'orbe : rien que des points, tenus par la surface. Ce qui fuit vers le bord brille, ce qui est de face
  // s'efface, ce qui est derrière se devine à travers ; les arêtes et ce qui éclaire ressortent.
  float bordage = 1. - abs(n.z), peau = n.z > 0. ? .21 + .9 * pow(bordage, 1.7) : .05 + .3 * pow(bordage, 2.2); peau += n.z > 0. ? .34 * pow(max(dot(n, normalize(vec3(-.5, -.62, .6))), 0.), 1.6) : 0.; peau = aQui.x < 0. ? -aQui.x * 1.15 : mix(peau, .5 + .42 * devant, aQui.x) + aQui.y * (.3 + .12 * sin(uT * 1.6 + position.x * 5.));
  vA = mix(vA, (peau + .5 * vL) * (.82 + .18 * uVif), ici * (1. - flux) * (1. - aSocle)); vB = max(aQui.y, .45 * abs(aQui.x)) * ici; vF = q.y * .5 + .5;
  vA *= 1. - (aQui.x < 0. ? 1. : 0.) * (1. - flux) * (1. - aSocle) * smoothstep(0., .1, uMarbre * 1.1 - seuil(position));   // le portrait est là : plus un point dessus ; les autres gardent les leurs
  vA *= uEclat * mix(1., uRiviere, flux);
  gl_PointSize = uDpr * (mix(1.2 + 1.05 * devant, 1.7 + 1.5 * aGrain.y * aGrain.y, flux) + 2.1 * vL + .9 * vol * (1. - flux)) * clamp(uTaille / 105., .62, 1.6) * mix(1., .74 + .3 * aQui.y, ici * (1. - flux) * (1. - aSocle));
  gl_Position = projectionMatrix * viewMatrix * vec4(p, flux > .5 ? -5. : q.z * 3. + .06, 1.);   // la rivière passe derrière l'objet, le socle tourne autour
}`;
const FRAG = /* glsl */ `
${PRISE}
varying float vA, vS, vL, vH, vF, vB;
void main() {
  float d = length(gl_PointCoord - .5) * 2.; float a = smoothstep(1., .25, d) * vA; if (a < .01) discard;
  vec3 haut = vec3(.35, .8, 1.), mil = vec3(.55, .32, 1.), bas = vec3(1., .5, .3), orbe = vH < .5 ? mix(haut, mil, clamp(vH * 2., 0., 1.)) : mix(mil, bas, clamp(vH * 2. - 1., 0., 1.));   // près de l'orbe, ses couleurs ; près de la forme, la sienne
  vec3 c = mix(orbe, mix(degrade(vF), vec3(.86, .95, 1.), .1 + .5 * vB), smoothstep(.15, .85, vS)); c = mix(c, vec3(1.), vL * .55); gl_FragColor = vec4(c * a, a);
}`;

// ── Posé, il prend corps (choix final de samir, 22/12) : un volume de verre, transparent, dont seuls les bords prennent la lumière de l'orbe ;
// les particules restent autour, tenues par sa surface. Seul le visage devient un portrait plein : en points, il rendait mal.
const VERT_S = /* glsl */ `${PRISE}
attribute vec3 aMat; uniform vec3 uLieu; uniform vec2 uRot; uniform float uTaille; varying vec3 vN, vP; varying float vE, vY; varying vec2 vU;
void main() { vP = position; vE = aMat.x; vU = uv; vN = tourner(normal, uRot); vec3 q = tourner(position, uRot); vY = q.y * .5 + .5; gl_Position = projectionMatrix * viewMatrix * vec4(uLieu.xy + q.xy / (1. - q.z * .3) * uTaille, q.z * 3., 1.); }`;
const FRAG_S = /* glsl */ `${PRISE}
uniform float uMarbre, uEclat, uT; varying vec3 vN, vP; varying float vE, vY; varying vec2 vU;
#if defined(PORTRAIT) || defined(PHOTO)
uniform sampler2D uImage;
#endif
void main() {
  float e = uMarbre * 1.1 - seuil(vP); if (e < 0.) discard;
#ifdef PHOTO
  // La photo, telle quelle ; un liseré de la lumière de l'orbe la détache du fond, même quand l'appareil est noir.
  vec4 t = texture2D(uImage, vU); if (t.a < .02) discard; vec2 d = 2.6 * fwidth(vU); float creux = 1. - min(min(texture2D(uImage, vU + vec2(d.x, 0.)).a, texture2D(uImage, vU - vec2(d.x, 0.)).a), min(texture2D(uImage, vU + vec2(0., d.y)).a, texture2D(uImage, vU - vec2(0., d.y)).a));
  creux = max(creux, max(step(1. - d.x, vU.x) + step(vU.x, d.x), step(1. - d.y, vU.y) + step(vU.y, d.y))); vec3 c = t.rgb * mix(1.04, .74, smoothstep(.1, 1., vU.y * .8 + abs(vU.x - .42) * .45)) + vec3(.012, .02, .035) + degrade(vY) * clamp(creux, 0., 1.) * .62; float a = t.a;
#elif defined(PORTRAIT)
  vec4 t = texture2D(uImage, vU); if (t.a < .02) discard; vec3 c = t.rgb * vec3(.95, .98, 1.04) * 1.06; float a = t.a;
#else
  vec3 N = normalize(vN); if (N.z < 0.) N = -N; float f = pow(1. - N.z, 2.4), haut = pow(max(dot(N, normalize(vec3(-.35, -.75, .55))), 0.), 3.); vec3 o = degrade(vY);
  // Ce qu'on ajoute de lumière, puis ce qu'on retient du fond : très peu des deux, on voit à travers.
  float lum = smoothstep(.2, .9, vE); vec3 c = o * (.014 + .5 * f + .035 * haut) + mix(o, vec3(1.), .7) * lum * .13; float a = .06 + .2 * f + .07 * lum; c /= max(a, .001);
#endif
  c = mix(c, vec3(.78, .93, 1.), (1. - smoothstep(0., .06, e)) * step(uMarbre, .995)); gl_FragColor = vec4(c * a * uEclat, a);
}`;
/** Le portrait en volume : une grille en relief habillée de son image (visage-relief.bin, visage.webp). */
let tete: THREE.BufferGeometry | null = null; const image = new THREE.Texture();
const chargerTete = async () => { const [b, i] = await Promise.all([fetch("/formes/visage-relief.bin").then((x) => (x.ok ? x.arrayBuffer() : Promise.reject(new Error("relief")))), new Promise<HTMLImageElement>((ok, non) => { const x = new Image(); x.onload = () => ok(x); x.onerror = non; x.src = "/formes/visage.webp"; })]);
  const d = new Int16Array(b), l = d[0], h2 = d[1], g = new THREE.PlaneGeometry(1, 1, l - 1, h2 - 1), p = g.attributes.position, u = g.attributes.uv; for (let k = 0; k < l * h2; k++) { p.setXYZ(k, (d[2 + k * 3] / 32767) * 1.6, (d[3 + k * 3] / 32767) * 1.6, (d[4 + k * 3] / 32767) * 1.6); u.setXY(k, (k % l) / (l - 1), Math.floor(k / l) / (h2 - 1)); } g.computeVertexNormals(); g.setAttribute("aMat", new THREE.BufferAttribute(new Float32Array(l * h2 * 3), 3)); image.image = i; image.flipY = false; image.premultiplyAlpha = false; image.needsUpdate = true; tete = g; };

export type Etat = { x: number; y: number; taille: number; arc: number; ne: number; part: number; vif: number; trouve: number; solide: number; marbre?: number; eclat?: number; de?: { x: number; y: number; r: number }; fleuve?: number };   // fleuve : la force du courant qui la relie à sa source ; de : d'où elle sort et où elle rentre, si ce n'est pas l'orbe ; eclat : au fond de la roue, plus sombre
export type Matiere = { poser: (cle: string, source: string, couleur: string, e: Etat, points?: number) => void; oter: (cle: string) => void; rendre: (t: number, orbe: { x: number; y: number; r: number }, regard: { x: number; y: number }) => void; taille: (l: number, h: number) => void; fermer: () => void };
export function creerMatiere(toile: HTMLCanvasElement, peau: Peau = "poussiere", riviere = true): Matiere {
  const dpr = Math.min(1.25, window.devicePixelRatio || 1), rendu = new THREE.WebGLRenderer({ canvas: toile, alpha: true, antialias: true, depth: true, stencil: false, powerPreference: "low-power" }); rendu.setPixelRatio(dpr); rendu.setClearColor(0, 0);
  const scene = new THREE.Scene(), cam = new THREE.OrthographicCamera(0, 1, 0, 1, -10, 10), sculpture = (f: string) => (f === "visage" ? tete || new THREE.BufferGeometry() : modele(f).mesh), corps = new Map<string, { s: THREE.Mesh<THREE.BufferGeometry, THREE.ShaderMaterial>; o: THREE.Points<THREE.BufferGeometry, THREE.ShaderMaterial>; graine: number; penche: number; points: number; forme: string; de?: Etat["de"]; pret?: boolean }>();
  void chargerPortrait().then(() => corps.forEach((c) => { if (c.forme === "visage") { c.o.geometry = nuage("visage", peau); c.points = N_POINTS; c.s.geometry = sculpture("visage"); } }));
  return {
    taille: (l, H) => { rendu.setSize(l, H, false); cam.right = l; cam.bottom = H; cam.updateProjectionMatrix(); },
    poser: (cle, source, couleur, e, points = N_POINTS) => {
      let c = corps.get(cle);
      if (!c) { const photo = source.startsWith("photo:") ? source.slice(6).split("|") : null, forme = photo ? "photo" : QUI[source] || (source in OBJETS ? source : "hypercube"); const m = new THREE.ShaderMaterial({ vertexShader: VERT, fragmentShader: FRAG, transparent: true, depthTest: true, depthWrite: false, blending: THREE.CustomBlending, blendEquation: THREE.AddEquation, blendSrc: THREE.OneFactor, blendDst: THREE.OneMinusSrcAlphaFactor, blendSrcAlpha: THREE.OneFactor, blendDstAlpha: THREE.OneMinusSrcAlphaFactor,
          uniforms: { uOrbe: { value: new THREE.Vector3() }, uLieu: { value: new THREE.Vector3() }, uT: { value: 0 }, uNe: { value: 0 }, uPart: { value: 0 }, uTaille: { value: 1 }, uVif: { value: 1 }, uDpr: { value: dpr }, uSolide: { value: 0 }, uEclat: { value: 1 }, uRiviere: { value: riviere ? 1 : 0 }, uMarbre: { value: 0 }, uImage: { value: image }, uTrouve: { value: 0 }, uRot: { value: new THREE.Vector2() }, uC: { value: new THREE.Color(couleur).convertLinearToSRGB() } } });
        const o = new THREE.Points(photo ? new THREE.BufferGeometry() : nuage(forme, peau), m); o.frustumCulled = false; o.renderOrder = 2; o.renderOrder = 2; const s = new THREE.Mesh(photo ? new THREE.BufferGeometry() : sculpture(forme), new THREE.ShaderMaterial({ vertexShader: VERT_S, fragmentShader: FRAG_S, defines: photo ? { PHOTO: 1 } : forme === "visage" ? { PORTRAIT: 1 } : {}, side: THREE.DoubleSide, transparent: true, depthWrite: !!photo || forme === "visage", blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneMinusSrcAlphaFactor, uniforms: m.uniforms })); s.frustumCulled = false; s.visible = false; s.renderOrder = 1; scene.add(s, o); c = { s, o, graine: h(corps.size + source.length * 3) * 6, penche: ["astrolabe", "onde", "diaphragme", "reacteur", "panorama", "eventail", "lames", "portail", "ecrans", "obturateur", "nautile", "vagues", "parabole", "arches", "arbre", "lames_coeur", "halo"].includes(forme) || forme.startsWith("ap_") ? -0.16 : photo ? -0.011 : forme === "visage" ? -0.02 : forme === "villa" ? -0.42 : forme === "ruban" ? -0.2 : -0.3, points: N_POINTS, forme }; corps.set(cle, c);
        if (photo) { const ici = c; c.points = 0; void lirePhoto(photo[0]).then((f) => { if (corps.get(cle) !== ici) return; ici.o.geometry = f.points; ici.s.geometry = f.plan; m.uniforms.uImage.value = f.image; ici.points = N_POINTS; ici.pret = true; }, () => { if (corps.get(cle) !== ici) return; const g = photo[1] && photo[1] in OBJETS ? photo[1] : "hypercube", s2 = ici.s.material; s2.defines = {}; s2.depthWrite = false; s2.needsUpdate = true; ici.forme = g; ici.penche = -0.16; ici.o.geometry = nuage(g, peau); ici.s.geometry = sculpture(g); ici.points = N_POINTS; ici.pret = true; }); ici.pret = false; } }
      if (c.pret !== false && c.points !== points) { c.points = points; const g = c.o.geometry.clone(); g.setDrawRange(0, points); c.o.geometry = g; }
      c.de = e.de; const u = c.o.material.uniforms; u.uLieu.value.set(e.x, e.y, e.arc); u.uTaille.value = e.taille; u.uNe.value = e.ne; u.uPart.value = e.part; u.uVif.value = e.vif; u.uTrouve.value = e.trouve; u.uSolide.value = e.solide; u.uEclat.value = e.eclat ?? 1; u.uMarbre.value = e.marbre ?? 0; if (riviere) u.uRiviere.value = e.fleuve ?? 1; c.s.visible = (e.marbre ?? 0) > 0.002 && c.s.geometry.attributes.position !== undefined;
    },
    oter: (cle) => { const c = corps.get(cle); if (c) { scene.remove(c.o, c.s); c.o.material.dispose(); c.s.material.dispose(); corps.delete(cle); } },
    rendre: (t, orbe, regard) => { corps.forEach(({ o, graine, penche, de }) => { const u = o.material.uniforms, va = penche > -0.2; u.uT.value = t + graine; const d = de || orbe; u.uOrbe.value.set(d.x, d.y, d.r); u.uRot.value.set((penche === -0.42 ? -0.62 + Math.sin(t * 0.4 + graine) * 0.42 : va ? Math.sin(t * 0.45 + graine) * (penche === -0.011 ? 0.26 : penche === -0.02 ? 0.34 : 0.55) : t * 0.26 + graine) + regard.x * 0.5, penche + Math.sin(t * 0.4 + graine) * 0.06 + regard.y * 0.3); }); rendu.render(scene, cam); },
    fermer: () => { corps.forEach((c) => { c.o.material.dispose(); c.s.material.dispose(); }); corps.clear(); rendu.dispose(); rendu.forceContextLoss(); },
  };
}
