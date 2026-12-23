/* La roue du check système en 3D (22/12, docs/claude/handoff/2026-12-22-check-systeme/) : une carte par point autour de l'orbe
 * de Jarvis. Elle s'arrête sur chaque contrôle ; à la fin, ce qui va bien se replie dans l'anneau. Un clic la fait éclater, elle
 * se recompose sur le côté, et la carte choisie se détache ; le détail pousse autour d'elle (Detail.tsx). On la jette dans l'orbe pour la confier
 * à Jarvis. On ne quitte jamais la roue : tout se passe dans la même scène. Les textes sont dans Roue.tsx. */
import * as THREE from "three";
import { FORME_ETAT, NUAGE_FRAGMENT, NUAGE_VERTEX, ONDES, fibonacci, souffle, versForme } from "@/components/hud/houle";
import { RANG, type Palette, type PointRoue, type Systeme, type Verdict } from "./types";

export type Mode = "naissance" | "check" | "libre" | "detail";
export type Analyseur = { frequencyBinCount: number; getByteFrequencyData(a: Uint8Array): void };
export type Place = { x: number; y: number; l: number; h: number; ox: number; oy: number; or: number;
  arc: { x: number; y: number; a: number }[] };   // le bout de chaque rayon sur l'anneau, et ce qu'il en reste à voir (0 à 1)
export type Rappels = { vu: (i: number) => void; systeme: (i: number) => void; devant: (i: number) => void; ouvrir: (i: number) => void; confier: () => void; glisse: (g: "" | "loin" | "pres") => void; place: (p: Place) => void; fini: () => void; perdu: () => void };

const TAU = Math.PI * 2, mix = (a: number, b: number, t: number) => a + (b - a) * t, borne = (x: number, a: number, b: number) => Math.max(a, Math.min(b, x));
const doux = (t: number) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);
const POLICE = '"Saira Semi Condensed", system-ui, sans-serif';
const LC = 2.75, HC = 0.93;   // une carte

type Piece = { o: THREE.Object3D; p: THREE.Vector3; r: THREE.Euler; d: THREE.Vector3; w: THREE.Vector3 };
type Segment = { g: THREE.Group; tex: THREE.CanvasTexture; face: THREE.MeshBasicMaterial; bord: THREE.MeshStandardMaterial; carte: THREE.Mesh; metal: THREE.MeshStandardMaterial;
  arc: THREE.MeshStandardMaterial; perle: THREE.MeshStandardMaterial; boule: THREE.Mesh; rayon: THREE.Mesh; rm: THREE.MeshBasicMaterial; halo: THREE.Sprite; hm: THREE.SpriteMaterial;
  com: THREE.Sprite; cm: THREE.SpriteMaterial; cb: THREE.QuadraticBezierCurve3; pieces: Piece[]; choc: number; sel: number; flip: number; plie: number; ph: number };

export class SceneRoue {
  mode: Mode = "naissance";
  front = 0;
  private T = 0; private temps = 0; private angle = 2.2; private but = 0; private vit = 0; private ecl = 0; private pause = 0; private idx = 0;
  private W = 1; private H = 1; private dpr = 1; private raf = 0; private avant = performance.now(); private morte = false;
  private tient = false; private px = 0; private py = 0; private trajet = 0; private tour = 0; private vt = 0; private cumul = 0;
  private rendu: THREE.WebGLRenderer; private sc = new THREE.Scene(); private ca = new THREE.PerspectiveCamera(36, 1, 0.1, 120);
  private socle = new THREE.Group(); private roue = new THREE.Group(); private segs: Segment[] = []; private secteurs: { m: THREE.MeshBasicMaterial; nm: THREE.MeshBasicMaterial; c: HTMLCanvasElement; t: THREE.CanvasTexture }[] = [];
  private R: number; private PAS: number; private lueur: THREE.CanvasTexture; private gerbe: THREE.Points; private gd: Float32Array; private gm: THREE.PointsMaterial; private gt = 9;
  private so = new THREE.Scene(); private co = new THREE.PerspectiveCamera(36, 1, 0.1, 50); private orbe: THREE.Points; private om: THREE.ShaderMaterial;
  private U: Record<string, THREE.IUniform>; private ondes = Array.from({ length: ONDES }, () => ({ a: 9, f: 0 })); private env = 0; private brut = 0; private spectre: Uint8Array | null = null;
  private v3 = new THREE.Vector3(); private rc = new THREE.Raycaster(); private ro: ResizeObserver; private fins: (() => void)[] = [];
  private calme = !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
  etatJarvis = "idle"; analyseur: Analyseur | null = null;
  private boum = 9;                                          // le temps depuis l'éclatement
  private carteVol: THREE.Mesh; private vm: THREE.MeshBasicMaterial; private vb: THREE.MeshStandardMaterial; private vol = 0; private avale = 0; private ouverte = -1;
  private tire = new THREE.Vector3(); private porte = false;
  private moyeu = { x: 0, y: 0, r: 60 };

