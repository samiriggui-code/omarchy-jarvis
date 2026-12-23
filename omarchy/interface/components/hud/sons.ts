/**
 * Les sons de la constellation (22/12) : fabriqués par la page, aucun fichier. Un souffle quand la matière jaillit, une note quand Jarvis
 * trouve, une aspiration quand tout rentre, un accord grave quand une source prend le centre, une goutte par carte. Tout est sur la même
 * gamme (la mineur pentatonique) : quoi qu'il arrive ensemble, ça s'accorde.
 * Discrets par principe : muets quand Jarvis écoute (son micro est ouvert), plus bas quand il parle et la nuit ; coupés d'un bouton.
 */
export type Son = "jaillir" | "trouver" | "aspirer" | "centre" | "carte" | "familles" | "ranger" | "passage" | "clic";
type Reglage = { cote?: number; i?: number; ecoute?: boolean };   // cote : −1 gauche, 1 droite ; i : la note de la gamme ; ecoute : s'entend, plus bas, même quand Jarvis écoute (le check)
const GAMME = [440, 523.25, 587.33, 659.25, 783.99, 880, 1046.5, 1174.66, 1318.51, 1567.98], note = (i: number) => GAMME[((i % GAMME.length) + GAMME.length) % GAMME.length], CLE = "jarvis-sons";
let ctx: AudioContext | null = null, sortie: GainNode | null = null, etat = "idle", coupe = false, souffle: AudioBuffer | null = null; const dernier: Partial<Record<Son, number>> = {};

function bruit(c: BaseAudioContext): AudioBuffer {
  if (souffle && souffle.sampleRate === c.sampleRate) return souffle; const b = c.createBuffer(1, c.sampleRate * 2, c.sampleRate), d = b.getChannelData(0); let a = 7; for (let i = 0; i < d.length; i++) { a = (a * 16807) % 2147483647; d[i] = (a / 1073741823.5 - 1) * 0.9; } return (souffle = b);
}
/** Pose un son sur la ligne du temps d'un contexte (en direct, ou pour la bande-son d'un film). */
function poser(c: BaseAudioContext, vers: AudioNode, son: Son, t: number, { cote = 0, i = 0 }: Reglage) {
  const pan = c.createStereoPanner(); pan.pan.value = Math.max(-0.85, Math.min(0.85, cote)); pan.connect(vers);
  const env = (v: number, monte: number, duree: number, a = t) => { const g = c.createGain(); g.gain.setValueAtTime(0.0001, a); g.gain.exponentialRampToValueAtTime(v, a + monte); g.gain.exponentialRampToValueAtTime(0.0001, a + duree); g.connect(pan); return g; };
  const onde = (type: OscillatorType, f0: number, f1: number, v: number, monte: number, duree: number, a = t) => { const o = c.createOscillator(); o.type = type; o.frequency.setValueAtTime(f0, a); if (f1 !== f0) o.frequency.exponentialRampToValueAtTime(f1, a + duree); o.connect(env(v, monte, duree, a)); o.start(a); o.stop(a + duree + 0.05); };
  const vent = (f0: number, f1: number, q: number, v: number, monte: number, duree: number, a = t) => { const s = c.createBufferSource(), f = c.createBiquadFilter(); s.buffer = bruit(c); s.loop = true; f.type = "bandpass"; f.Q.value = q; f.frequency.setValueAtTime(f0, a); f.frequency.exponentialRampToValueAtTime(f1, a + duree); s.connect(f); f.connect(env(v, monte, duree, a)); s.start(a, (i * 0.37) % 1.5); s.stop(a + duree + 0.05); };
  const cloche = (f: number, v: number, duree: number, a = t) => { onde("sine", f, f, v, 0.006, duree, a); onde("sine", f * 2.76, f * 2.76, v * 0.16, 0.004, duree * 0.45, a); };
  if (son === "jaillir") { vent(260, 2600, 1.4, 0.34, 0.5, 1.45); onde("sine", note(i) / 4, note(i) / 2, 0.16, 0.6, 1.5); cloche(note(i), 0.09, 1.1, t + 1.05); }
  else if (son === "trouver") { cloche(note(i + 3), 0.17, 0.9); cloche(note(i + 5), 0.13, 1.2, t + 0.11); }
  else if (son === "aspirer") { vent(2400, 170, 1.8, 0.36, 0.62, 1.05); onde("sine", 330, 62, 0.26, 0.55, 1.15); onde("sine", 72, 44, 0.42, 0.012, 0.42, t + 0.98); }
  else if (son === "centre") { [110, 164.81, 220, 329.63].forEach((f, k) => onde(k > 1 ? "sine" : "triangle", f, f, [0.15, 0.1, 0.09, 0.05][k], 0.9, 2.9, t + 0.35 + k * 0.05)); vent(180, 900, 0.8, 0.13, 0.9, 1.9); }
  else if (son === "carte") cloche(note(i + 2), 0.085, 0.42);
  else if (son === "familles") { vent(200, 1900, 0.9, 0.2, 0.8, 1.9); for (let k = 0; k < 10; k++) cloche(note(k), 0.05, 1.3, t + 0.35 + k * 0.085); [110, 220].forEach((f) => onde("triangle", f, f, 0.1, 0.8, 2.6)); }
  else if (son === "ranger") { vent(1500, 240, 2, 0.24, 0.3, 0.6); onde("sine", 84, 50, 0.34, 0.01, 0.34, t + 0.52); }
  else if (son === "clic") { onde("sine", 1320, 880, 0.12, 0.003, 0.07); }
  else if (son === "passage") { vent(420, 1500, 1.1, 0.16, 0.22, 0.6); cloche(note(i), 0.06, 0.6, t + 0.2); }
}
const nuit = () => { const h = new Date().getHours(); return h >= 22 || h < 7; };

