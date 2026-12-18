"use client";

/**
 * Séquences système de Jarvis — arrêt, redémarrage, démarrage — en plein écran OPAQUE (rien ne transparaît derrière).
 *
 *   gauche  : l'orbe de Jarvis dans un anneau de progression (pourcentage) — reprise de l'écran fait pour Cindy (3/11)
 *   droite  : les étapes numérotées que le Core coche (desktop/cycle.py), avec leur état et leur détail
 *   bas     : la télémétrie horodatée, une ligne par changement d'étape
 *   fin     : démarrage → « Tous les systèmes sont opérationnels », puis fondu vers le bureau Omarchy ;
 *             arrêt → « Sauvegarde terminée », l'écran s'éteint doucement (Omarchy prend le relais)
 *
 * Écoute seule les messages {"t": "systeme"} du pont (sa propre connexion : marche avec toutes les variantes).
 * Réglage système « réduire les animations » respecté.
 */
import dynamic from "next/dynamic";
import { useEffect, useMemo, useRef, useState } from "react";
import type { Etape, Systeme } from "./useJarvisLive";
import { PONT, ouvrirPont, quandPontPret, useTelephone } from "@/lib/api";

// L'orbe de l'interface, au centre de l'anneau de progression (comme l'écran de démarrage fait pour Cindy, 3/11).
// La Sentinelle et la pluie de Matrix ne sont plus sur cet écran.
const JarvisOrb = dynamic(() => import("./JarvisOrb"), { ssr: false });

const WS_URL = PONT;
const CYAN = "#59ebff";
const ICE = "#c8f7ff";
const GOLD = "#f5a623";
const MONO = "ui-monospace, 'JetBrains Mono', 'Fira Code', monospace";
const SANS = "system-ui, 'Inter', sans-serif";
const WHITE = "#f4fbff";

const ARRETS = ["redemarrage", "arret", "redemarrage-pc", "extinction"];
const SEQUENCE: Record<string, string> = {
  redemarrage: "SÉQUENCE DE REDÉMARRAGE", arret: "SÉQUENCE D'ARRÊT", "redemarrage-pc": "REDÉMARRAGE DU SYSTÈME HÔTE",
  extinction: "EXTINCTION DU SYSTÈME HÔTE", demarrage: "SÉQUENCE D'INITIALISATION", retour: "RÉINITIALISATION DU NOYAU",
};
const ETAT_LIB: Record<Etape["etat"], string> = { attente: "EN ATTENTE", en_cours: "EN COURS", ok: "NOMINAL", echec: "DÉGRADÉ" };

type Log = { t: string; txt: string; c: string; k: number };

const hhmmss = () => {
  const d = new Date();
  return d.toLocaleTimeString("fr-FR", { hour12: false }) + "." + String(d.getMilliseconds()).padStart(3, "0");
};