  constructor(private toile: HTMLCanvasElement, private syst: Systeme[], private pts: PointRoue[], private pal: Palette, private jour: boolean, private rap: Rappels) {
    const nb = pts.length;
    this.PAS = TAU / nb; this.R = Math.max(5, (nb * 1.085) / TAU);
    this.rendu = new THREE.WebGLRenderer({ canvas: toile, alpha: true, antialias: true, premultipliedAlpha: true });
    this.rendu.setClearColor(0, 0); this.rendu.autoClear = false;
    this.lueur = this.faireLueur();
    this.sc.add(this.socle, new THREE.AmbientLight(0xffffff, 1.1)); this.socle.add(this.roue); this.socle.scale.setScalar(5 / this.R);
    const l1 = new THREE.DirectionalLight(0xffffff, 3); l1.position.set(6, 9, 14); this.sc.add(l1);
    const l2 = new THREE.PointLight(0x66ccff, 60); l2.position.set(0, 0, 2.5); this.socle.add(l2);
    this.construire();
    this.syst.forEach((_, i) => this.secteur(i));
    const n = 900, geo = new THREE.BufferGeometry(); this.gd = new Float32Array(n * 3);
    for (let i = 0; i < n; i++) { const z = Math.random() * 2 - 1, a = Math.random() * TAU, r = Math.sqrt(1 - z * z), v = 1.5 + Math.random() * Math.random() * 13; this.gd.set([Math.cos(a) * r * v, Math.sin(a) * r * v, z * v], i * 3); }
    geo.setAttribute("position", new THREE.BufferAttribute(new Float32Array(n * 3), 3));
    this.gm = new THREE.PointsMaterial({ size: 0.12, map: this.lueur, transparent: true, depthWrite: false });
    this.gerbe = new THREE.Points(geo, this.gm); this.gerbe.frustumCulled = false; this.gerbe.visible = false; this.sc.add(this.gerbe);
    // l'orbe de Jarvis, dans sa propre vue : elle reste ronde où qu'elle soit
    this.co.position.z = 1.6 / Math.tan(Math.PI / 10);
    this.U = { t: { value: 0 }, energie: { value: 0 }, plisForce: { value: 1 }, forme: { value: 0 }, px: { value: 1 }, plonge: { value: 0 }, uLight: { value: 0 },
      ondeDir: { value: Array.from({ length: ONDES }, () => new THREE.Vector3(1, 0, 0)) }, onde: { value: Array(ONDES).fill(9) }, ondeAmp: { value: Array(ONDES).fill(0) } };
    const no = 42000, og = new THREE.BufferGeometry(), h = new Float32Array(no); for (let i = 0; i < no; i++) h[i] = Math.random();
    og.setAttribute("position", new THREE.BufferAttribute(fibonacci(no), 3)); og.setAttribute("h", new THREE.BufferAttribute(h, 1));
    this.om = new THREE.ShaderMaterial({ uniforms: this.U, vertexShader: NUAGE_VERTEX, fragmentShader: NUAGE_FRAGMENT, transparent: true, depthTest: false, depthWrite: false,
      blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneFactor });
    this.orbe = new THREE.Points(og, this.om); this.orbe.frustumCulled = false; this.orbe.rotation.x = 0.32; this.so.add(this.orbe);
    this.vm = new THREE.MeshBasicMaterial({ transparent: true, depthTest: false }); this.vb = new THREE.MeshStandardMaterial({ metalness: 0.75, roughness: 0.28, transparent: true, depthTest: false });
    this.carteVol = new THREE.Mesh(new THREE.BoxGeometry(LC, HC, 0.07), [this.vb, this.vb, this.vb, this.vb, this.vm, this.vb]); this.carteVol.visible = false; this.carteVol.renderOrder = 9; this.sc.add(this.carteVol);
    this.gestes();
    this.ro = new ResizeObserver(() => this.taille()); this.ro.observe(toile.parentElement || toile); this.taille();
    this.theme(pal, jour);
    this.ecouter(toile, "webglcontextlost", (e) => { e.preventDefault(); rap.perdu(); });
    this.ecouter(document, "visibilitychange", () => { cancelAnimationFrame(this.raf); if (!document.hidden && !this.morte) { this.avant = performance.now(); this.raf = requestAnimationFrame(this.image); } });
    document.fonts?.load(`600 40px ${POLICE}`).then(() => { if (!this.morte) this.theme(this.pal, this.jour); }).catch(() => {});
    this.raf = requestAnimationFrame(this.image);
  }

  // ── ce que Roue.tsx demande ──
  /** Un constat a changé : la carte se redessine et fait un tour sur elle-même. */
  carte(i: number, force = 1) { const s = this.segs[i]; if (!s) return; this.peindre(i); s.flip = 1; this.choc(i, force); }
  vers(i: number, tour = 0) { const c = -i * this.PAS; this.but = c + Math.round((this.angle - c) / TAU) * TAU - tour * TAU; this.vit = 0; }
  /** Fin du check, ou « aller au résultat » : la roue est à la personne. */
  liberer(vers: number) { this.mode = "libre"; this.pts.forEach((_, i) => this.peindre(i)); this.front = -1; this.vers(vers, this.calme ? 0 : 1); }
  /** La carte se détache, la roue éclate puis se recompose à gauche. Déjà ouverte : on passe à l'autre carte sans refermer. */
  ouvrir(i: number) {
    const s = this.segs[i]; if (!s) return;
    this.mode = "detail"; this.front = this.ouverte = i; this.vers(i); this.vol = 0; this.avale = 0; this.boum = 0; this.porte = false; this.tire.set(0, 0, 0);
    this.sc.updateMatrixWorld(); s.carte.getWorldPosition(this.depart.p); s.carte.getWorldQuaternion(this.depart.q); this.depart.s = s.carte.getWorldScale(this.v3).x;
    this.vm.map = s.tex; this.vm.needsUpdate = true; this.gerbe.position.copy(this.depart.p); this.gm.color.set(this.teinte(i)); this.gt = 0; this.choc(i, 1.5);
  }
  private depart = { p: new THREE.Vector3(), q: new THREE.Quaternion(), s: 1 };
  /** La carte rentre à sa place, la roue revient au centre. */
  refermer() { if (this.mode === "detail") { this.mode = "libre"; } }
  /** La carte plonge dans l'orbe : Jarvis s'en occupe. */
  confier() { if (this.mode !== "detail" || this.avale) return; this.avale = 0.001; this.porte = false; this.rap.glisse(""); }

