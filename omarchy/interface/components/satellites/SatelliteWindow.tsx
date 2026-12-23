"use client";

/**
 * Fenêtre SATELLITE DU SALON : l'état RÉEL du Raspberry Pi du salon (core : jarvis_core/satellite.py, outil « satellite »).
 *
 *   verdict : En ligne (vert) · Partiel (orange : l'ancien jarvis-ear seul, ou sans jeton d'administration) · Hors ligne (rouge)
 *   Core vu par le Pi (joint, latence), annonce reçue par le Core, micro et mot de réveil, enceintes, caméra (aperçu en direct),
 *   sessions Claude branchées, derniers appels et journal ; chaque ligne absente du Pi est dite « non communiqué », jamais inventée.
 *
 * Ouverte par le message « satellite » du pont ; tant qu'elle est ouverte, elle relit l'état toutes les 3 s et l'image de la
 * caméra chaque seconde, par le relais du Core (/satellite/etat.json, /satellite/camera.jpg) : aucune adresse, aucun jeton,
 * aucune URL du Pi n'arrive dans la page (mode tournage). Déplaçable (glisser par l'en-tête), repliable, fermable.
 */
import { useEffect, useRef, useState } from "react";
import { PONT, RELAIS, lireRelais, ouvrirPont, quandPontPret } from "@/lib/api";

const WS_URL = PONT;
const RELAY = RELAIS;
const MONO = "ui-monospace, monospace";
const CYAN = "#59ebff", VERT = "#34d399", ORANGE = "#ff941f", ROUGE = "#f2246b", GRIS = "rgba(230,243,250,.45)";
const post = (m: string) => (window as any).webkit?.messageHandlers?.jarvis?.postMessage(m);

type Bloc = Record<string, any> | null;
type Vue = {
  en_ligne: boolean; verifie_le: number; logiciel: string | null; api: string; raison: string; version: string | null;
  mode: string | null; core: Bloc; annonce: Bloc; micro: Bloc; enceintes: Bloc; camera: Bloc; passerelle: Bloc;
  core_configure: boolean | null; registre: Bloc; focus?: string;
  sessions: { nom: string; type: string; branche: boolean; revoque: boolean; dernier_usage: number | null; appels_total: number; dernier_outil: string | null }[];
  appels: { ts: number; client_nom: string | null; outil: string; statut: string; duree_ms: number; resume: string }[];
  evenements: { ts: number; type: string; niveau: string; message: string }[];
};

const LIB: Record<string, string> = {
  ecoute: "écoute", capture: "capte une phrase", muet: "muet", lecture: "coupé pendant le son", pause: "en pause (direct caméra)",
  arrete: "à l'arrêt", absent: "absent", erreur: "en erreur", pret: "prêt", occupe: "occupé", injoignable: "injoignable",
  connecte: "joint", attente: "en attente du Core", ok: "répond",
};
const BON = new Set(["ecoute", "capture", "lecture", "pret", "occupe", "connecte", "ok"]);
const MOYEN = new Set(["muet", "pause", "attente", "arrete"]);
const couleur = (e?: string | null) => !e ? GRIS : BON.has(e) ? VERT : MOYEN.has(e) ? ORANGE : ROUGE;
const heure = (ts?: number | null) => ts ? new Date(ts * 1000).toLocaleTimeString("fr-FR") : "—";
const ilya = (ts?: number | null) => {
  if (!ts) return "jamais";
  const s = Math.max(0, Math.round(Date.now() / 1000 - ts));
  return s < 60 ? `il y a ${s} s` : s < 3600 ? `il y a ${Math.round(s / 60)} min` : `à ${heure(ts)}`;
};
const OUTIL: Record<string, string> = { jarvis_dire: "dire", jarvis_notifier: "notifier", jarvis_etat: "état", jarvis_confier: "consigne", initialisation: "branchement" };

function Ligne({ lib, etat, detail }: { lib: string; etat?: string | null; detail?: string }) {
  const c = couleur(etat);
  return <div style={{ display: "flex", alignItems: "center", gap: 8, padding: "4px 0", fontSize: 12.5 }}>
    <span style={{ width: 8, height: 8, borderRadius: "50%", flex: "none", background: c, boxShadow: etat ? `0 0 7px ${c}` : "none" }} />
    <span style={{ width: 118, flex: "none", fontFamily: MONO, fontSize: 10.5, letterSpacing: ".1em", color: "rgba(230,243,250,.84)" }}>{lib}</span>
    <span style={{ color: etat ? "#e6f3fa" : GRIS }}>{etat ? (LIB[etat] ?? etat) : "non communiqué"}{detail ? <span style={{ color: "rgba(230,243,250,.84)" }}> · {detail}</span> : null}</span>
  </div>;
}

