"use client";

/**
 * Flux en direct du Core JARVIS (pont orbe, WebSocket local 127.0.0.1:8767).
 *
 *   {t:"state", state}   idle | listening | followup | dictating | thinking | speaking
 *   {t:"level", v}       0..1, voix (micro ou parole) ~30 Hz
 *   {t:"bouche", f}      [ouvert, rond, large, dents] 0..1, pendant qu'il parle (components/visage)
 *   {t:"text", role, text}
 *   {t:"tool", name, detail}   un outil vient d'être utilisé
 *   {t:"expert", etat:"debut", cid, id, nom, metier, mission}   Jarvis confie une tâche à un expert
 *   {t:"expert", etat:"fin", cid, id, ok}                       l'expert a fini (ok faux : il rend la main)
 *
 * Expose aussi un faux AnalyserNode : l'orbe JARVIS (JarvisOrb) lit un
 * spectre ; on lui synthétise un spectre crédible à partir du niveau reçu.
 */
import { useEffect, useMemo, useRef, useState } from "react";
import type { Sys, Env } from "./SystemHud";
import { DEMO, DEMO_CHANTIER } from "./demoScript";
import { PONT, ouvrirPont, quandPontPret } from "@/lib/api";

export type LiveState = "idle" | "listening" | "thinking" | "speaking";
export type ToolEvent = { n: number; name: string; detail: string };
/** Un appel d'outil du tour en cours : lancé, puis rendu. La liste ne perd rien quand plusieurs messages arrivent ensemble. */
export type Appel = { n: number; outil: string; detail: string; texte: string; rendu: boolean; t0: number; t1: number; prive?: boolean };
export type ToolResult = { n: number; name: string; text: string };
export type Expert = { cid: string; id: string; nom: string; metier: string; mission: string; etat: "travail" | "fini" | "main"; n: number };
export type Media = { n: number; kind: string; [k: string]: unknown };
export type Etape = { nom: string; etat: "attente" | "en_cours" | "ok" | "echec"; detail?: string };
export type Systeme = { mode: string; titre: string; etapes: Etape[]; fin: boolean; n: number };

const WS_URL = PONT;

function liveState(s: string): LiveState {
  if (s === "listening" || s === "followup" || s === "dictating") return "listening";
  if (s === "thinking") return "thinking";
  if (s === "speaking") return "speaking";
  return "idle";
}