  theme(pal: Palette, jour: boolean) {
    this.pal = pal; this.jour = jour;
    this.pts.forEach((_, i) => this.peindre(i)); this.syst.forEach((_, i) => this.nommer(i));
    const b = jour ? THREE.NormalBlending : THREE.AdditiveBlending;
    for (const s of this.segs) for (const m of [s.rm, s.hm, s.cm]) { m.blending = b; m.needsUpdate = true; }
    this.gm.blending = b; this.gm.needsUpdate = true; this.U.uLight.value = jour ? 1 : 0; this.om.blendDst = jour ? THREE.OneMinusSrcAlphaFactor : THREE.OneFactor; this.om.needsUpdate = true;
  }
  detruire() {
    this.morte = true; cancelAnimationFrame(this.raf); this.ro.disconnect(); this.fins.forEach((f) => f());
    for (const sc of [this.sc, this.so]) sc.traverse((o) => { const m = o as THREE.Mesh; m.geometry?.dispose(); for (const x of [m.material].flat()) { (x as THREE.MeshBasicMaterial | undefined)?.map?.dispose(); (x as THREE.Material | undefined)?.dispose(); } });
    this.rendu.dispose();
  }

  // ── la construction ──
  private ecouter(c: EventTarget, t: string, f: (e: Event) => void, o?: AddEventListenerOptions) { c.addEventListener(t, f, o); this.fins.push(() => c.removeEventListener(t, f, o)); }
  private teinte(i: number) { const p = this.pts[i]; return p.vu ? this.pal[p.v] : this.pal.attente; }
  private faireLueur() { const c = document.createElement("canvas"); c.width = c.height = 128; const g = c.getContext("2d")!, d = g.createRadialGradient(64, 64, 0, 64, 64, 64); d.addColorStop(0, "#fff"); d.addColorStop(0.25, "#ffffff88"); d.addColorStop(1, "#fff0"); g.fillStyle = d; g.fillRect(0, 0, 128, 128); return new THREE.CanvasTexture(c); }
  private toileTexte(l: number, h: number) { const c = document.createElement("canvas"); c.width = l; c.height = h; const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = this.rendu.capabilities.getMaxAnisotropy(); return { c, t }; }

  private peindre(i: number) {
    const p = this.pts[i], s = this.segs[i], g = (s.tex.image as HTMLCanvasElement).getContext("2d")!, k = this.teinte(i), P = this.pal;
    g.clearRect(0, 0, 768, 260); g.fillStyle = P.carte; g.fillRect(0, 0, 768, 260);
    const d = g.createLinearGradient(0, 0, 768, 0); d.addColorStop(0, k + (p.vu ? (p.v === "ok" ? "55" : "99") : "33")); d.addColorStop(0.75, k + "11"); g.fillStyle = d; g.fillRect(0, 0, 768, 260);
    g.fillStyle = k; g.fillRect(0, 0, 16, 260); g.strokeStyle = k; g.lineWidth = 7; g.strokeRect(3, 3, 762, 254);
    g.textBaseline = "alphabetic"; g.fillStyle = P.encre; g.font = `600 72px ${POLICE}`; g.fillText(p.n, 48, 110, 560);
    g.font = `500 45px ${POLICE}`; g.fillStyle = p.vu ? P.encre : P.doux; g.globalAlpha = 0.86; g.fillText(p.vu ? p.r?.d || "" : "En attente", 48, 194, 690); g.globalAlpha = 1;
    g.font = "500 32px ui-monospace, monospace"; g.fillStyle = k; g.textAlign = "right"; g.fillText(p.code, 738, 60); g.textAlign = "left"; s.tex.needsUpdate = true;
  }

