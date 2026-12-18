"use client";

/**
 * Lecteur YouTube de l'interface, SANS clic nécessaire et pilotable par le Core.
 *
 * Le 12/10, la vidéo restait à 00:00 : la politique d'autoplay par défaut de WebKitGTK est « sans le son », et YouTube
 * se mettait en pause dès que le son était rétabli. overlay.py autorise désormais la lecture AVEC le son (AutoplayPolicy.ALLOW) ;
 * le départ muet reste une sécurité. Jarvis ne clique jamais dessus (l'interface passerait derrière).
 *   - départ en sourdine (toujours permis), puis le son est rétabli par l'API du lecteur (enablejsapi) ;
 *   - « player pause / resume / stop » (événement jarvis-player) passent par la même API ;
 *   - l'état réel (lecture, pause, fin) est écrit dans data-yt-etat : l'état de l'interface envoyé au Core le lit.
 */
import { useEffect, useRef, useState } from "react";

const ORIGINE = "https://www.youtube.com";

export default function Youtube({ id, muet = false }: { id: string; muet?: boolean }) {   // muet : démo
  const ref = useRef<HTMLIFrameElement>(null);
  const [etat, setEtat] = useState<"attente" | "lecture" | "pause" | "fin">("attente");

  const cmd = (func: string, args: unknown[] = []) =>
    ref.current?.contentWindow?.postMessage(JSON.stringify({ event: "command", func, args }), ORIGINE);

  useEffect(() => {
    // Réponses du lecteur : son état (1 = lecture, 2 = pause, 0 = fin).
    const onMsg = (e: MessageEvent) => {
      if (e.origin !== ORIGINE || e.source !== ref.current?.contentWindow) return;
      let d: any;
      try { d = typeof e.data === "string" ? JSON.parse(e.data) : e.data; } catch { return; }
      const s = d?.event === "onStateChange" ? d.info : d?.info?.playerState;   // infoDelivery et initialDelivery
      if (s === 1) setEtat("lecture"); else if (s === 2) setEtat("pause"); else if (s === 0) setEtat("fin");
      else if (s === -1 || s === 3 || s === 5) setEtat("attente");
    };
    // Commandes du Core (outil player) : pause / reprise / arrêt.
    const onPlayer = (e: Event) => {
      const c = String((e as CustomEvent).detail?.cmd || "");
      if (c === "pause") cmd("pauseVideo");
      else if (c === "resume") { cmd("playVideo"); cmd("unMute"); }
      else if (c === "stop") cmd("stopVideo");
    };
    window.addEventListener("message", onMsg);
    window.addEventListener("jarvis-player", onPlayer);
    return () => { window.removeEventListener("message", onMsg); window.removeEventListener("jarvis-player", onPlayer); };
  }, []);

  const auChargement = () => {
    // Abonnement aux événements du lecteur, lecture, puis le son (départ muet = permis sans clic).
    const w = ref.current?.contentWindow;
    if (!w) return;
    w.postMessage(JSON.stringify({ event: "listening", id: 1, channel: "widget" }), ORIGINE);
    cmd("playVideo");
    if (!muet) for (const t of [1200, 2500, 4500]) setTimeout(() => { cmd("unMute"); cmd("setVolume", [100]); }, t);
  };

  return (
    <iframe ref={ref} title="vidéo" data-yt-etat={etat} onLoad={auChargement}
      src={`${ORIGINE}/embed/${id}?autoplay=1&mute=1&playsinline=1&rel=0&enablejsapi=1`}
      allow="autoplay; encrypted-media" style={{ width: "100%", height: "100%", border: 0 }} />
  );
}
