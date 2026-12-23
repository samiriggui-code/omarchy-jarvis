"use client";

/**
 * Un artefact dans l'interface (22/12) : une page écrite par Jarvis, que l'on montre sans jamais lui faire confiance.
 *   - elle vient d'une autre origine (le serveur d'artefacts), dans un cadre sandbox="allow-scripts", jamais allow-same-origin ;
 *   - elle ne parle que par postMessage : on n'écoute que SA fenêtre, et que des messages bien formés ;
 *   - ACTIONS est la liste de ce qu'elle peut demander. Vide en V1 : tout est refusé, et la page le sait.
 */
import { useEffect, useRef, useState } from "react";
import { DISTANT } from "@/lib/api";

const ACTIONS: ReadonlySet<string> = new Set();
const PERMIS = /^http:\/\/(jarvis\.localhost|127\.0\.0\.1):\d+\/cadre\/[a-z0-9]{6,32}\/v\d+$/;
type Message = { jarvis: 1; type: "action"; nom: string };
const lisible = (d: unknown): d is Message => { const m = d as Partial<Message> | null; return !!m && typeof m === "object" && m.jarvis === 1 && m.type === "action" && typeof m.nom === "string" && /^[a-z_]{1,40}$/.test(m.nom); };

export default function Artefact({ url, titre }: { url: string; titre: string }) {
  const cadre = useRef<HTMLIFrameElement>(null), [absent, setAbsent] = useState(false), bon = PERMIS.test(url) && !DISTANT;
  useEffect(() => { if (!bon) return; setAbsent(false); fetch(url, { mode: "no-cors", cache: "no-store" }).catch(() => setAbsent(true)); }, [url, bon]);
  useEffect(() => {
    const f = (e: MessageEvent) => {
      const page = cadre.current?.contentWindow?.frames[0]; if (!page || e.source !== page || !lisible(e.data)) return;   // la page est dans le cadre du serveur, un étage plus bas
      if (!ACTIONS.has(e.data.nom)) { (e.source as Window).postMessage({ jarvis: 1, type: "refus", nom: e.data.nom }, "*"); window.dispatchEvent(new CustomEvent("jarvis-artefact-refus", { detail: e.data.nom })); }
    };
    window.addEventListener("message", f); return () => window.removeEventListener("message", f);
  }, []);
  if (!bon || absent) return <p style={{ margin: 0, padding: 28, fontSize: 18, lineHeight: 1.45 }}>{DISTANT ? "Cet artefact s'ouvre pour l'instant sur le PC seulement." : absent ? "Le serveur d'artefacts ne répond pas." : "Adresse d'artefact refusée."}</p>;
  return <iframe ref={cadre} data-artefact="" src={url} title={titre || "Artefact"} sandbox="allow-scripts" referrerPolicy="no-referrer" style={{ display: "block", width: "100%", height: "100%", minHeight: 460, border: 0, background: "#0b1424" }} />;
}