  private construire() {
    const { R, PAS } = this, V = (x: number, y: number, z: number) => new THREE.Vector3(x, y, z), rnd = Math.random, gr = R / 5;
    const gc = new THREE.BoxGeometry(LC, HC, 0.07), gb = new THREE.SphereGeometry(0.15, 24, 16), gt = new THREE.TorusGeometry(R, 0.055, 8, 6, PAS * 0.9), gt2 = new THREE.TorusGeometry(R - 0.42, 0.025, 6, 6, PAS * 0.94),
      gd = new THREE.BoxGeometry(0.34, 0.035, 0.035), gp = new THREE.CylinderGeometry(0.02, 0.02, 0.7, 6), std = (o = {}) => new THREE.MeshStandardMaterial({ metalness: 0.75, roughness: 0.28, transparent: true, ...o });
    this.pts.forEach((_, i) => {
      const g = new THREE.Group(); g.rotation.z = i * PAS; this.roue.add(g);
      const { t: tex } = this.toileTexte(768, 260), face = new THREE.MeshBasicMaterial({ map: tex, transparent: true }), bord = std(), metal = std(), arc = std(), perle = std({ metalness: 0.3 });
      const carte = new THREE.Mesh(gc, [bord, bord, bord, bord, face, bord]); carte.position.x = R + 0.42 + LC / 2; carte.userData.i = i;
      const a1 = new THREE.Mesh(gt, arc), a2 = new THREE.Mesh(gt2, metal), a3 = new THREE.Mesh(gt, metal); a1.rotation.z = a2.rotation.z = a3.rotation.z = -PAS * 0.45; a3.position.z = -0.75;
      const boule = new THREE.Mesh(gb, perle); boule.position.x = R + 0.1; const dent = new THREE.Mesh(gd, metal); dent.position.x = R - 0.21;
      const pont = new THREE.Mesh(gp, metal); pont.rotation.x = Math.PI / 2; pont.position.set(R, 0, -0.37);
      const cb = new THREE.QuadraticBezierCurve3(V(1.42 * gr, 0, 0), V(R * 0.6, 0.16 * (i % 2 ? 1 : -1), 0.55), V(R - 0.1, 0, 0)), rm = new THREE.MeshBasicMaterial({ transparent: true, depthWrite: false }), rayon = new THREE.Mesh(new THREE.TubeGeometry(cb, 24, 0.014, 5), rm);
      const hm = new THREE.SpriteMaterial({ map: this.lueur, transparent: true, depthWrite: false }), halo = new THREE.Sprite(hm); halo.position.x = R + 0.1;
      const cm = new THREE.SpriteMaterial({ map: this.lueur, transparent: true, depthWrite: false }), com = new THREE.Sprite(cm);
      g.add(carte, a1, a2, a3, boule, dent, pont, rayon, halo, com);
      const pieces = [carte, a1, a2, a3, boule, dent, pont].map((o) => ({ o, p: o.position.clone(), r: o.rotation.clone(), d: V(1.2 + rnd() * 5, (rnd() - 0.5) * 9, (rnd() - 0.35) * 12), w: V((rnd() - 0.5) * 7, (rnd() - 0.5) * 7, (rnd() - 0.5) * 5) }));
      this.segs.push({ g, tex, face, bord, carte, metal, arc, perle, boule, rayon, rm, halo, hm, com, cm, cb, pieces, choc: 0, sel: 0, flip: 0, plie: 0, ph: rnd() });
    });
  }

  /** L'arc intérieur d'un système, à la couleur de son pire point, et son nom. */
  private secteur(i: number) {
    const js = this.pts.flatMap((p, j) => (p.s === i ? [j] : [])), a0 = (js[0] - 0.42) * this.PAS, a1 = (js[js.length - 1] + 0.42) * this.PAS, R = this.R;
    const m = new THREE.MeshBasicMaterial({ transparent: true, side: THREE.DoubleSide, depthWrite: false }), arc = new THREE.Mesh(new THREE.RingGeometry(R - 0.98, R - 0.72, 48, 1, a0, a1 - a0), m);
    const { c, t } = this.toileTexte(512, 110), nm = new THREE.MeshBasicMaterial({ map: t, transparent: true, depthWrite: false, side: THREE.DoubleSide }), nom = new THREE.Mesh(new THREE.PlaneGeometry(1.75, 0.376), nm), g = new THREE.Group();
    nom.position.set(R - 1.98, 0, 0.12); g.rotation.z = (a0 + a1) / 2; g.add(nom); this.roue.add(arc, g); this.secteurs.push({ m, nm, c, t });
  }
  private nommer(i: number) { const { c, t } = this.secteurs[i], g = c.getContext("2d")!; g.clearRect(0, 0, 512, 110); g.font = `600 74px ${POLICE}`; g.textAlign = "right"; g.textBaseline = "middle"; g.fillStyle = this.pal.encre; g.fillText(this.syst[i].n, 500, 58, 490); t.needsUpdate = true; }
  private choc(i: number, f: number) { this.segs[i].choc = f; this.onde(RANG[this.pts[i].v] > 1 ? 0.13 : 0.05, true); }
  private onde(f: number, cote = false) { const k = this.ondes.reduce((a, o, j) => (o.f < this.ondes[a].f ? j : a), 0), d = (this.U.ondeDir.value as THREE.Vector3[])[k]; this.ondes[k] = { a: 0, f }; if (cote) d.set(0.8, 0, 0.6).applyAxisAngle(new THREE.Vector3(0, 1, 0), -this.orbe.rotation.y).normalize(); else d.randomDirection(); }

  private taille() {
    const r = (this.toile.parentElement || this.toile).getBoundingClientRect(); this.W = Math.max(1, r.width); this.H = Math.max(1, r.height); this.dpr = Math.min(window.devicePixelRatio || 1, 2);
    this.rendu.setPixelRatio(this.dpr); this.rendu.setSize(this.W, this.H, false); this.ca.aspect = this.W / this.H; this.ca.updateProjectionMatrix();
  }