/** Les messages « systeme » du Core, et la télémétrie déduite des changements d'étape. */
function useSysteme(): { s: Systeme | null; logs: Log[] } {
  const [s, setS] = useState<Systeme | null>(null);
  const [logs, setLogs] = useState<Log[]>([]);
  const prev = useRef<Record<string, string>>({});
  const mode = useRef("");
  const k = useRef(0);
  useEffect(() => {
    let ws: WebSocket | null = null;
    let retry: ReturnType<typeof setTimeout> | null = null;
    let alive = true;
    let n = 0;
    const connect = () => {
      if (!alive) return;
      ws = ouvrirPont(WS_URL);
      ws.onmessage = handler;
      ws.onclose = () => { if (alive) retry = setTimeout(attendre, 1200); };   // le Core redémarre : on se reconnecte
    };
    const handler = (ev: MessageEvent | { data: string }) => {
      {
        let m: any;
        try { m = JSON.parse(String(ev.data)); } catch { return; }
        if (m.t !== "systeme") return;
        const next: Systeme = { mode: String(m.mode), titre: String(m.titre || ""), etapes: m.etapes || [], fin: !!m.fin, n: ++n };
        const nouvelle = next.mode !== mode.current;
        // Une séquence déjà FINIE à son premier message = un vieux message rejoué à la (re)connexion : on ne la montre pas.
        if (nouvelle && next.fin) return;
        if (nouvelle) { prev.current = {}; mode.current = next.mode; }
        const add: Log[] = [];
        if (nouvelle) add.push({ t: hhmmss(), txt: `${SEQUENCE[next.mode] || "SÉQUENCE"} · ${next.etapes.length} ÉTAPES`, c: CYAN, k: ++k.current });
        next.etapes.forEach((e: Etape, i: number) => {
          const key = `${i}:${e.nom}`;
          if (prev.current[key] !== e.etat && e.etat !== "attente") {
            const c = e.etat === "ok" ? ICE : e.etat === "echec" ? GOLD : CYAN;
            add.push({ t: hhmmss(), txt: `${String(i + 1).padStart(2, "0")} ${e.nom.toUpperCase()} — ${ETAT_LIB[e.etat]}${e.detail ? ` · ${e.detail}` : ""}`, c, k: ++k.current });
          }
          prev.current[key] = e.etat;
        });
        if (next.fin) add.push({ t: hhmmss(), txt: ARRETS.includes(next.mode) ? "SAUVEGARDE TERMINÉE · TRANSFERT AU SYSTÈME HÔTE" : "TOUS LES SYSTÈMES SONT OPÉRATIONNELS", c: CYAN, k: ++k.current });
        if (add.length) setLogs((l) => (nouvelle ? add : [...l, ...add]).slice(-40));
        setS(next);
      }
    };
    // Aperçu sans Core : ?apercu=demarrage | arret | retour rejoue une séquence fictive (réglage du design, démonstration).
    const apercu = new URLSearchParams(window.location.search).get("apercu");
    const timers: ReturnType<typeof setTimeout>[] = [];
    if (apercu) {
      const arret = apercu === "arret";
      const noms = arret ? ["Sauvegarde des projets en cours", "Sauvegarde des bases de données", "Redémarrage de l'ordinateur en cours."]
        : ["Noyau de Jarvis", "Micro", "Voix", "Caméra et gestes", "Mémoire", "Reprise des projets"];
      const details = arret ? ["1 instantané(s) sur 2 dossier(s) au travail", "jarvis.db, mémoire, AUTARK", ""]
        : ["", "", "pack vocal chargé", "", "palais de mémoire", "satellite-salon"];
      const etapes: Etape[] = noms.map((nom) => ({ nom, etat: "attente", detail: "" }));
      const emit = (fin = false) => (ws as any)?.onmessage?.({ data: JSON.stringify({ t: "systeme", mode: arret ? "redemarrage-pc" : apercu,
        titre: arret ? "Redémarrage de l'ordinateur" : apercu === "retour" ? "Jarvis redémarre" : "Démarrage de Jarvis", etapes, fin }) });
      let t = 400;
      timers.push(setTimeout(() => emit(), t));
      noms.forEach((_, i) => {
        timers.push(setTimeout(() => { etapes[i] = { ...etapes[i], etat: "en_cours" }; emit(); }, (t += 500)));
        timers.push(setTimeout(() => { etapes[i] = { ...etapes[i], etat: "ok", detail: details[i] }; emit(); }, (t += 900)));
      });
      timers.push(setTimeout(() => emit(true), (t += 400)));
    }
    let annuler = () => {};
    function attendre() { if (alive) annuler = quandPontPret(connect); }   // le pont à l'écoute d'abord (pont.ts)
    if (apercu) {                                    // l'aperçu ne se connecte pas au Core : rien de réel ne s'y mêle
      ws = { onmessage: null } as unknown as WebSocket;
      (ws as any).onmessage = handler;
    } else attendre();
    // La tablette joue aussi SES séquences (démarrage de l'application, Core qui redémarre) : tablette_satellite.js.
    const local = (e: Event) => handler({ data: JSON.stringify((e as CustomEvent).detail) });
    window.addEventListener("jarvis-systeme", local);
    (window as any).__jarvisSystemePret = true;
    window.dispatchEvent(new Event("jarvis-systeme-pret"));     // la tablette attend ce signal pour jouer sa séquence
    return () => { alive = false; annuler(); timers.forEach(clearTimeout); if (retry) clearTimeout(retry); ws?.close?.();
      window.removeEventListener("jarvis-systeme", local); };
  }, []);
  return { s, logs };
}