export const sonsCoupes = () => { try { coupe = localStorage.getItem(CLE) === "non"; } catch { /* pas de stockage : les sons restent */ } return coupe; };
export const couperSons = (v: boolean) => { coupe = v; try { localStorage.setItem(CLE, v ? "non" : "oui"); } catch { /* idem */ } if (v && sortie && ctx) sortie.gain.setTargetAtTime(0, ctx.currentTime, 0.03); };
/** L'état de Jarvis règle le volume : silence quand il écoute, retrait quand il parle. */
export const etatSons = (e: string) => { etat = e; if (e === "listening" && sortie && ctx) sortie.gain.setTargetAtTime(0, ctx.currentTime, 0.04); };

export function jouer(son: Son, r: Reglage = {}) {
  if (typeof window === "undefined") return; const t = performance.now(), ecart = son === "carte" || son === "clic" ? 35 : son === "jaillir" || son === "trouver" ? 90 : 260;
  if (coupe || (etat === "listening" && !r.ecoute) || document.hidden || t - (dernier[son] ?? -1e9) < ecart) return; dernier[son] = t;
  const j = (window as unknown as { __jarvisSons?: { son: Son; t: number; r: Reglage }[] }); (j.__jarvisSons ||= []).push({ son, t, r }); if (j.__jarvisSons.length > 200) j.__jarvisSons.shift();   // la bande-son des films, et les tests
  try {
    if (!ctx) { ctx = new AudioContext(); const l = ctx.createDynamicsCompressor(); l.threshold.value = -16; l.ratio.value = 8; sortie = ctx.createGain(); sortie.connect(l); l.connect(ctx.destination); }
    if (ctx.state === "suspended") void ctx.resume(); sortie!.gain.cancelScheduledValues(ctx.currentTime); sortie!.gain.setTargetAtTime((etat === "speaking" ? 0.2 : etat === "listening" ? 0.18 : 0.55) * (nuit() ? 0.45 : 1), ctx.currentTime, 0.02); poser(ctx, sortie!, son, ctx.currentTime + 0.01, r);
  } catch { /* pas de sortie audio : l'image suffit */ }
}
/** La bande-son d'une suite de sons (films) : gauche et droite, 44,1 kHz. */
export async function bandeSon(suite: { son: Son; t: number; r: Reglage }[], secondes: number): Promise<Float32Array[]> {
  const c = new OfflineAudioContext(2, Math.ceil(secondes * 44100), 44100), l = c.createDynamicsCompressor(), g = c.createGain(); l.threshold.value = -16; l.ratio.value = 8; g.gain.value = 0.55; g.connect(l); l.connect(c.destination); suite.forEach((x) => poser(c, g, x.son, Math.max(0, x.t), x.r)); const b = await c.startRendering(); return [b.getChannelData(0), b.getChannelData(1)];
}