  // ── les gestes : tirer fait tourner la roue, glisser de côté change l'angle de vue ──
  private sous(e: PointerEvent) { const r = this.toile.getBoundingClientRect(); this.rc.setFromCamera(new THREE.Vector2(((e.clientX - r.left) / this.W) * 2 - 1, 1 - ((e.clientY - r.top) / this.H) * 2), this.ca); const h = this.rc.intersectObjects(this.segs.map((s) => s.carte), false)[0]; return h ? (h.object.userData.i as number) : -1; }
  private gestes() {
    const G = this.toile, cran = () => { this.but = Math.round(this.angle / this.PAS) * this.PAS; };
    this.ecouter(G, "pointerdown", (ev) => { const e = ev as PointerEvent;
      if (this.mode === "detail") {   // prendre la carte, ou toucher la roue pour choisir une autre carte
        if (this.avale) return; if (this.surCarte(e)) { this.porte = true; this.trajet = 0; this.px = e.clientX; this.py = e.clientY; G.setPointerCapture(e.pointerId); G.style.cursor = "grabbing"; this.rap.glisse("loin"); return; }
        const i = this.sous(e); if (i >= 0 && i !== this.ouverte) this.rap.ouvrir(i); else if (i < 0) this.rap.ouvrir(-1); return;
      }
      if (this.mode !== "libre") return; this.tient = true; this.px = e.clientX; this.py = e.clientY; this.trajet = 0; this.vit = 0; this.vt = performance.now(); G.setPointerCapture(e.pointerId); G.style.cursor = "grabbing"; });
    this.ecouter(G, "pointermove", (ev) => {
      const e = ev as PointerEvent;
      if (this.porte) { const u = this.unites(3); this.tire.x += (e.clientX - this.px) * u; this.tire.y -= (e.clientY - this.py) * u; this.px = e.clientX; this.py = e.clientY; this.rap.glisse(this.pres() ? "pres" : "loin"); return; }
      if (this.mode === "detail") { G.style.cursor = this.surCarte(e) ? "grab" : this.sous(e) >= 0 ? "pointer" : "default"; return; }
      if (!this.tient) { G.style.cursor = this.mode !== "libre" ? "default" : this.sous(e) >= 0 ? "pointer" : "grab"; return; }
      const dx = e.clientX - this.px, dy = e.clientY - this.py, n = performance.now(), d = -dy * 0.0042; this.px = e.clientX; this.py = e.clientY; this.trajet += Math.abs(dx) + Math.abs(dy);
      this.angle += d; this.tour = borne(this.tour + dx * 0.0022, -0.5, 0.42); this.vit = mix(this.vit, d / Math.max(0.008, (n - this.vt) / 1000), 0.45); this.vt = n;
    });
    const lache = (ev: Event) => {
      if (this.porte) { this.porte = false; G.style.cursor = "grab"; if (ev.type === "pointerup" && this.pres()) this.rap.confier(); else this.rap.glisse(""); return; }
      if (!this.tient) return; const e = ev as PointerEvent; this.tient = false; G.style.cursor = "grab";
      if (this.trajet < 6) { cran(); this.vit = 0; const i = e.type === "pointerup" ? this.sous(e) : -1; if (i >= 0) { if (i === this.front) this.rap.ouvrir(i); else this.vers(i); } return; }
      this.vit = performance.now() - this.vt > 90 ? 0 : borne(this.vit, -9, 9); if (Math.abs(this.vit) <= 0.25) cran();
    };
    this.ecouter(G, "pointerup", lache); this.ecouter(G, "pointercancel", lache);
    this.ecouter(G, "wheel", (ev) => { const e = ev as WheelEvent; e.preventDefault(); if (this.mode !== "libre" && this.mode !== "detail") return; this.cumul += e.deltaY; if (Math.abs(this.cumul) > 45) { this.pas(Math.sign(this.cumul)); this.cumul = 0; } }, { passive: false });
  }
  private surCarte(e: PointerEvent) { const r = this.toile.getBoundingClientRect(); if (!this.carteVol.visible) return false; this.rc.setFromCamera(new THREE.Vector2(((e.clientX - r.left) / this.W) * 2 - 1, 1 - ((e.clientY - r.top) / this.H) * 2), this.ca); return this.rc.intersectObject(this.carteVol, false).length > 0; }
  private unites(z: number) { return (2 * (this.ca.position.z - z) * Math.tan(Math.PI / 10)) / this.H; }   // un pixel, en unités du monde, à cette profondeur
  private pres() { this.v3.copy(this.carteVol.position).project(this.ca); return Math.hypot(((this.v3.x + 1) * this.W) / 2 - this.moyeu.x, ((1 - this.v3.y) * this.H) / 2 - this.moyeu.y) < this.moyeu.r * 1.9 + 40; }
  /** Une carte plus loin. En détail, la molette passe au problème suivant : la carte ouverte change sans refermer. */
  pas(n: number) {
    if (this.mode === "detail" && !this.avale) { const N = this.pts.length; for (let k = 1; k <= N; k++) { const i = (this.ouverte + n * k + N * k) % N; if (RANG[this.pts[i].v] >= 1) { if (i !== this.ouverte) this.rap.ouvrir(i); return; } } return; }
    if (this.mode !== "libre") return; this.vit = 0; this.but = Math.round(this.but / this.PAS - n) * this.PAS; }