export function useJarvisLive() {
  const [state, setState] = useState<LiveState>("idle");
  const [tool, setTool] = useState<ToolEvent | null>(null);
  const [said, setSaid] = useState<{ role: string; text: string; who?: string; quiet?: boolean } | null>(null);
  const [sys, setSys] = useState<Sys | null>(null);
  const [env, setEnv] = useState<Env | null>(null);
  const [result, setResult] = useState<ToolResult | null>(null);
  const [media, setMedia] = useState<Media | null>(null);
  // Tous les messages « media », dans l'ordre : deux messages arrivés avant le rendu suivant n'en faisaient plus qu'un
  // (le dernier) — des fermetures, une scène ou une commande du lecteur se perdaient. La page les vide avec prendreMedias().
  const file = useRef<Media[]>([]);
  // Les experts au travail : une carte par mission, qui s'efface quelques secondes après la fin.
  const [experts, setExperts] = useState<Expert[]>([]);
  const [appels, setAppels] = useState<Appel[]>([]);
  const level = useRef(0), bouche = useRef<{ f: number[]; quand: number }>({ f: [0, 0, 0, 0], quand: 0 });
  const n = useRef(0);

  useEffect(() => {
    let ws: WebSocket | null = null;
    let retry: ReturnType<typeof setTimeout> | null = null;
    let alive = true;
    const onMsg = (m: any) => {
        if (m.t === "state") { setState(liveState(m.state)); if (m.state === "idle") level.current = 0; }
        else if (m.t === "level") level.current = Math.max(0, Math.min(1, Number(m.v) || 0));
        else if (m.t === "tool") { const x = ++n.current; setTool({ n: x, name: String(m.name), detail: String(m.detail || "") }); setAppels((l) => [...l, { n: x, outil: String(m.name), detail: String(m.detail || ""), texte: "", rendu: false, t0: performance.now(), t1: 0 }].slice(-40)); }
        else if (m.t === "text") { if (m.role === "user" && !m.quiet) setAppels([]); setSaid({ role: m.role, text: m.text, who: m.who || "", quiet: !!m.quiet }); }
        else if (m.t === "bouche" && Array.isArray(m.f) && m.f.length === 4) bouche.current = { f: m.f.map((v: unknown) => Math.max(0, Math.min(1, Number(v) || 0))), quand: performance.now() };
        else if (m.t === "sys") setSys(m as Sys);
        else if (m.t === "env") setEnv(m as Env);
        else if (m.t === "result") {
          setResult({ n: ++n.current, name: String(m.name), text: String(m.text || "") });
          setAppels((l) => { const i = l.findIndex((a) => a.outil === String(m.name) && !a.rendu); return i < 0 ? l : l.map((a, j) => (j === i ? { ...a, rendu: true, texte: String(m.text || ""), t1: performance.now() } : a)); });
        }
        else if (m.t === "expert" && m.cid) {
          const cid = String(m.cid);
          if (m.etat === "debut") setExperts((l) => [...l.filter((x) => x.cid !== cid), { cid, id: String(m.id || ""), nom: String(m.nom || m.id || ""),
            metier: String(m.metier || m.nom || ""), mission: String(m.mission || ""), etat: "travail" as const, n: ++n.current }].slice(-6));
          else if (m.etat === "fin") {
            setExperts((l) => l.map((x) => (x.cid === cid ? { ...x, etat: m.ok === false ? "main" as const : "fini" as const } : x)));
            setTimeout(() => setExperts((l) => l.filter((x) => x.cid !== cid)), 6000);
          }
        }
        else if (m.t === "media") { const x = { ...m, n: ++n.current }; file.current.push(x); setMedia(x); }
    };
    // Mode démo : le scénario remplace le Core (mesures système toujours en direct).
    const demoNom = new URLSearchParams(window.location.search).get("demo");
    const demo = demoNom === "1" || demoNom === "chantier";
    const SCENARIO = demoNom === "chantier" ? DEMO_CHANTIER : DEMO;   // ?demo=chantier : chantier + Cinéma par-dessus
    if (demo) {
      let i = 0, timer: ReturnType<typeof setTimeout>;
      const next = () => { if (!alive) return; const [wait, msg] = SCENARIO[i % SCENARIO.length]; timer = setTimeout(() => { onMsg(msg); i++; next(); }, wait); };
      next();
      const prevAlive = () => clearTimeout(timer);
      window.addEventListener("beforeunload", prevAlive);
    }
    const connect = () => {
      // ?ws=<port> : un faux Core local pour le test de bout en bout (tests/e2e_lecteur.py) ; toujours 127.0.0.1.
      const port = Number(new URLSearchParams(window.location.search).get("ws")) || 0;
      ws = ouvrirPont(port > 1024 && port < 65536 ? `ws://127.0.0.1:${port}` : WS_URL);
      ws.onmessage = (ev) => {
        let m: any;
        try { m = JSON.parse(ev.data); } catch { return; }
        if (demo && m.t !== "sys" && m.t !== "env") return;
        onMsg(m);
      };
      ws.onclose = () => { if (alive) retry = setTimeout(attendre, 2000); };
      ws.onerror = () => ws?.close();
    };
    // le WebSocket ne s'ouvre qu'une fois le pont à l'écoute (pont.ts) ; le faux Core de test, lui, tout de suite
    let annuler = () => {};
    const attendre = () => { if (!alive) return; if (new URLSearchParams(window.location.search).get("ws")) connect(); else annuler = quandPontPret(connect); };
    attendre();
    return () => { alive = false; annuler(); if (retry) clearTimeout(retry); ws?.close(); };
  }, []);

  // Faux AnalyserNode pour JarvisOrb : silence au repos (l'orbe ne fait que tourner et respirer), frémissement en
  // écoute, agitation en réflexion, voix en parole.
  const stateRef = useRef<LiveState>("idle");
  stateRef.current = state;
  // Énergie 0..1 de l'orbe shader : la voix réelle, sinon respiration + battements.
  const energy = useMemo(() => () => {
    const t = performance.now() / 1000;
    const st = stateRef.current;
    const wobble = (a: number, f: number) => a * (0.5 + 0.5 * Math.sin(t * f) * Math.sin(t * f * 0.37 + 1.3));
    const beat = (period: number, amp: number) => ((t % period) < 0.13 ? amp : 0);
    const base =
      st === "speaking" ? 0.3 + wobble(0.12, 5.3)
      : st === "thinking" ? 0.35 + wobble(0.2, 3.1) + beat(0.9, 0.25)
      : st === "listening" ? 0.25 + wobble(0.12, 2.2) + beat(1.4, 0.25)
      : 0.12 + wobble(0.1, 0.9) + beat(2.4, 0.3);
    return Math.min(1, Math.max(level.current * 1.3, base));
  }, []);

  const analyser = useMemo(() => ({
    frequencyBinCount: 128,
    getByteFrequencyData(arr: Uint8Array) {
      const t = performance.now() / 1000;
      const st = stateRef.current;
      const wobble = (a: number, f: number) => a * (0.5 + 0.5 * Math.sin(t * f) * Math.sin(t * f * 0.37 + 1.3));
      // Battement : une impulsion brève déclenche une onde à la surface de l'orbe.
      const beat = (period: number, amp: number) => ((t % period) < 0.13 ? amp : 0);
      // Orbe JSX : au repos, une sphère exacte (SPEC-ORBE.md §7) : aucun battement ni frémissement, le spectre est nul
      // et aucune onde ne part ; l'agitation monte avec l'état ; la vraie voix prend le dessus.
      const base =
        st === "speaking" ? 0.18 + wobble(0.1, 5.3)
        : st === "thinking" ? 0.1 + wobble(0.08, 3.1) + 0.03 * Math.random() + beat(1.1, 0.16)
        : st === "listening" ? 0.1 + wobble(0.08, 2.2) + beat(1.6, 0.18)
        : 0;
      const v = Math.min(1, Math.max(level.current * 1.3, base));
      for (let i = 0; i < arr.length; i++) {
        const f = i / arr.length;
        const shape = Math.exp(-f * 2.6) * (0.75 + 0.25 * Math.sin(t * 9 + i * 0.7));
        arr[i] = Math.max(0, Math.min(255, Math.round(255 * v * shape * 1.4)));
      }
    },
  }), []);

  const prendreMedias = () => file.current.splice(0);
  return { appels, state, level, bouche, tool, said, analyser, energy, sys, env, result, media, experts, prendreMedias };
}
