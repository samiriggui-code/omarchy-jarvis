/**
 * Mode démo (?demo=1) : rejoue des conversations JARVIS réalistes, avec les
 * mêmes messages que le Core envoie (state, text, tool, result, media). Sert à
 * montrer l'interface sans rien déclencher pour de vrai.
 */
export type DemoMsg = Record<string, unknown>;
type Step = [number, DemoMsg];   // [délai avant ce message (ms), message]

const T = (name: string, detail = ""): DemoMsg => ({ t: "tool", name: `mcp__desktop__${name}`, detail });
const R = (name: string, text: unknown): DemoMsg => ({ t: "result", name: `mcp__desktop__${name}`, text: typeof text === "string" ? text : JSON.stringify(text) });
const S = (state: string): DemoMsg => ({ t: "state", state });
const U = (text: string): DemoMsg => ({ t: "text", role: "user", text });
const J = (text: string): DemoMsg => ({ t: "text", role: "jarvis", text });
const M = (kind: string, data: Record<string, unknown> = {}): DemoMsg => ({ t: "media", kind, ...data });

const turn = (ask: string, tools: Step[], answer: string, after: Step[] = []): Step[] => [
  [1200, S("listening")], [1400, U(ask)], [300, S("thinking")], ...tools,
  [900, J(answer)], [200, S("speaking")], [3600, S("followup")], ...after, [2600, S("idle")],
];

export const DEMO: Step[] = [
  // 1. Recherche Plex, avec affiches
  ...turn("Qu'est-ce que j'ai comme Stargate dans Plex ?", [
    [700, T("plex_search", "Stargate")],
    [1300, R("plex_search", [
      { label: "Stargate : La porte des étoiles", key: "demo:1", kind: "movie" },
      { label: "Stargate SG-1 saison 2 épisode 9", key: "demo:2", kind: "episode" },
      { label: "Stargate: Atlantis saison 1 épisode 1", key: "demo:3", kind: "episode" },
      { label: "Stargate: Universe saison 1 épisode 1", key: "demo:4", kind: "episode" },
      { label: "Stargate : Continuum", key: "demo:5", kind: "movie" },
      { label: "Stargate : L'Arche de vérité", key: "demo:6", kind: "movie" },
    ])],
  ], "Vous avez le film, Continuum, L'Arche de vérité et les trois séries, monsieur. SG-1 reprend à la saison 2, épisode 9."),
  // 2. Lancer l'épisode DANS l'interface
  ...turn("Lance l'épisode ici", [
    [700, T("plex_play", "Stargate SG-1")],
    [800, R("plex_play", { ok: true, lecture: "Stargate SG-1 saison 2 épisode 9", sur: "interface" })],
    [100, M("plex", { key: "demo:2", title: "Stargate SG-1 saison 2 épisode 9", demo: true })],
  ], "Je lance SG-1, saison 2, épisode 9, là où vous vous étiez arrêté."),
  // 3. Terminal / projet de code
  ...turn("On bosse sur IchiVol", [
    [700, T("open_project", "IchiVol")],
    [900, R("open_project", "projet ouvert : /home/jarvis/Projects/IchiVol")],
    [600, T("github_status", "IchiVol")],
    [1200, R("github_status", { dépôt: "moi/IchiVol", pr: [
      { number: 42, title: "Strategy Lab : sessions Tokyo/Londres" }, { number: 41, title: "Moteur : RVOL ≥ 1,5 sur 4h" }], runs: [] })],
  ], "VS Code et un terminal sont ouverts sur IchiVol. Deux pull requests vous attendent, la CI est verte."),
  // 4. Recherche web
  ...turn("Quel temps demain à Paris ?", [
    [700, T("weather", "Paris")],
    [1200, R("weather", { lieu: "Paris", source: "open-meteo", jours: [
      { date: "2026-10-07", jour: "aujourd'hui", ciel: "pluie", min: 14, max: 21, "pluie_%": 93, vent_kmh: 18 },
      { date: "2026-10-08", jour: "demain", ciel: "averses", min: 10, max: 16, "pluie_%": 50, vent_kmh: 22 },
      { date: "2026-10-09", jour: "vendredi 09", ciel: "partiellement nuageux", min: 9, max: 17, "pluie_%": 10, vent_kmh: 15 }] })],
  ], "Demain à Paris, dix-neuf degrés et des éclaircies, sans pluie. Prenez une veste le matin."),
  // 5. Carte des vols
  ...turn("Montre-moi la carte des vols", [
    [600, T("shell_plugin", "flightline")],
    [700, R("shell_plugin", { overhead: 31, overheadRadiusNm: 100 })],
    [400, T("flight_map")],
    [500, R("flight_map", "carte des vols affichée")],
    [100, M("flights", { demo: true })],
  ], "Trente et un avions dans un rayon de cent milles. Voici la carte en direct."),
  // 6. Vidéo YouTube dans l'interface
  ...turn("Mets-moi la vidéo d'Inoxtag sur l'Everest", [
    [700, T("youtube_play", "Inoxtag Everest")],
    [1400, R("youtube_play", "lecture dans l'interface : KAIZEN : 1 an pour gravir l'Everest !")],
    [100, M("youtube", { id: "wrFsapf0Enk", title: "KAIZEN : 1 an pour gravir l'Everest !", demo: true })],
  ], "Voici Kaizen, l'ascension de l'Everest par Inoxtag."),
  // 7. Personnage + décor
  ...turn("Passe-moi l'historien", [
    [400, M("ambiance", { query: "Library of Celsus", color: "#c8a46a", persona: "l'Historien" })],
  ], "Bonjour, ici l'Historien. Je vous écoute."),
  ...turn("Raconte-moi l'Égypte des pharaons", [
    [600, T("ambiance", "Giza pyramid complex")],
    [300, M("ambiance", { query: "Giza pyramid complex", color: "#e0a45a", persona: "l'Historien" })],
    [900, T("WebSearch", "Égypte ancienne chronologie pharaons")],
    [1400, R("WebSearch", "Ancien Empire (v. 2700–2200 av. J.-C.) : Khéops, Khéphren, Mykérinos, pyramides de Gizeh. Nouvel Empire (1550–1070) : Hatchepsout, Akhenaton, Toutânkhamon, Ramsès II.")],
  ], "Trois mille ans de pharaons, monsieur. Tout commence avec les bâtisseurs de Gizeh, Khéops en tête, vers 2600 avant notre ère…",
  [[1500, M("ambiance", { query: "Mask of Tutankhamun", color: "#d9a441", persona: "l'Historien" })]]),
  ...turn("Reviens Jarvis", [[300, M("ambiance", { query: "", color: "" })]], "Je suis de retour, monsieur."),
];