  // ── le temps ──
  private avancer(dt: number) {
    this.temps += dt; const { PAS, pts } = this;
    if (this.mode === "naissance") { this.T += dt; this.angle = this.but = mix(2.2, 0, doux(borne((this.T - 0.2) / 2.6, 0, 1))); if (this.T > 2.9 || this.calme) { this.T = 9; this.mode = "check"; this.angle = this.but = 0; this.pause = 0.15; this.front = 0; this.rap.systeme(0); } return; }
    if (this.mode === "check") {
      this.pause -= dt;
      if (Math.abs(this.but - this.angle) < 0.012 && this.pause <= 0) {
        const p = pts[this.idx];
        if (!p.vu) { if (p.r) { p.vu = true; this.front = this.idx; this.carte(this.idx); this.pause = RANG[p.v] > 1 ? 0.75 : 0.14; this.rap.vu(this.idx); } }   // pas encore de réponse du Core : la roue attend ici
        else if (++this.idx < pts.length) { if (pts[this.idx].s !== p.s) { this.pause = 0.12; this.rap.systeme(pts[this.idx].s); } this.but = -this.idx * PAS; } else { this.pause = 1e9; this.rap.fini(); }
      }
    }
    if (!this.tient) { if (Math.abs(this.vit) > 0.25) { this.angle += this.vit * dt; this.vit *= Math.exp(-dt * 2.1); if (Math.abs(this.vit) <= 0.25) { this.but = Math.round(this.angle / PAS) * PAS; this.vit = 0; } } else this.angle += (this.but - this.angle) * (1 - Math.exp(-dt * (this.calme ? 60 : this.mode === "check" ? 15 : 5.5))); }
    if (this.mode === "libre") { const n = pts.length, f = ((Math.round(-this.angle / PAS) % n) + n) % n; if (f !== this.front) { this.front = f; this.rap.devant(f); if (RANG[pts[f].v] > 1) this.segs[f].choc = 0.5; } }
    this.ecl += ((this.mode === "detail" ? 1 : 0) - this.ecl) * (1 - Math.exp(-dt * (this.calme ? 60 : 3.4))); this.boum += dt;
  }

  private image = (ms: number) => {
    if (this.morte) return; this.raf = requestAnimationFrame(this.image);
    const dt = Math.min(0.05, Math.max(0, (ms - this.avant) / 1000)); this.avant = ms; this.avancer(dt); this.placer(dt);
    this.rendu.clear(); this.rendu.setViewport(0, 0, this.W, this.H); this.rendu.render(this.sc, this.ca); this.jarvis(dt);
  };

  private zoom() { return this.mode === "naissance" ? mix(44, 20.5, doux(borne(this.T / 2.7, 0, 1))) : 20.5 - this.ecl * 0.6; }
  private placer(dt: number) {
    const e = doux(borne(this.ecl, 0, 1)), na = this.mode === "naissance", pal = this.pal, T = this.T, gr = this.R / 5, N = this.segs.length, lib = this.mode === "libre" || this.mode === "detail";
    this.ca.position.set(0, 0.3, this.zoom()); this.ca.lookAt(0, 0, 0); this.socle.position.x = mix(-1.15, -7.5, e); this.socle.scale.setScalar((5 / this.R) * mix(1, 0.86, e));
    this.socle.rotation.set(0.1 + Math.sin(this.temps * 0.35) * 0.015, mix(-0.66 + this.tour, -0.74, e) + Math.sin(this.temps * 0.27) * 0.03 + (na ? -1.6 * (1 - doux(borne(T / 2.7, 0, 1))) : 0), 0); this.roue.rotation.z = this.angle;
    // l'éclatement : tout part, puis se recompose pendant que la roue glisse
    const b = this.boum, souffleur = this.calme || b > 1.7 ? 0 : b < 0.32 ? 1 - Math.pow(1 - b / 0.32, 3) : 1 - doux(borne((b - 0.32) / 1.35, 0, 1));
    this.segs.forEach((s, i) => {
      const p = this.pts[i], k = this.teinte(i), devant = i === this.front && !na, mal = p.vu && RANG[p.v] > 1, bat = mal ? 0.5 + 0.5 * Math.sin(this.temps * (p.v === "crit" ? 5 : 2.8) + i) : 0, partie = i === this.ouverte && this.carteVol.visible;
      s.sel += ((devant && this.mode !== "detail" ? 1 : 0) - s.sel) * (1 - Math.exp(-dt * 9)); s.choc = Math.max(0, s.choc - dt * 1.5); s.flip = Math.max(0, s.flip - dt * 2.6);
      s.plie += ((lib && (this.mode === "detail" || ((p.v === "ok" || p.v === "pause") && !devant)) ? 1 : 0) - s.plie) * (1 - Math.exp(-dt * (2.2 + s.ph * 3)));   // ce qui va bien rentre dans l'anneau, chacun à son rythme
      const nn = na ? doux(borne((T - 0.35 - i * (1.3 / N)) / 0.6, 0, 1)) : 1, op = mix(1, 0.5, e), ecart = Math.min(Math.abs(i - this.front), N - Math.abs(i - this.front)), x = souffleur * (0.22 + 0.5 / (1 + ecart * 0.35)); s.g.visible = nn > 0.001;
      for (const q of s.pieces) { q.o.position.copy(q.p).addScaledVector(q.d, x); q.o.rotation.set(q.r.x + q.w.x * x, q.r.y + q.w.y * x, q.r.z + q.w.z * x); }
      const l = mix(1, 0.2, s.plie), g = nn * (1 + s.sel * (1.42 * gr - 1) + s.choc * 0.12);
      s.carte.position.x += s.sel * 0.55 - (1 - nn) * 4 - ((1 - l) * LC) / 2; s.carte.position.z += s.sel * 0.95; s.carte.rotation.x += doux(s.flip) * TAU; s.carte.scale.set(Math.max(0.001, g * l), Math.max(0.001, g * mix(1, 0.62, s.plie)), Math.max(0.001, g)); s.carte.visible = !partie;
      s.face.opacity = op * nn * (this.mode === "check" && !p.vu ? 0.55 : mix(1, 0.55, s.plie)) * (1 - e * 0.75); s.bord.color.set(k); s.bord.emissive.set(k).multiplyScalar(0.35); s.bord.opacity = op * (1 - e * 0.75);
      s.metal.color.set(pal.metal); s.metal.opacity = op * nn; s.arc.color.set(p.vu ? k : pal.metal); s.arc.emissive.set(k).multiplyScalar(p.vu ? 0.35 : 0); s.arc.opacity = op * nn;
      s.perle.color.set(k); s.perle.emissive.set(k).multiplyScalar(0.8); s.perle.opacity = op * nn; s.boule.scale.setScalar(Math.max(0.001, nn * (1 + (mal ? 0.35 : 0) + s.sel * 0.5 + s.choc * 0.8)));
      const calmeV = mix(1, 0.4, s.plie), fin = 1 - souffleur;
      s.rm.color.set(k); s.rm.opacity = (s.sel * 0.95 + (mal ? 0.55 : 0.24) * calmeV + s.choc) * fin * nn * op * (1 - e * 0.92); s.rayon.scale.set(1, 1 + s.sel * 2.2, 1 + s.sel * 2.2);
      s.hm.color.set(k); s.hm.opacity = ((p.vu ? 0.3 : 0.08) * calmeV + bat * 0.4 + s.sel * 0.35 + s.choc * 0.7) * fin * nn * op * (this.jour ? 0.7 : 1); s.halo.scale.setScalar(0.8 + (mal ? 0.7 : 0) + s.sel * 1.3 + s.choc * 3.2);
      const u = na ? borne((T - 0.3 - i * (1.3 / N)) / 0.6, 0, 1) : (this.temps * 0.35 + s.ph) % 1; s.cb.getPoint(u, s.com.position); s.cm.color.set(na ? pal.jarvis : k); s.cm.opacity = (na ? (u > 0 && u < 1 ? 1 : 0) : devant ? 1 : 0.4 * calmeV) * fin * op * (1 - e); s.com.scale.setScalar(na ? 1 : devant ? 0.5 : 0.17);
    });
    this.secteurs.forEach((s, i) => { const v = this.pts.reduce<Verdict | null>((a, p) => (p.s === i && p.vu && (a === null || RANG[p.v] > RANG[a]) ? p.v : a), null), act = this.pts[this.front]?.s === i && !na, o = (1 - souffleur) * mix(1, 0.55, e) * (na ? borne(T - 1.7, 0, 1) : 1); s.m.color.set(v ? pal[v] : pal.secteur); s.m.opacity = (act ? 0.95 : 0.45) * o; s.nm.opacity = (act ? 1 : 0.55) * o; });
    this.gerbe.visible = this.gt < 2.2; if (this.gerbe.visible) { this.gt += dt; const a = this.gerbe.geometry.attributes.position as THREE.BufferAttribute, f = (1 - Math.exp(-this.gt * 2.4)) * 0.7; for (let i = 0; i < this.gd.length; i++) a.array[i] = this.gd[i] * f; a.needsUpdate = true; this.gm.opacity = borne(1.3 - this.gt * 0.75, 0, 1); }
    this.envoler(dt);
  }