function Titre({ children }: { children: React.ReactNode }) {
  return <div style={{ fontFamily: MONO, fontSize: 9.5, letterSpacing: ".2em", color: CYAN, margin: "12px 0 4px", opacity: .85 }}>{children}</div>;
}

function Camera({ active }: { active: boolean }) {
  const [n, setN] = useState(0);
  const [ok, setOk] = useState(true);
  useEffect(() => {
    if (!active) return;
    const t = setInterval(() => setN((x) => x + 1), 1000);
    return () => clearInterval(t);
  }, [active]);
  if (!active) return null;
  return <div style={{ position: "relative", marginTop: 6, aspectRatio: "16 / 9", background: "#02050c", border: `1px solid ${CYAN}33`, overflow: "hidden" }}>
    {/* eslint-disable-next-line @next/next/no-img-element */}
    <img src={`${RELAY}/satellite/camera.jpg?n=${n}`} alt="Caméra du salon" onLoad={() => setOk(true)} onError={() => setOk(false)}
      style={{ width: "100%", height: "100%", objectFit: "cover", display: ok ? "block" : "none" }} />
    {!ok && <div style={{ position: "absolute", inset: 0, display: "grid", placeItems: "center", fontSize: 12, color: GRIS }}>pas d'image de la caméra pour l'instant</div>}
    {ok && <span style={{ position: "absolute", top: 6, left: 8, fontFamily: MONO, fontSize: 9.5, letterSpacing: ".16em", color: ROUGE }}>● DIRECT</span>}
  </div>;
}

