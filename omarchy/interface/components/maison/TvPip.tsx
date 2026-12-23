"use client";

/**
 * Fenêtre flottante de VÉRIFICATION TÉLÉ (type PiP), une par télé (salon, chambre). Elle s'ouvre dès que Jarvis envoie
 * un film, une série ou une appli vers une télé, et prouve en direct que ça tourne vraiment (core : brain/tv_verif.py).
 *
 *   pastilles : télé allumée / éteinte · appli au premier plan (comparée à l'appli attendue) · lecture / pause / inactive
 *   titre, affiche Plex, position et durée (barre qui avance), vérifiées chez Plex et Home Assistant, pas l'ordre envoyé
 *   verdict : Confirmé (vert) · En attente (orange) · Non confirmé (rouge, avec la raison) ; « Réessayer » et fermer
 *
 * Déplaçable (glisser par l'en-tête) et repliable. Aucune adresse, aucun jeton, aucune URL à l'écran (mode tournage).
 * Écoute seule les messages « tv_verif » du pont. ?demo=tv : démonstration sans Core.
 */
import { useEffect, useRef, useState } from "react";
import Poster from "@/components/medias/Poster";
import { PONT, ouvrirPont, quandPontPret } from "@/lib/api";

const WS_URL = PONT;
const MONO = "ui-monospace, monospace";
const CYAN = "#59ebff", VERT = "#34d399", ORANGE = "#ff941f", ROUGE = "#f2246b";
const post = (m: string) => (window as any).webkit?.messageHandlers?.jarvis?.postMessage(m);

type Etat = {
  id: string; piece: string; genre: "plex" | "app"; titre: string; cle: string; statut: "attente" | "confirme" | "non_confirme";
  raison: string; tv: string; appli: string; appli_ok: boolean | null; attendue: string; lecture: string;
  position_ms: number; duree_ms: number; ecoule_s: number; delai_s: number; recu: number;
};

const VERDICT = {
  attente: { lib: "EN ATTENTE", c: ORANGE }, confirme: { lib: "CONFIRMÉ", c: VERT }, non_confirme: { lib: "NON CONFIRMÉ", c: ROUGE },
} as const;