/** ?demo=chantier : un chantier tourne, le Cinéma s'ouvre par-dessus (chantier réduit dans le coin, il avance), puis on
 *  referme : le chantier reprend sa taille et sa place. Sert à vérifier la cohabitation (ChantierMini). */
const steps = (n: number) => ["Lecture du projet", "Code", "Tests", "Commit"].map((label, i) => ({ label, state: i < n ? "done" : i === n ? "doing" : "todo" }));
const WF = (n: number, extra: Record<string, unknown> = {}) => M("workflow", { id: "demo-chantier", title: "Refonte de l'accueil · global-it-ss",
  steps: steps(n), files: ["frontend/src/app/page.tsx", "frontend/src/app/globals.css"].slice(0, n), log: ["$ npm run build", "✓ compilé"], ...extra });
const FILMS = [{ key: "demo:1", title: "Interstellar", year: 2014 }, { key: "demo:2", title: "Dune", year: 2021 }, { key: "demo:3", title: "Arrival", year: 2016 },
  { key: "demo:4", title: "Blade Runner 2049", year: 2017 }, { key: "demo:5", title: "Gravity", year: 2013 }];

export const DEMO_CHANTIER: Step[] = [
  [800, WF(0, { start: true })],
  [1500, WF(1)],
  [1500, U("Montre-moi mes films")], [200, S("thinking")],
  [900, M("library", { section: "Films", items: FILMS })], [400, S("speaking")],
  [2500, WF(2, { progress: { label: "npm test", pct: 60 } })],
  [2500, WF(3)], [800, S("idle")],
  [3000, U("Ferme le cinéma")], [600, S("idle")],
  [6000, WF(4, { done: true, ok: true })],
];
