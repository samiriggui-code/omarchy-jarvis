/* Où joindre le Core (4/11). Sur le PC, l'interface est servie par overlay.py sur 127.0.0.1:8768 : les adresses
 * locales, comme avant. Ailleurs (la tablette murale, servie par le Core en https : core/jarvis_core/tablette.py),
 * tout passe par la même origine, que le Core relaie vers le pont (8767), les Paramètres (8772) et Home Assistant. */
const ICI = typeof window !== "undefined" ? window.location : null;
export const DISTANT = !!ICI && !["127.0.0.1:8768", "localhost:8768"].includes(ICI.host) && ICI.protocol === "https:";
export const RELAIS = DISTANT ? `${ICI!.origin}/relais` : "http://127.0.0.1:8767";
export const PONT = DISTANT ? `wss://${ICI!.host}/pont` : "ws://127.0.0.1:8767";
export const REGLAGES = DISTANT ? `${ICI!.origin}/reglages` : "http://127.0.0.1:8772";
export const MAISON = DISTANT ? "/maison" : `${REGLAGES}/maison`;   // le cockpit : sur le PC, servi par les Paramètres
export const HOME_ASSISTANT = DISTANT ? `https://${ICI!.hostname}:8775` : "http://127.0.0.1:8123";

/* Téléphone (4/11) : un écran distant dont le petit côté fait moins de 600 px. Chaque écran s'y range en une colonne ;
 * le PC et la tablette gardent leur disposition. Suit les rotations et les changements de taille. */
import { useEffect, useState } from "react";

export const estTelephone = () => DISTANT && typeof window !== "undefined" && Math.min(window.innerWidth, window.innerHeight) < 600;

export function useTelephone(): boolean {
  const [tel, setTel] = useState(false);
  useEffect(() => {
    const f = () => setTel(estTelephone());
    f();
    window.addEventListener("resize", f);
    return () => window.removeEventListener("resize", f);
  }, []);
  return tel;
}
