/** Ce que Jarvis consulte, dit avec les mots de la maison (Traitement.tsx). Un outil du Core = une source ; plusieurs outils voisins = la même. */
import { BookOpen, BookUser, Bot, Brain, CalendarDays, Camera, Clapperboard, ClipboardList, Cloud, Code2, FileText, Film, Github, Globe, GraduationCap, Hammer, HeartPulse, House, Mail, MessageCircle, Mic, Monitor, Network, Newspaper, NotebookPen, Plane, Play, Satellite, Search, Server, Share2, ShieldCheck, SlidersHorizontal, Sparkles, Terminal, Theater, Timer, TrendingUp, UserRound, Volume2, Wallet, Workflow, type LucideIcon } from "lucide-react";

export type Source = { cle: string; nom: string; I: LucideIcon; c: string };
const CYAN = "#59ebff", BLEU = "#6b8cff", ORANGE = "#ff941f", VERT = "#34d399", ROSE = "#ff5d9e", VIOLET = "#a06bff";
const S: [string, string, LucideIcon, string, string][] = [
  ["agenda", "Agenda", CalendarDays, BLEU, "agenda agenda_lire"], ["mails", "Mails", Mail, ROSE, "gmail mails_lire"], ["messages", "Messages", MessageCircle, VERT, "whatsapp messageries social contacts"],
  ["journee", "Votre journée", ClipboardList, CYAN, "journee brief"], ["meteo", "Météo", Cloud, BLEU, "weather"], ["actus", "Actualités", Newspaper, ORANGE, "actus actus_lire"], ["monde", "Le monde", Globe, BLEU, "monde monde_lire heure_du_monde documentary"],
  ["web", "Recherche web", Search, CYAN, "WebSearch WebFetch web_search search_open open_url"], ["navigateur", "Navigateur", Globe, CYAN, "browser"],
  ["maison", "Maison", House, ORANGE, "home_overview house_devices house_command house_service maison tablette tv_app android freebox"], ["cinema", "Films et séries", Film, ORANGE, "plex_search plex_library plex_play streaming movie_mode"], ["videos", "Vidéos", Play, ROSE, "youtube_play player"],
  ["son", "Son", Volume2, VIOLET, "sound audio_mode"], ["voix", "Voix", Mic, VIOLET, "voice_enroll"], ["camera", "Caméra", Camera, CYAN, "camera_look camera_live camera_scan camera_memory scan_boxes object_focus"], ["visages", "Qui est là", UserRound, CYAN, "who_is_there face_enroll"],
  ["reseau", "Réseau", Network, BLEU, "network_scan"], ["securite", "Sécurité", ShieldCheck, VERT, "security_check menaces veille sentinelle"], ["satellites", "Satellites", Satellite, BLEU, "satellite satellites pi"], ["sante", "État du système", HeartPulse, VERT, "diagnostic diagnostic_lire system_monitor machine_lire self_overview capabilities jarvis_updates ai_usage limite_usage"],
  ["serveurs", "Serveurs", Server, ORANGE, "vps vps_health vps_lire plex_server docker_view deploy dev_servers"], ["terminal", "Terminal", Terminal, VERT, "terminal dev_run sandbox omarchy_run omarchy_commands"], ["ecran", "Écran", Monitor, CYAN, "screen_look affichage display scene window bureaux computer clipboard shell_plugin"], ["applis", "Applications", Monitor, ORANGE, "appli open_app list_apps app_tour"],
  ["github", "GitHub", Github, ORANGE, "github_status"], ["projets", "Projets", Code2, ORANGE, "project_brief projets_brief open_project claude_prompt ichivol improve"], ["atelier", "Atelier", Hammer, ORANGE, "atelier artefact afficher_artefact forge"], ["parametres", "Paramètres", SlidersHorizontal, BLEU, "parametres"], ["schemas", "Schémas", Share2, VIOLET, "diagram project_diagram project_diagrams diaporama presentation"], ["agents", "Agents", Bot, CYAN, "coding_agents hermes orchestrateur dialogue_ia mission Agent Task"], ["automatisations", "Automatisations", Workflow, CYAN, "automatisations routines accords evenements"],
  ["memoire", "Mémoire", BookUser, CYAN, "graphe people memoire_retenir palace_query connaissances connaissances_ajouter"], ["notes", "Notes", NotebookPen, VIOLET, "note_read note_write note_search carnet"], ["documents", "Documents", FileText, BLEU, "document spreadsheet lire_fichier pieces"], ["comptes", "Comptes", Wallet, VERT, "autark"], ["bourse", "Marchés", TrendingUp, VERT, "market"],
  ["rappels", "Rappels", Timer, ORANGE, "remind minuteur notify notifier notifications_read"], ["ecole", "Révisions", GraduationCap, ROSE, "quiz revision lesson"], ["personas", "Personnages", Theater, VIOLET, "persona persona_cards ambiance seance"], ["recettes", "Recettes", BookOpen, ORANGE, "recette"], ["ciel", "Le ciel", Plane, BLEU, "flight_map"], ["studio", "Studio", Clapperboard, ROSE, "studio"],
];
const PAR_OUTIL = new Map(S.flatMap(([cle, nom, I, c, outils]) => outils.split(" ").map((o) => [o, { cle, nom, I, c }] as [string, Source])));

/** Les grandes familles de ce que Jarvis sait faire (vue d'ensemble), dans l'ordre des places : quatre colonnes, de haut en bas. */
export const FAMILLES: [string, string?][] = [["agenda"], ["mails", "Mails et messages"], ["memoire"], ["ecole"], ["maison"], ["web", "Web"], ["cinema", "Films et vidéos"], ["camera", "Vision"], ["agents"], ["personas"], ["projets", "Projets et code"], ["atelier"], ["automatisations"], ["securite"], ["sante", "État du système"], ["parametres"]];

/** Une source par sa clé (« maison », « web »…). */
export const parCle = (cle: string): Source | undefined => { const s = S.find((x) => x[0] === cle); return s && { cle: s[0], nom: s[1], I: s[2], c: s[3] }; };

/** La source d'un outil (« mcp__communication__agenda » → Agenda). Un outil inconnu garde son propre nom, lisible : jamais un nom faux. */
export function source(outil: string): Source {
  const court = outil.split("__").pop() || outil, nom = court.replace(/_/g, " ");
  return PAR_OUTIL.get(court) ?? (/^(browser|playwright)/.test(court) ? PAR_OUTIL.get("browser")! : { cle: `o-${court}`, nom: nom.charAt(0).toUpperCase() + nom.slice(1), I: court ? Sparkles : Brain, c: CYAN });
}
