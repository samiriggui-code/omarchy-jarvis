/* Attendre que le pont du Core écoute avant d'ouvrir le WebSocket (4/11).
 *
 * Sur le PC, l'interface (overlay.py) vit plus longtemps que le Core : pendant un redémarrage du Core, et au
 * démarrage de la machine (l'interface est prête quelques secondes avant le pont), chaque `new WebSocket` sur
 * 127.0.0.1:8767 échouait et s'écrivait « Connection refused » dans la console. overlay.py répond sur /_pont (même
 * origine) en lisant la table des ports du noyau, sans connexion d'essai : on n'ouvre le WebSocket qu'une fois le
 * pont à l'écoute. Ailleurs (la tablette, servie par le Core lui-même), tout de suite. */
import { DISTANT } from "./hote";

const ATTENTE_MS = 1000;

/** Appelle `faire` dès que le pont écoute ; rend de quoi annuler l'attente. */
export function quandPontPret(faire: () => void): () => void {
  let fini = false;
  let t: ReturnType<typeof setTimeout> | null = null;
  const go = () => { if (!fini) { fini = true; faire(); } };
  if (typeof window === "undefined" || DISTANT) { go(); return () => { fini = true; }; }
  const voir = () => {
    if (fini) return;
    fetch("/_pont", { cache: "no-store" })
      .then((r) => (r.ok ? r.json() : { pret: true }))     // servie par autre chose qu'overlay.py (next dev) : comme avant
      .then((x: { pret?: boolean }) => { if (x.pret) go(); else t = setTimeout(voir, ATTENTE_MS); })
      .catch(() => { t = setTimeout(voir, ATTENTE_MS); });
  };
  voir();
  return () => { fini = true; if (t) clearTimeout(t); };
}