/** Faux AnalyserNode : l'orbe respire, plus agitée tant que la séquence travaille. */
function useOrbAnalyser(actif: boolean) {
  const actifRef = useRef(actif);
  actifRef.current = actif;
  return useMemo(() => ({
    frequencyBinCount: 128,
    getByteFrequencyData(arr: Uint8Array) {
      const t = performance.now() / 1000;
      const wobble = (a: number, f: number) => a * (0.5 + 0.5 * Math.sin(t * f) * Math.sin(t * f * 0.37 + 1.3));
      const v = actifRef.current ? 0.1 + wobble(0.08, 3.1) : 0.04 + wobble(0.04, 0.9);
      for (let i = 0; i < arr.length; i++) {
        const shape = Math.exp((-i / arr.length) * 2.6) * (0.75 + 0.25 * Math.sin(t * 9 + i * 0.7));
        arr[i] = Math.max(0, Math.min(255, Math.round(255 * v * shape * 1.4)));
      }
    },
  }), []);
}

/** La jauge de chargement : l'orbe dans un anneau de progression, le pourcentage dessous. */
function OrbeProgression({ pct, actif, fin, arret, tel = false }: { pct: number; actif: boolean; fin: boolean; arret: boolean; tel?: boolean }) {
  const analyser = useOrbAnalyser(actif);
  const size = tel ? "min(13vh, 27vw)" : "min(38vh, 34vw)";
  const r = 47;
  const tour = 2 * Math.PI * r;
  const etiquette = fin ? (arret ? "SAUVEGARDÉ" : "PRÊT") : arret ? "SAUVEGARDE" : "CHARGEMENT";
  // Téléphone : pas d'anneau autour de l'orbe ; une barre de chargement dessous, qui se remplit EN CONTINU de 0 à 100 %
  // (le chiffre suit la vraie progression des étapes, sans sauter de 20 en 20).
  const [aff, setAff] = useState(0);
  useEffect(() => {
    if (!tel) return;
    const cible = fin ? 100 : pct;
    if (aff >= cible) return;
    const t = setTimeout(() => setAff((a) => Math.min(cible, a + 1)), 14);
    return () => clearTimeout(t);
  }, [tel, aff, pct, fin]);
  const pied = tel && (
    <div style={{ width: "min(260px, 70vw)", marginTop: 14 }}>
      <div style={{ display: "flex", alignItems: "baseline", justifyContent: "space-between" }}>
        <span className={fin && aff >= 100 ? "" : "ss-blink"} style={{ fontFamily: MONO, fontSize: 9.5, letterSpacing: ".3em", color: `${ICE}99` }}>
          {fin && aff < 100 ? (arret ? "SAUVEGARDE" : "CHARGEMENT") : etiquette}</span>
        <span><span style={{ fontFamily: SANS, fontWeight: 200, fontSize: 22, color: WHITE }}>{aff}</span>
          <span style={{ fontFamily: MONO, fontSize: 11, color: CYAN, marginLeft: 3 }}>%</span></span>
      </div>
      <div style={{ height: 3, marginTop: 6, background: `${CYAN}1f`, borderRadius: 2, overflow: "hidden" }}>
        <div style={{ width: `${aff}%`, height: "100%", background: CYAN, boxShadow: `0 0 10px ${CYAN}`, borderRadius: 2 }} />
      </div>
    </div>);
  return (
    <div style={{ flex: "none", display: "flex", flexDirection: "column", alignItems: "center" }}>
    <div style={{ position: "relative", width: size, height: size, flex: "none" }}>
      <div style={{ position: "absolute", inset: tel ? 0 : "12%" }}>
        <JarvisOrb analyser={analyser as never} background="transparent" tempo={actif ? 1.3 : 1.0} sensitivity={1.15} />
      </div>
      {!tel && <svg viewBox="0 0 100 100" style={{ position: "absolute", inset: 0, overflow: "visible" }} aria-hidden>
        <circle cx={50} cy={50} r={r} fill="none" stroke={`${CYAN}22`} strokeWidth={0.8} />
        <circle cx={50} cy={50} r={r} fill="none" stroke={CYAN} strokeWidth={1.4} strokeLinecap="round"
          strokeDasharray={`${(tour * pct) / 100} ${tour}`} transform="rotate(-90 50 50)"
          style={{ filter: `drop-shadow(0 0 3px ${CYAN})`, transition: "stroke-dasharray .9s cubic-bezier(.2,.8,.2,1)" }} />
        <g className="ss-rot-lent">
          <circle cx={50} cy={50} r={r + 4} fill="none" stroke={`${CYAN}55`} strokeWidth={0.4} strokeDasharray="1 5" />
        </g>
      </svg>}
      {!tel && <div style={{ position: "absolute", left: "50%", bottom: "-12%", transform: "translateX(-50%)", textAlign: "center" }}>
        <span style={{ fontFamily: SANS, fontWeight: 200, fontSize: 34, color: WHITE }}>{pct}</span>
        <span style={{ fontFamily: MONO, fontSize: 12, color: CYAN, marginLeft: 4 }}>%</span>
        <div className={fin ? "" : "ss-blink"} style={{ fontFamily: MONO, fontSize: 10, letterSpacing: ".3em", color: `${ICE}99`, marginTop: 2 }}>
          {etiquette}</div>
      </div>}
    </div>
    {pied}
    </div>
  );
}

