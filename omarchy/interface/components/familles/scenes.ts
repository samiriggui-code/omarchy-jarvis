/** Quelle vue pour quelle famille : l'affichage est choisi d'après ce qu'il y a à montrer (samir, 22/12). */
import type { Scene } from "./Vue";
import { agenda, ecole, mails, memoire, titre, vide } from "./scenes-vie";
import { camera, cinema, maison, web } from "./scenes-maison";
import { agents, atelier, automatisations, personas, projets } from "./scenes-travail";
import { sante, securite } from "./scenes-machine";

export const SCENES: Record<string, Scene> = { agenda, mails, memoire, ecole, maison, web, cinema, camera, agents, personas, projets, atelier, automatisations, securite, sante };
/** Une lecture ratée se dit, à la place de la vue. */
export const ECHEC: Scene = (o) => () => { titre(o, ""); vide(o, String(o.v.erreur || "")); };