  /** La carte détachée : elle vient vers la personne, se laisse porter, revient à sa place, ou plonge dans l'orbe. */
  private envoler(dt: number) {
    const i = this.ouverte, c = this.carteVol, v3 = this.v3; if (i < 0) return;
    const but = this.mode === "detail" ? 1 : 0; this.vol = this.calme ? but : borne(this.vol + (but ? dt / 0.95 : -dt / 0.6), 0, 1);
    if (!but && this.vol <= 0) { c.visible = false; this.ouverte = -1; this.rap.glisse(""); return; }
    c.visible = true; const s = this.segs[i], k = this.teinte(i), t = doux(this.vol), larg = this.unites(3) * this.W, cx = larg * 0.035;
    if (!but) { s.carte.getWorldPosition(this.depart.p); s.carte.getWorldQuaternion(this.depart.q); this.depart.s = (5 / this.R) * 1.42 * (this.R / 5); }
    const ech = Math.min(1.3, (larg * 0.26) / LC), cible = new THREE.Vector3(cx, 2.35 + Math.sin(this.temps * 1.1) * 0.05, 3), P = this.depart.p.clone().lerp(cible, t); P.z += Math.sin(Math.PI * t) * 3.2; P.y += Math.sin(Math.PI * t) * 0.8;
    if (!this.porte && !this.avale) this.tire.multiplyScalar(Math.exp(-dt * 7)); P.add(this.tire);
    let g = mix(this.depart.s, ech, t) * (this.porte ? 0.82 : 1);
    if (this.avale) {   // avalée : elle file au moyeu, rapetisse, et l'orbe s'éclaire
      this.avale = Math.min(1, this.avale + dt / 0.7); const a = this.avale * this.avale * (3 - 2 * this.avale); this.socle.getWorldPosition(v3); P.lerp(v3, a); P.z += Math.sin(Math.PI * a) * 1.5; g *= 1 - a * 0.96;
      if (this.avale >= 1) { this.gerbe.position.copy(v3); this.gm.color.set(this.pal.jarvis); this.gt = 0.2; this.onde(0.16); this.onde(0.12); this.avale = 0; this.vol = 0; c.visible = false; this.ouverte = -1; this.tire.set(0, 0, 0); this.mode = "libre"; this.peindre(i); this.segs[i].flip = 1; this.segs[i].choc = 1; return; }
    }
    c.position.copy(P); c.scale.setScalar(Math.max(0.001, g)); this.q2.setFromEuler(new THREE.Euler(borne(-this.tire.y * 0.05, -0.3, 0.3), -0.1 + borne(this.tire.x * 0.06, -0.5, 0.5) + Math.sin(this.temps * 0.8) * 0.03, borne(-this.tire.x * 0.03, -0.2, 0.2))); c.quaternion.copy(this.depart.q).slerp(this.q2, t); c.rotateX(doux(s.flip) * TAU); if (this.avale) c.rotateZ(this.avale * 5);
    this.vb.color.set(k); this.vb.emissive.set(k).multiplyScalar(0.45);
    this.dire();
  }
  /** Où sont la carte détachée et l'orbe, en pixels : les fils du détail partent d'elles. */
  private dire() {
    const vis = doux(borne(this.ecl * 1.5 - 0.5, 0, 1)) * borne((this.boum - 0.7) / 0.7, 0, 1), arc = this.segs.map((s, i) => { let t = (i * this.PAS + this.angle) % TAU; if (t > Math.PI) t -= TAU; if (t < -Math.PI) t += TAU; const a = vis * (1 - doux(borne((Math.abs(t) - 0.6) / 0.44, 0, 1))); if (a < 0.02) return { x: 0, y: 0, a: 0 }; s.boule.getWorldPosition(this.v3).project(this.ca); return { x: ((this.v3.x + 1) * this.W) / 2, y: ((1 - this.v3.y) * this.H) / 2, a }; });
    const c = this.carteVol, v = this.v3.copy(c.position).project(this.ca), u = this.unites(c.position.z); this.rap.place({ x: ((v.x + 1) * this.W) / 2, y: ((1 - v.y) * this.H) / 2, l: (LC * c.scale.x) / u, h: (HC * c.scale.x) / u, ox: this.moyeu.x, oy: this.moyeu.y, or: this.moyeu.r, arc });
  }
  private q2 = new THREE.Quaternion();