const hms = (ms: number) => {
  const s = Math.max(0, Math.floor(ms / 1000));
  return s >= 3600 ? `${Math.floor(s / 3600)}:${String(Math.floor(s % 3600 / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`
    : `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
};

function demo(push: (e: Etat) => void): () => void {
  const base = { delai_s: 20, recu: 0, cle: "demo:2", attendue: "le récepteur Cast" };
  const pas: [number, Partial<Etat> & { id: string; piece: string }][] = [
    [300, { id: "d1", piece: "salon", genre: "plex", titre: "Farscape saison 1 épisode 3", statut: "attente", raison: "vérification en cours", tv: "on", appli: "OQEE", appli_ok: false, lecture: "", ecoule_s: 0 }],
    [2500, { id: "d1", piece: "salon", genre: "plex", titre: "Farscape saison 1 épisode 3", statut: "attente", raison: "vérification en cours", tv: "on", appli: "le récepteur Cast", appli_ok: true, lecture: "playing", position_ms: 2452000, duree_ms: 2654000, ecoule_s: 2.5 }],
    [2500, { id: "d1", piece: "salon", genre: "plex", titre: "Farscape saison 1 épisode 3", statut: "confirme", raison: "la lecture tourne et avance", tv: "on", appli: "le récepteur Cast", appli_ok: true, lecture: "playing", position_ms: 2454600, duree_ms: 2654000, ecoule_s: 5 }],
    [600, { id: "d2", piece: "chambre", genre: "plex", titre: "Ad Astra", cle: "demo:4", attendue: "Plex", statut: "attente", raison: "vérification en cours", tv: "on", appli: "OQEE", appli_ok: false, lecture: "", ecoule_s: 0 }],
    [3000, { id: "d2", piece: "chambre", genre: "plex", titre: "Ad Astra", cle: "demo:4", attendue: "Plex", statut: "non_confirme", raison: "la box est restée sur OQEE", tv: "on", appli: "OQEE", appli_ok: false, lecture: "", ecoule_s: 20 }],
  ];
  const t: ReturnType<typeof setTimeout>[] = [];
  let acc = 0;
  for (const [d, e] of pas) { acc += d; t.push(setTimeout(() => push({ ...base, position_ms: 0, duree_ms: 0, ...e, recu: Date.now() } as Etat), acc)); }
  return () => t.forEach(clearTimeout);
}

function useTv(): [Record<string, Etat>, (piece: string) => void] {
  const [tvs, setTvs] = useState<Record<string, Etat>>({});
  useEffect(() => {
    const push = (e: Etat) => setTvs((x) => ({ ...x, [e.piece]: { ...e, recu: Date.now() } }));
    if (new URLSearchParams(window.location.search).get("demo") === "tv") return demo(push);
    let ws: WebSocket | null = null, retry: ReturnType<typeof setTimeout> | null = null, alive = true;
    const connect = () => {
      if (!alive) return;
      ws = ouvrirPont(WS_URL);
      ws.onmessage = (ev) => {
        let m: any;
        try { m = JSON.parse(String(ev.data)); } catch { return; }
        if (m.t === "media" && m.kind === "tv_verif" && m.piece) push(m as Etat);
      };
      ws.onclose = () => { if (alive) retry = setTimeout(attendre, 1500); };
    };
    let annuler = () => {};
    const attendre = () => { if (alive) annuler = quandPontPret(connect); };   // le pont à l'écoute d'abord (pont.ts)
    attendre();
    return () => { alive = false; annuler(); if (retry) clearTimeout(retry); ws?.close(); };
  }, []);
  return [tvs, (piece) => setTvs((x) => { const y = { ...x }; delete y[piece]; return y; })];
}

function Pastille({ ok, lib }: { ok: boolean | null; lib: string }) {
  const c = ok === true ? VERT : ok === false ? ROUGE : "rgba(230,243,250,.35)";
  return <span style={{ display: "inline-flex", alignItems: "center", gap: 5, fontSize: 10.5, fontFamily: MONO, letterSpacing: ".06em",
    color: ok === null ? "rgba(230,243,250,.55)" : "#e6f3fa", whiteSpace: "nowrap" }}>
    <span style={{ width: 7, height: 7, borderRadius: "50%", background: c, boxShadow: ok === null ? "none" : `0 0 7px ${c}` }} />{lib}</span>;
}

function Fenetre({ e, index, onClose }: { e: Etat; index: number; onClose: () => void }) {
  const [pos, setPos] = useState<{ x: number; y: number } | null>(null);
  const [replie, setReplie] = useState(false);
  const [relance, setRelance] = useState(false);
  const [, tick] = useState(0);
  const drag = useRef<{ dx: number; dy: number } | null>(null);
  const ref = useRef<HTMLDivElement>(null);
  const v = VERDICT[e.statut];

  useEffect(() => { setRelance(false); }, [e.id, e.statut]);
  // Confirmé et en lecture : la position avance à l'écran entre deux mesures (le Core ne mesure plus, preuve faite).
  useEffect(() => {
    if (!(e.lecture === "playing" && e.statut !== "non_confirme")) return;
    const t = setInterval(() => tick((x) => x + 1), 1000);
    return () => clearInterval(t);
  }, [e.lecture, e.statut]);
  useEffect(() => {
    const mv = (ev: PointerEvent) => { if (drag.current) setPos({ x: ev.clientX - drag.current.dx, y: ev.clientY - drag.current.dy }); };
    const up = () => { drag.current = null; };
    window.addEventListener("pointermove", mv); window.addEventListener("pointerup", up);
    return () => { window.removeEventListener("pointermove", mv); window.removeEventListener("pointerup", up); };
  }, []);

  const position = e.lecture === "playing" && e.statut !== "non_confirme"
    ? Math.min(e.duree_ms || Infinity, e.position_ms + (Date.now() - e.recu)) : e.position_ms;
  const pct = e.duree_ms ? Math.min(100, (position / e.duree_ms) * 100) : 0;
  const lectureLib = e.genre === "app" ? "appli" : e.lecture === "playing" ? "lecture" : e.lecture === "paused" ? "pause" : "inactive";
  const w = 340;
  const place: React.CSSProperties = pos ? { left: pos.x, top: pos.y } : { right: 40, bottom: 28 + index * (replie ? 50 : 210) };

  return (
    <div ref={ref} role="status" aria-live="polite" style={{ position: "absolute", ...place, width: w, zIndex: 80, pointerEvents: "auto",
      color: "#e6f3fa", fontFamily: "system-ui, sans-serif", background: "linear-gradient(160deg, rgba(89,235,255,.1), rgba(6,10,22,.92) 45%)",
      border: `1px solid ${v.c}88`, boxShadow: `0 0 26px ${v.c}33, 0 16px 40px rgba(0,0,0,.6)`, animation: "tvIn .45s cubic-bezier(.2,.9,.3,1) both" }}>
      {/* en-tête : on la déplace en le tirant */}
      <div onPointerDown={(ev) => { const r = ref.current!.getBoundingClientRect(); drag.current = { dx: ev.clientX - r.left, dy: ev.clientY - r.top }; }}
        style={{ display: "flex", alignItems: "center", gap: 8, padding: "8px 10px", cursor: "grab", borderBottom: replie ? "none" : `1px solid ${CYAN}22`,
          fontFamily: MONO, fontSize: 10, letterSpacing: ".18em", color: CYAN, userSelect: "none" }}>
        TÉLÉ DU {e.piece.toUpperCase()}
        <span style={{ marginLeft: "auto", padding: "2px 7px", border: `1px solid ${v.c}`, color: v.c, letterSpacing: ".14em",
          background: `${v.c}18`, animation: e.statut === "attente" ? "hoPulse 1.1s infinite" : "none" }}>{v.lib}</span>
        <button onClick={() => setReplie((r) => !r)} title={replie ? "Déplier" : "Replier"} style={btn}>{replie ? "▸" : "▾"}</button>
        <button onClick={onClose} title="Fermer" style={btn}>✕</button>
      </div>
      {!replie && <div style={{ padding: "10px 12px 12px" }}>
        <div style={{ display: "flex", gap: 12, flexWrap: "wrap", marginBottom: 10 }}>
          <Pastille ok={e.tv === "on" || e.tv === "playing" || e.tv === "paused" || e.tv === "idle" ? true : e.tv ? false : null}
            lib={e.tv === "off" || e.tv === "standby" ? "éteinte" : e.tv ? "allumée" : "télé ?"} />
          <Pastille ok={e.appli_ok} lib={e.appli ? `${e.appli}${e.appli_ok === false && e.attendue ? ` ≠ ${e.attendue}` : ""}` : "appli ?"} />
          {e.genre === "plex" && <Pastille ok={e.lecture === "playing" ? true : e.lecture ? false : null} lib={lectureLib} />}
        </div>
        <div style={{ display: "flex", gap: 12 }}>
          {e.genre === "plex" && e.cle && <div style={{ width: 62, flex: "none", aspectRatio: "2 / 3", overflow: "hidden", borderRadius: 3,
            border: "1px solid rgba(255,255,255,.12)" }}><Poster k={e.cle} title={e.titre} /></div>}
          <div style={{ flex: 1, minWidth: 0 }}>
            <div style={{ fontSize: 14, lineHeight: 1.3 }}>{e.titre}</div>
            {e.genre === "plex" && e.duree_ms > 0 && <>
              <div style={{ height: 4, background: "rgba(255,255,255,.1)", margin: "10px 0 4px", overflow: "hidden" }}>
                <div style={{ width: `${pct}%`, height: 4, background: v.c, boxShadow: `0 0 8px ${v.c}`, transition: "width 1s linear" }} /></div>
              <div style={{ display: "flex", justifyContent: "space-between", fontFamily: MONO, fontSize: 10.5, color: "rgba(230,243,250,.84)" }}>
                <span>{hms(position)}</span><span>{hms(e.duree_ms)}</span></div></>}
            {e.statut === "attente" && <div style={{ height: 2, background: "rgba(255,255,255,.08)", marginTop: 10 }}>
              <div style={{ width: `${Math.min(100, (e.ecoule_s / (e.delai_s || 20)) * 100)}%`, height: 2, background: ORANGE, transition: "width 2.4s linear" }} /></div>}
            <div style={{ fontSize: 12, marginTop: 8, color: e.statut === "non_confirme" ? ROUGE : "rgba(230,243,250,.65)" }}>
              {e.statut === "non_confirme" ? `Non confirmé : ${e.raison}` : e.statut === "confirme" ? `Confirmé : ${e.raison}` : `Vérification… ${Math.round(e.ecoule_s)} s / ${e.delai_s} s`}</div>
            {e.statut === "non_confirme" && <button disabled={relance} onClick={() => { setRelance(true); post(`tvretry:${e.id}`); }}
              style={{ marginTop: 10, padding: "6px 12px", cursor: relance ? "default" : "pointer", fontFamily: MONO, fontSize: 11, letterSpacing: ".14em",
                color: "#04070d", background: relance ? "rgba(89,235,255,.4)" : CYAN, border: "none" }}>{relance ? "RELANCE…" : "RÉESSAYER"}</button>}
          </div>
        </div>
      </div>}
    </div>
  );
}

const btn: React.CSSProperties = { background: "none", border: "none", color: "#e6f3fa", cursor: "pointer", fontSize: 12, padding: "0 2px" };

export default function TvPip() {
  const [tvs, fermer] = useTv();
  const liste = Object.values(tvs);
  // Une fenêtre ouverte : l'interface reste affichée (elle ne se retire pas au silence de Jarvis).
  useEffect(() => { if (liste.length) post("hold"); }, [liste.length, liste.map((e) => e.statut).join()]);
  if (!liste.length) return null;
  return <>
    {liste.map((e, i) => <Fenetre key={e.piece} e={e} index={i} onClose={() => fermer(e.piece)} />)}
    <style>{`@keyframes tvIn{from{opacity:0;transform:translateY(14px) scale(.94)}}@keyframes hoPulse{50%{opacity:.35}}`}</style>
  </>;
}
