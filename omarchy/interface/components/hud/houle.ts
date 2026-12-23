/* La houle de l'orbe (21/12, docs/claude/handoff/2026-12-21-veille-orbe/SPEC-ORBE.md §2 et §7), partagée par l'orbe de
 * Jarvis (JarvisOrbNouvelle.jsx) et l'orbe de la vue Veille : la même en GLSL et en JS, pour que ce qui se pose sur la
 * surface (les menaces de la veille) suive les bosses. Règle du §7 : au repos, une sphère exacte. `forme` (0 à 1)
 * multiplie toute déformation (houle, plis, poussière) : à 0, il ne reste que la sphère, qui tourne et respire.
 * `energie` hausse la houle quand elle est là. Trois ondes peuvent traverser la sphère. */

/** L'amplitude de la houle : (HOULE_BASE + energie × HOULE_GAIN) × forme. */
export const HOULE_BASE = 1, HOULE_GAIN = 1.1;   // la loi de la maquette : la voix de samir et celle de Jarvis la déforment pleinement

/** La forme visée par état de Jarvis (§7) : repos 0 (sphère exacte), écoute 0,4, réflexion 1, parole 0,8. */
export const FORME_ETAT = { idle: 0, listening: 0.4, thinking: 1, speaking: 0.8 } as const;

/** Le retour vers la forme visée : lissage 1 − exp(−k·dt) (3 en montée, 2,2 en descente), puis 0 net sous 0,003. */
export function versForme(forme: number, cible: number, dt: number): number {
  const f = forme + (cible - forme) * (1 - Math.exp(-dt * (cible > forme ? 3 : 2.2)));
  return cible === 0 && f < 0.003 ? 0 : f;
}

/** La respiration : une échelle uniforme de ± 1,2 %, qui laisse l'orbe ronde. */
export const souffle = (t: number) => 1 + 0.012 * Math.sin(t * 1.6);

export const ONDES = 3;

/** Uniformes et fonctions GLSL : houle(d), plis(d, w), choc(d). */
export const HOULE_GLSL = `
uniform float t, energie, plisForce, forme;
uniform vec3 ondeDir[${ONDES}];
uniform float onde[${ONDES}], ondeAmp[${ONDES}];
float houle(vec3 d){
  return (.085*sin(3.1*d.x + t)
        + .075*sin(4.3*d.y - 1.2*t + 2.*d.x)
        + .060*sin(5.7*d.z + .8*t + 3.*d.y)) * (${HOULE_BASE.toFixed(3)} + energie*${HOULE_GAIN.toFixed(3)}) * forme;
}
float plis(vec3 d, float w){ return .022*plisForce*forme*sin(26.*w + 9.*d.x + t*.7); }
float choc(vec3 d){
  float s = 0.;
  for (int i = 0; i < ${ONDES}; i++) {
    float a = acos(clamp(dot(d, ondeDir[i]), -1., 1.));
    s += exp(-pow((a - onde[i])*5., 2.)) * ondeAmp[i];
  }
  return s;
}
`;

/** La houle en JS, au même temps `t`, à la même énergie et à la même forme que le shader. */
export function houle(d: { x: number; y: number; z: number }, t: number, energie: number, forme: number): number {
  return (0.085 * Math.sin(3.1 * d.x + t)
        + 0.075 * Math.sin(4.3 * d.y - 1.2 * t + 2 * d.x)
        + 0.06 * Math.sin(5.7 * d.z + 0.8 * t + 3 * d.y)) * (HOULE_BASE + energie * HOULE_GAIN) * forme;
}

/** Les sept couleurs de l'orbe de Jarvis, en GLSL : stopMix(0 → 1), cyan en haut, orange en bas. */
export const COULEURS_GLSL = `
vec3 stopMix(float d){
  vec3 c0=vec3(0.35,0.92,1.00), c1=vec3(0.22,0.38,0.95), c2=vec3(0.48,0.18,0.92), c3=vec3(0.72,0.12,0.62);
  vec3 c4=vec3(0.95,0.14,0.42), c5=vec3(1.00,0.28,0.22), c6=vec3(1.00,0.58,0.12);
  float s=d*6.0;
  if(s<1.0)return mix(c0,c1,s);
  if(s<2.0)return mix(c1,c2,s-1.0);
  if(s<3.0)return mix(c2,c3,s-2.0);
  if(s<4.0)return mix(c3,c4,s-3.0);
  if(s<5.0)return mix(c4,c5,s-4.0);
  return mix(c5,c6,s-5.0);
}
`;

/** Le nuage de points, partagé par les deux orbes. `plonge` (0 pour l'orbe de Jarvis) ouvre le nuage quand la vue Veille
 * plonge vers une menace. `uLight` : fond clair. */
export const NUAGE_VERTEX = HOULE_GLSL + COULEURS_GLSL + `
attribute float h;
uniform float px, uLight, plonge;
varying vec3 vColor; varying float vAlpha;

void main(){
  vec3 d = position;
  float w = houle(d), b = choc(d);
  float loin = h > .93 ? (h - .93)*9. : 0.;                     // 7 % des points : la poussière autour
  float r = 1. + w + plis(d, w) + b + forme*loin*.5*step(.5, fract(h*97.));   // au repos, elle rentre dans la sphère
  r += plonge*(h*h*1.5 - .25*fract(h*31.));                      // la plongée : le nuage s'ouvre
  vec4 m = modelViewMatrix*vec4(d*r, 1.);
  vec3 n = normalize(normalMatrix*d), vue = normalize(-m.xyz);
  float face = dot(n, vue), bord = 1. - abs(face);
  float haut = (modelViewMatrix*vec4(d, 1.)).y;                  // le dégradé reste vertical à l'écran
  vec3 c = stopMix(clamp(.5 - haut*.5 + (h - .5)*.05, 0., 1.));
  c = mix(c, vec3(.92,.97,1.), .04 + .14*fract(h*57.)) + b*2.5;
  float a = mix(.10 + .95*pow(bord, 2.2), .5, plonge) * (face > 0. ? 1. : .6) + b*1.6;
  if (uLight > .5) { c = c*.85; a = min(1., a*1.25 + .08); }      // fond clair : plus couvrant, mélange normal
  vColor = c; vAlpha = a;
  gl_Position = projectionMatrix*m;
  gl_PointSize = min(px*(.011 + .012*fract(h*13.))*(1. + b*3.)/max(.25, -m.z), px*.022);
}`;

export const NUAGE_FRAGMENT = `
uniform float uLight;
varying vec3 vColor; varying float vAlpha;
void main(){
  float r = length(gl_PointCoord - .5);
  float a = vAlpha*smoothstep(.5, .1, r);
  if (a < .004) discard;
  // Nuit : additif sur une toile prémultipliée (alpha 0 : on ajoute de la lumière au HUD).
  // Jour : mélange normal prémultiplié, sinon l'orbe disparaît sur un fond clair.
  gl_FragColor = uLight > .5 ? vec4(vColor*a, a) : vec4(vColor*a, 0.);
}`;

/** Les directions de la spirale de Fibonacci : n points réguliers sur la sphère unité. */
export function fibonacci(n: number): Float32Array {
  const p = new Float32Array(n * 3);
  for (let i = 0; i < n; i++) {
    const y = 1 - (2 * (i + 0.5)) / n, r = Math.sqrt(1 - y * y), a = i * 2.399963;
    p[i * 3] = Math.cos(a) * r;
    p[i * 3 + 1] = y;
    p[i * 3 + 2] = Math.sin(a) * r;
  }
  return p;
}