export default function SystemeScreen() {
  const { s, logs } = useSysteme();
  const tel = useTelephone();
  const [vu, setVu] = useState<Systeme | null>(null);
  const [sortie, setSortie] = useState(false);
  const [now, setNow] = useState("");
  const logRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!s) return;
    setVu(s);
    setSortie(false);
    if (s.fin && !ARRETS.includes(s.mode)) {                   // démarrage fini : fondu, puis le bureau
      const a = setTimeout(() => setSortie(true), 2600);
      const b = setTimeout(() => setVu((v) => (v && v.n === s.n ? null : v)), 3700);
      return () => { clearTimeout(a); clearTimeout(b); };
    }
  }, [s]);

  useEffect(() => {
    if (!vu) return;
    const tick = () => setNow(new Date().toLocaleTimeString("fr-FR", { hour12: false }));
    tick();
    const t = setInterval(tick, 1000);
    return () => clearInterval(t);
  }, [!!vu]);

  useEffect(() => { logRef.current?.scrollTo({ top: 1e9, behavior: "smooth" }); }, [logs.length]);

  if (!vu) return null;
  const arret = ARRETS.includes(vu.mode);
  const bord = tel ? 20 : 88;           // téléphone : l'orbe au-dessus, les étapes dessous, sur toute la largeur
  const faits = vu.etapes.filter((e) => e.etat === "ok" || e.etat === "echec").length;
  const pct = vu.etapes.length ? Math.round((faits / vu.etapes.length) * 100) : 0;
  const degrade = vu.etapes.some((e) => e.etat === "echec");
  const statut = vu.fin
    ? (arret ? "SAUVEGARDE TERMINÉE" : degrade ? "OPÉRATIONNEL · MODE DÉGRADÉ" : "TOUS LES SYSTÈMES SONT OPÉRATIONNELS")
    : (arret ? "SAUVEGARDE DU TRAVAIL EN COURS" : "INITIALISATION DES SOUS-SYSTÈMES");

  // Mise en page de l'écran fait pour Cindy (3/11) : fond plein et opaque (ni le trou noir ni rien de l'interface
  // derrière, 4/11), trame, balayage, équerres,
  // l'orbe dans son anneau à gauche, les étapes à droite, la console en bas. Couleurs de l'interface (cyan).
  return (
    <div className={`ss-root${sortie ? " ss-out" : ""}${vu.fin && arret ? " ss-dim" : ""}`} role="status" aria-live="polite"
      style={{ position: "fixed", inset: 0, zIndex: 1000, background: "#020409", color: ICE, overflow: "hidden",
        fontFamily: SANS, userSelect: "none" }}>
      <div aria-hidden style={{ position: "absolute", inset: 0, background:
        `radial-gradient(ellipse at 32% 50%, ${CYAN}14 0%, transparent 46%), radial-gradient(ellipse at 50% 50%, transparent 50%, #000 100%)` }} />
      <div aria-hidden style={{ position: "absolute", inset: 0, opacity: 0.45, backgroundImage:
        `linear-gradient(${CYAN}0d 1px, transparent 1px), linear-gradient(90deg, ${CYAN}0d 1px, transparent 1px)`,
        backgroundSize: "48px 48px", WebkitMaskImage: "radial-gradient(ellipse at 50% 50%, #000 30%, transparent 80%)",
        maskImage: "radial-gradient(ellipse at 50% 50%, #000 30%, transparent 80%)" }} />
      <div aria-hidden className="ss-scan" style={{ position: "absolute", left: 0, right: 0, height: 140,
        background: `linear-gradient(180deg, transparent, ${CYAN}0f, transparent)` }} />

      {/* équerres et en-tête */}
      {([["top", "left"], ["top", "right"], ["bottom", "left"], ["bottom", "right"]] as const).map(([v, h]) => (
        <div key={v + h} aria-hidden style={{ position: "absolute", [v]: 26, [h]: 26, width: 46, height: 46,
          [v === "top" ? "borderTop" : "borderBottom"]: `1px solid ${CYAN}88`,
          [h === "left" ? "borderLeft" : "borderRight"]: `1px solid ${CYAN}88` }} />
      ))}
      <div style={{ position: "absolute", top: 40, left: bord, right: bord, display: "flex", justifyContent: "space-between", gap: 10,
        fontFamily: MONO, fontSize: tel ? 9.5 : 11, letterSpacing: tel ? ".2em" : ".32em", color: `${ICE}99` }}>
        <span><span style={{ color: CYAN, textShadow: `0 0 12px ${CYAN}` }}>J.A.R.V.I.S</span> · {SEQUENCE[vu.mode] || "SÉQUENCE SYSTÈME"}</span>
        <span>{now}</span>
      </div>

      {/* corps */}
      <div style={{ position: "absolute", inset: tel ? "92px 20px 190px" : "88px 88px 250px", display: "flex", alignItems: "center",
        gap: tel ? 22 : "6vw", justifyContent: "center", flexDirection: tel ? "column" : "row" }}>
        <OrbeProgression pct={pct} actif={!vu.fin} fin={vu.fin} arret={arret} tel={tel} />
        <div style={tel ? { width: "100%", minWidth: 0 } : { flex: "1 1 420px", maxWidth: 620, minWidth: 300 }}>
          <div style={{ fontWeight: 200, fontSize: tel ? 21 : "clamp(28px, 3.4vw, 46px)", lineHeight: 1.08, letterSpacing: "-.01em", color: WHITE }}>{vu.titre}</div>
          <div className={vu.fin ? "" : "ss-blink"} style={{ fontFamily: MONO, fontSize: tel ? 10 : 12, letterSpacing: tel ? ".18em" : ".3em", marginTop: 12,
            color: vu.fin ? (degrade && !arret ? GOLD : CYAN) : `${ICE}aa`, textShadow: vu.fin ? `0 0 14px ${CYAN}` : "none" }}>{statut}</div>
          <div style={{ height: 1, margin: "20px 0 4px", background: `linear-gradient(90deg, ${CYAN}, ${CYAN}22 60%, transparent)` }} />
          {vu.etapes.map((e, i) => {
            const c = e.etat === "ok" ? CYAN : e.etat === "echec" ? GOLD : e.etat === "en_cours" ? ICE : `${ICE}44`;
            return (
              <div key={e.nom} style={{ position: "relative", display: "grid", gridTemplateColumns: tel ? "24px 1fr auto" : "34px 1fr auto", alignItems: "center",
                gap: tel ? 8 : 14, padding: tel ? "6px 0" : "8px 0", borderBottom: `1px solid ${CYAN}14`, overflow: "hidden" }}>
                <span style={{ fontFamily: MONO, fontSize: 12, color: e.etat === "attente" ? `${CYAN}55` : CYAN }}>{String(i + 1).padStart(2, "0")}</span>
                <span style={{ minWidth: 0, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
                  <span style={{ fontSize: tel ? 13.5 : 15, color: e.etat === "attente" ? `${ICE}66` : WHITE, transition: "color .4s" }}>{e.nom}</span>
                  {e.detail && !tel && <span style={{ fontFamily: MONO, fontSize: 11, marginLeft: 12, color: `${ICE}77` }}>{e.detail}</span>}
                </span>
                <span className={e.etat === "en_cours" ? "ss-blink" : ""} style={{ fontFamily: MONO, fontSize: tel ? 9 : 10.5, letterSpacing: tel ? ".12em" : ".22em", color: c,
                  padding: tel ? "3px 6px" : "4px 9px", border: `1px solid ${e.etat === "attente" ? `${ICE}22` : c}`, background: e.etat === "ok" ? `${CYAN}12` : "transparent",
                  boxShadow: e.etat === "ok" ? `0 0 12px ${CYAN}33` : "none", transition: "all .4s" }}>{ETAT_LIB[e.etat]}</span>
                {e.etat === "en_cours" && <span aria-hidden className="ss-sweep" style={{ position: "absolute", left: 0, bottom: 0, height: 1, width: "30%",
                  background: `linear-gradient(90deg, transparent, ${CYAN}, transparent)` }} />}
              </div>);
          })}
        </div>
      </div>

      {/* console */}
      <div style={{ position: "absolute", left: bord, right: bord, bottom: tel ? 28 : 40, height: tel ? 150 : 196, borderTop: `1px solid ${CYAN}22`, paddingTop: 10,
        background: "linear-gradient(180deg, rgba(2,4,9,.55), rgba(2,4,9,.85))" }}>
        <div style={{ fontFamily: MONO, fontSize: 10, letterSpacing: ".3em", color: `${CYAN}aa`, marginBottom: 6 }}>CONSOLE</div>
        <div ref={logRef} style={{ height: tel ? 124 : 170, overflow: "hidden", fontFamily: MONO, fontSize: tel ? 10 : 11.5, lineHeight: tel ? "15px" : "17px" }}>
          {logs.map((l) => (
            <div key={l.k} className="ss-line" style={{ whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
              <span style={{ color: `${ICE}55` }}>[{l.t}]</span> <span style={{ color: l.c }}>{l.txt}</span></div>))}
        </div>
      </div>

      <style>{`
        @keyframes ssRot { to { transform: rotate(360deg) } }
        @keyframes ssScan { from { top: -140px } to { top: 100% } }
        @keyframes ssBlink { 50% { opacity: .45 } }
        @keyframes ssSweep { from { transform: translateX(-100%) } to { transform: translateX(380%) } }
        @keyframes ssLine { from { opacity: 0; transform: translateX(-8px) } }
        @keyframes ssIn { from { transform: scale(1.02) } }   /* opaque dès la première image : rien de l'interface derrière */
        .ss-root { animation: ssIn .5s ease-out; transition: opacity 1s ease, transform 1s ease, filter 2.5s ease; }
        .ss-out { opacity: 0; transform: scale(1.04); }
        .ss-dim { filter: brightness(.35); }
        .ss-rot-lent { animation: ssRot 24s linear infinite; transform-origin: 50px 50px; }
        .ss-scan { animation: ssScan 6s linear infinite; }
        .ss-blink { animation: ssBlink 1.2s ease-in-out infinite; }
        .ss-sweep { animation: ssSweep 1.4s ease-in-out infinite; }
        .ss-line { animation: ssLine .35s ease-out; }
        @media (prefers-reduced-motion: reduce) {
          .ss-rot-lent, .ss-scan, .ss-blink, .ss-sweep, .ss-line, .ss-root { animation: none !important; }
          .ss-scan { display: none; }
        }
      `}</style>
    </div>
  );
}