export default function SatelliteWindow() {
  const [v, setV] = useState<Vue | null>(null);
  const [pos, setPos] = useState<{ x: number; y: number } | null>(null);
  const [replie, setReplie] = useState(false);
  const drag = useRef<{ dx: number; dy: number } | null>(null);
  const ref = useRef<HTMLDivElement>(null);
  const ouverte = v !== null;

  // Le Core ouvre la fenêtre (outil « satellite ») avec un premier état lu à l'instant.
  useEffect(() => {
    let ws: WebSocket | null = null, retry: ReturnType<typeof setTimeout> | null = null, alive = true;
    const connect = () => {
      if (!alive) return;
      ws = ouvrirPont(WS_URL);
      ws.onmessage = (ev) => {
        let m: any;
        try { m = JSON.parse(String(ev.data)); } catch { return; }
        if (m.t === "media" && m.kind === "satellite") { setV(m as Vue); setReplie(false); }
      };
      ws.onclose = () => { if (alive) retry = setTimeout(attendre, 1500); };
    };
    let annuler = () => {};
    const attendre = () => { if (alive) annuler = quandPontPret(connect); };   // le pont à l'écoute d'abord (pont.ts)
    attendre();
    return () => { alive = false; annuler(); if (retry) clearTimeout(retry); ws?.close(); };
  }, []);

  // Ouverte : relue sur le Pi toutes les 3 s. Relais du Core muet → la fenêtre le dit (rien n'est gardé comme « en ligne »).
  useEffect(() => {
    if (!ouverte) return;
    post("hold");
    let stop = false;
    const lire = async () => {
      try {
        const r = await lireRelais("/satellite/etat.json");
        const d = await r.json();
        if (!stop) setV((x) => x && { ...d, focus: x.focus });
      } catch {
        if (!stop) setV((x) => x && { ...x, en_ligne: false, raison: "le Core ne répond pas : état du satellite inconnu", verifie_le: Date.now() / 1000 });
      }
    };
    const t = setInterval(lire, 3000);
    return () => { stop = true; clearInterval(t); };
  }, [ouverte]);

  useEffect(() => {
    const mv = (ev: PointerEvent) => { if (drag.current) setPos({ x: ev.clientX - drag.current.dx, y: ev.clientY - drag.current.dy }); };
    const up = () => { drag.current = null; };
    window.addEventListener("pointermove", mv); window.addEventListener("pointerup", up);
    return () => { window.removeEventListener("pointermove", mv); window.removeEventListener("pointerup", up); };
  }, []);

  if (!v) return null;
  const partiel = v.en_ligne && v.api !== "ok";
  const verdict = !v.en_ligne ? { lib: "HORS LIGNE", c: ROUGE } : partiel ? { lib: "PARTIEL", c: ORANGE } : { lib: "EN LIGNE", c: VERT };
  const cam = v.camera?.etat;
  const coreDetail = v.core ? [v.core.latence_ms != null ? `${v.core.latence_ms} ms` : "", v.core.dernier_contact ? `dernier contact ${ilya(v.core.dernier_contact)}` : "",
    v.core.derniere_erreur || ""].filter(Boolean).join(" · ") : v.core_configure ? "adresse du Core configurée ; l'ancien service ne dit pas s'il le joint" : "";
  const reg = v.registre;
  const branchees = v.sessions.filter((s) => s.branche);
  const place: React.CSSProperties = pos ? { left: pos.x, top: pos.y } : { left: 40, top: 84 };

  return (
    <div ref={ref} role="status" aria-live="polite" style={{ position: "absolute", ...place, width: 410, maxHeight: "calc(100vh - 220px)", zIndex: 79,
      pointerEvents: "auto", display: "flex", flexDirection: "column", color: "#e6f3fa", fontFamily: "system-ui, sans-serif",
      background: "linear-gradient(160deg, rgba(89,235,255,.08), rgba(6,10,22,.94) 40%)", border: `1px solid ${verdict.c}88`,
      boxShadow: `0 0 26px ${verdict.c}33, 0 16px 40px rgba(0,0,0,.6)`, animation: "satIn .45s cubic-bezier(.2,.9,.3,1) both" }}>
      <div onPointerDown={(ev) => { const r = ref.current!.getBoundingClientRect(); drag.current = { dx: ev.clientX - r.left, dy: ev.clientY - r.top }; }}
        style={{ display: "flex", alignItems: "center", gap: 8, padding: "8px 10px", cursor: "grab", borderBottom: replie ? "none" : `1px solid ${CYAN}22`,
          fontFamily: MONO, fontSize: 10, letterSpacing: ".18em", color: CYAN, userSelect: "none", flex: "none" }}>
        SATELLITE DU SALON
        <span style={{ marginLeft: "auto", padding: "2px 7px", border: `1px solid ${verdict.c}`, color: verdict.c, letterSpacing: ".14em", background: `${verdict.c}18` }}>{verdict.lib}</span>
        <button onClick={() => setReplie((r) => !r)} title={replie ? "Déplier" : "Replier"} style={btn}>{replie ? "▸" : "▾"}</button>
        <button onClick={() => setV(null)} title="Fermer" style={btn}>✕</button>
      </div>
      {!replie && <div style={{ padding: "8px 12px 12px", overflowY: "auto" }}>
        {!v.en_ligne && <div style={{ padding: "10px 12px", margin: "4px 0 6px", border: `1px solid ${ROUGE}66`, background: `${ROUGE}14` }}>
          <div style={{ fontSize: 14, color: ROUGE, fontWeight: 600 }}>Hors ligne</div>
          <div style={{ fontSize: 12.5, marginTop: 4, color: "rgba(230,243,250,.84)" }}>{v.raison || "le satellite ne répond pas"}</div>
        </div>}
        {v.en_ligne && v.raison && <div style={{ fontSize: 12, color: ORANGE, margin: "2px 0 6px" }}>{v.raison}</div>}

        {v.en_ligne && <>
          <Titre>LIAISON</Titre>
          <Ligne lib="LOGICIEL" etat={v.logiciel ? "ok" : null}
            detail={v.logiciel === "satellite" ? `satellite ${v.version ?? ""}${v.mode === "degrade" ? " · mode dégradé" : ""}` : v.logiciel === "jarvis-ear" ? "ancien jarvis-ear" : v.logiciel ?? ""} />
          <Ligne lib="CORE VU PAR LE PI" etat={v.core?.etat ?? null} detail={coreDetail} />
        </>}
        <Ligne lib="ANNONCE AU CORE" etat={reg ? (reg.en_ligne ? "connecte" : "injoignable") : null}
          detail={reg ? `dernière nouvelle il y a ${reg.vu_il_y_a_s} s` : "aucune annonce reçue depuis le démarrage du Core"} />

        {v.en_ligne && <>
          <Titre>MATÉRIEL</Titre>
          <Ligne lib="MICRO" etat={v.micro?.etat} detail={[v.micro?.reveil_actif && v.micro?.mot_de_reveil ? `réveil « ${String(v.micro.mot_de_reveil).replace(/_/g, " ")} »` : "",
            v.micro?.derniere_phrase ? `dernière phrase ${ilya(v.micro.derniere_phrase)}` : ""].filter(Boolean).join(" · ")} />
          <Ligne lib="ENCEINTES" etat={v.enceintes?.etat} detail={v.enceintes?.derniere_lecture ? `dernier son ${ilya(v.enceintes.derniere_lecture)}` : ""} />
          <Ligne lib="CAMÉRA" etat={cam} detail={v.camera?.spectateurs ? `${v.camera.spectateurs} spectateur(s)` : ""} />
          <Camera active={cam === "pret"} />

          <Titre>SESSIONS CLAUDE BRANCHÉES</Titre>
          {v.api !== "ok" ? <div style={{ fontSize: 12, color: GRIS }}>indisponible : la page d'état du satellite ne répond pas au Core</div>
            : !v.sessions.length ? <div style={{ fontSize: 12, color: GRIS }}>aucun jeton client créé sur le satellite</div>
              : v.sessions.slice(0, 6).map((s) => <div key={s.nom} style={{ display: "flex", gap: 8, alignItems: "center", fontSize: 12.5, padding: "3px 0" }}>
                <span style={{ width: 8, height: 8, borderRadius: "50%", background: s.revoque ? ROUGE : s.branche ? VERT : GRIS }} />
                <span style={{ flex: 1 }}>{s.nom} <span style={{ color: GRIS }}>· {s.type}</span></span>
                <span style={{ fontFamily: MONO, fontSize: 10.5, color: "rgba(230,243,250,.84)" }}>
                  {s.revoque ? "révoqué" : s.branche ? "branchée" : ilya(s.dernier_usage)} · {s.appels_total} appel{s.appels_total > 1 ? "s" : ""}</span>
              </div>)}
          {v.api === "ok" && <div style={{ fontSize: 11, color: GRIS, marginTop: 2 }}>{branchees.length} branchée{branchees.length > 1 ? "s" : ""} ces 5 dernières minutes</div>}

          {v.api === "ok" && <>
            <Titre>DERNIERS APPELS</Titre>
            {!v.appels.length ? <div style={{ fontSize: 12, color: GRIS }}>aucun appel</div> : v.appels.slice(0, 5).map((a, i) =>
              <div key={i} style={{ display: "flex", gap: 8, fontSize: 12, padding: "2px 0" }}>
                <span style={{ fontFamily: MONO, fontSize: 10.5, color: GRIS, flex: "none" }}>{heure(a.ts)}</span>
                <span style={{ color: a.statut === "ok" ? VERT : a.statut === "accord_requis" || a.statut === "limite" ? ORANGE : ROUGE, flex: "none" }}>{OUTIL[a.outil] ?? a.outil}</span>
                <span style={{ flex: 1, minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", color: "rgba(230,243,250,.84)" }}>{a.client_nom ?? "?"} · {a.resume}</span>
              </div>)}
            <Titre>JOURNAL</Titre>
            {!v.evenements.length ? <div style={{ fontSize: 12, color: GRIS }}>journal vide</div> : v.evenements.slice(0, v.focus === "journal" ? 12 : 6).map((e, i) =>
              <div key={i} style={{ display: "flex", gap: 8, fontSize: 12, padding: "2px 0" }}>
                <span style={{ fontFamily: MONO, fontSize: 10.5, color: GRIS, flex: "none" }}>{heure(e.ts)}</span>
                <span style={{ color: e.niveau === "erreur" ? ROUGE : e.niveau === "avert" ? ORANGE : "rgba(230,243,250,.85)" }}>{e.message}</span>
              </div>)}
          </>}
        </>}
        <div style={{ marginTop: 10, fontFamily: MONO, fontSize: 9.5, letterSpacing: ".08em", color: GRIS }}>lu sur le Pi à {heure(v.verifie_le)} · relu toutes les 3 s</div>
      </div>}
      <style>{`@keyframes satIn{from{opacity:0;transform:translateY(-10px) scale(.95)}}`}</style>
    </div>
  );
}

const btn: React.CSSProperties = { background: "none", border: "none", color: "#e6f3fa", cursor: "pointer", fontSize: 12, padding: "0 2px" };