  /** L'orbe, toujours au moyeu. Sa forme suit la voix (§7) et le mouvement de la roue ; au repos, une sphère exacte. */
  private jarvis(dt: number) {
    const U = this.U, an = this.analyseur, na = this.mode === "naissance", bouge = Math.abs(this.but - this.angle), avant = this.brut;
    if (an) { if (!this.spectre || this.spectre.length !== an.frequencyBinCount) this.spectre = new Uint8Array(an.frequencyBinCount); an.getByteFrequencyData(this.spectre as Uint8Array<ArrayBuffer>); let s = 0; for (const x of this.spectre) s += x; this.brut = Math.min(0.85, (s / this.spectre.length / 255) * 1.9); }
    this.env += (this.brut - this.env) * (1 - Math.exp(-dt * (this.brut > this.env ? 30 : 4))); if (this.env < 0.003) this.env = 0;
    const voix = FORME_ETAT[this.etatJarvis as keyof typeof FORME_ETAT] ?? 0, roule = na ? 0.4 : this.mode === "check" ? (bouge > 0.02 ? 0.7 : 0.4) : this.mode === "libre" && Math.abs(this.vit) > 0.3 ? Math.min(0.7, Math.abs(this.vit) * 0.2) : 0, faim = this.porte ? (this.pres() ? 0.75 : 0.25) : this.avale ? 0.9 : 0, cible = Math.max(voix, roule, faim);   // elle s'agite quand la carte approche
    if (voix > 0 && this.brut - avant > 0.055 && this.brut > 0.08) this.onde(Math.min(0.09, 0.045 + this.brut * 0.06));
    U.forme.value = versForme(U.forme.value as number, cible, dt); U.energie.value = this.env; U.plisForce.value = 1 + this.env; U.t.value += dt * (this.calme ? 0.15 : 0.6 + this.env);
    this.ondes.forEach((o, i) => { if (o.f > 0) { o.a += dt * 3; if (cible === 0) o.f *= Math.exp(-dt * 2.5); if (o.a > Math.PI + 0.5 || o.f < 0.003) { o.a = 9; o.f = 0; } } (U.onde.value as number[])[i] = o.a; (U.ondeAmp.value as number[])[i] = o.f; });
    this.orbe.rotation.y -= dt * (0.12 + Math.min(3, bouge * 4 + Math.abs(this.vit) * 0.6)); this.orbe.scale.setScalar(souffle(this.temps));
    this.socle.getWorldPosition(this.v3).project(this.ca);
    const rr = ((1.32 * this.H) / 2 / Math.tan(Math.PI / 10) / this.zoom()) * (na ? doux(borne(this.T / 0.8, 0, 1)) : 1) * (this.porte && this.pres() ? 1.14 : 1) * mix(1, 0.8, doux(borne(this.ecl, 0, 1))), r = (this.moyeu.r = mix(this.moyeu.r, rr, na ? 1 : 1 - Math.exp(-dt * 9))), x = (this.moyeu.x = ((this.v3.x + 1) * this.W) / 2), y = (this.moyeu.y = ((1 - this.v3.y) * this.H) / 2), c = r * 3.2;
    U.px.value = c * this.dpr; this.rendu.setViewport(x - c / 2, this.H - y - c / 2, c, c); this.rendu.render(this.so, this.co);
  }
}
