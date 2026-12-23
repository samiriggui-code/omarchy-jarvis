"""La configuration unique de Jarvis : `~/.config/jarvis/jarvis.toml` (passation du 2/11, §1.1 ; discipline de Cindy).

Un seul fichier, rangé par sections (`[voix]`, `[ecoute]`, `[reveil]`…), et un seul SCHÉMA, ici : pour chaque réglage,
son type, ses bornes, sa valeur par défaut, son libellé, une aide d'une ligne et la variable `JARVIS_*` historique
qu'il remplace. Le reste de Jarvis lit encore `os.environ` : au démarrage, `appliquer()` y pose les valeurs du TOML.

  Priorité   LE TOML FAIT FOI. Une variable de l'environnement (fichier `core/.env`, drop-in systemd
             `jarvis-core.service.d/*.conf`, shell) qui diffère d'un réglage écrit dans le TOML est remplacée, et le
             journal le dit une fois (« ignorée, le TOML fait foi »). Avant, `load_dotenv` laissait la variable déjà
             posée par systemd : `endpoint.conf` imposait 0,5 en silence au lieu du 0,8 voulu par le code.
             Une valeur égale au défaut retire la variable : le défaut du code s'applique (le même que le schéma).
             Un réglage ABSENT du TOML garde l'environnement (compatibilité avant migration) ; le journal les compte.
             Sans `jarvis.toml`, rien ne change : l'environnement fait foi comme avant.
  Écriture   `set()` valide et normalise (type, bornes, choix), écrit un fichier temporaire puis le renomme (0600), et
             journalise chaque changement : clé, ancienne et nouvelle valeur (jamais un secret : les secrets sont dans
             le trousseau, `secrets.py`), dans le journal du Core et `~/.local/state/jarvis/reglages.jsonl`.
  À chaud    `get()` relit le fichier s'il a changé (mtime) ; `surveiller()` le relit toutes les 2 s et repose
             l'environnement. Un réglage lu une fois au démarrage (`redemarrage`) attend le prochain démarrage.
  Verrou     les réglages qui affaiblissent une garde (`verrou`) se changent dans le fichier, jamais par l'interface.
  Modules    la section `[modules]` (3/11, passation §1.3) : un booléen par module du registre (`socle/registre/modules.py`),
             actif par défaut. Hors du schéma : la liste des modules vient du registre, pas d'ici ; `module_actif()`,
             `modules_ecrits()` et `ecrire_module()` la lisent et l'écrivent. Pas de variable d'environnement.
  Experts    la section `[experts]` (page Paramètres, rubrique Experts) : un booléen par expert (`agents/experts/<id>`),
             actif par défaut, lue et écrite comme `[modules]` (`expert_actif()`, `experts_ecrits()`, `ecrire_expert()`).
             Elle ne compte que si `cerveau.experts` (JARVIS_EXPERTS) est allumé : `agents/delegation.py` l'honore.
  Personas   la section `[personas]` (page Paramètres, rubrique Personas) : un booléen par persona (`core/data/personas/<clé>`),
             actif par défaut, lue et écrite comme `[experts]` (`persona_actif()`, `personas_ecrits()`, `ecrire_persona()`).
             Un persona coupé n'est plus incarnable et ses déclencheurs sont ignorés. Les personas ne sont PAS les experts.
  MCP        la section `[mcp]` (étape 7 du chantier « Jarvis structuré ») : les serveurs MCP EXTÉRIEURS que le cerveau
             peut utiliser, un tableau `[[mcp.serveur]]` par serveur (nom, transport, commande ou adresse, secret par
             son nom dans le trousseau, outils permis). Hors du schéma plat : `serveurs_mcp_ecrits()` rend les tables
             telles qu'écrites, `connexions/mcp/client.py` les valide. Aucun serveur par défaut ; jamais un secret ici.

    cd core && .venv/bin/python -m jarvis_core.socle.config.config migrer            # à blanc : ce qui serait repris
    cd core && .venv/bin/python -m jarvis_core.socle.config.config migrer --ecrire   # écrit jarvis.toml (sans secrets)
    cd core && .venv/bin/python -m jarvis_core.socle.config.config montrer           # les valeurs en vigueur

`JARVIS_CONFIG` change le chemin du fichier (tests). Rien de lourd ici : ce module est chargé au démarrage du Core
(tomllib de la bibliothèque standard pour lire ; tomlkit seulement pour écrire, au premier `set()`).
"""
from __future__ import annotations

import json
import logging
import math
import os
import re
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable

logger = logging.getLogger("jarvis.config")

BOOL, INT, FLOAT, TEXTE, LISTE, CHOIX = "bool", "int", "float", "texte", "liste", "choix"
TYPES = (BOOL, INT, FLOAT, TEXTE, LISTE, CHOIX)


@dataclass(frozen=True)
class Reglage:
    section: str
    cle: str
    env: str                 # la variable JARVIS_* historique (lue par le code, posée par appliquer())
    type: str
    defaut: Any              # None : « vide », le code garde son propre défaut (valeur calculée, constante ailleurs)
    libelle: str
    aide: str                # une ligne
    min: float | None = None
    max: float | None = None
    choix: tuple[str, ...] = ()
    redemarrage: bool = False   # lu une seule fois (au chargement du module ou au démarrage de l'agent)
    verrou: bool = False        # affaiblit une garde : modifiable dans le fichier seulement, jamais par l'interface
    prive: bool = False         # adresse, position, identité : masqué en mode tournage
    perimes: tuple = ()         # anciennes valeurs connues pour fausses : la migration les remplace par le défaut
    motif: str = ""             # expression régulière d'un texte valide

    @property
    def id(self) -> str:
        return f"{self.section}.{self.cle}"


@dataclass(frozen=True)
class Section:
    id: str
    titre: str
    groupe: str
    aide: str


# Groupes de la page Paramètres, comme ceux de Cindy (jarvisSettingsLayout.ts) : Jarvis d'abord, puis le reste.
GROUPES: tuple[tuple[str, str], ...] = (
    ("jarvis", "Jarvis"),
    ("maison", "Maison et appareils"),
    ("travail", "Travail"),
    ("avance", "Avancé"),
)

SECTIONS: tuple[Section, ...] = (
    Section("voix", "Voix", "jarvis", "Comment Jarvis parle : synthèse, langue, voix des personnages."),
    Section("ecoute", "Écoute", "jarvis", "Le micro, la fin de phrase, la transcription, qui parle."),
    Section("coupure", "Coupure de parole", "jarvis", "Couper Jarvis de la voix pendant qu'il parle."),
    Section("reveil", "Mot de réveil", "jarvis", "« Hey Jarvis » : seuil et garde-fous."),
    Section("cerveau", "Cerveau", "jarvis", "Moteurs, modèles et outils du cerveau."),
    Section("memoire", "Mémoire", "jarvis", "Le fil de conversation et le coffre de notes."),
    Section("connaissances", "Connaissances", "jarvis", "Vos documents cherchés par le sens : Ollama, modèles des vecteurs et leurs secours."),
    Section("veilleur", "Veilleur", "jarvis", "Ce que Jarvis fait de lui-même : accueil, brief, rapport, alertes."),
    Section("interface", "Interface", "jarvis", "Les fenêtres du HUD : tuiles façon Hyprland, réserve, couleurs, écarts."),
    Section("maison", "Maison", "maison", "Home Assistant, Plex, Freebox, la position de la maison."),
    Section("appareils", "Appareils", "maison", "Satellite du salon, caméra, téléphone."),
    Section("messages", "Messages", "maison", "WhatsApp, Gmail, notifications sur le téléphone, bots Telegram et Discord."),
    Section("famille", "Famille", "maison", "L'école des enfants : programme de l'année, révisions."),
    Section("projets", "Projets", "travail", "Projets, missions, atelier, agents de code."),
    Section("serveurs", "Serveurs", "travail", "VPS, Pi du salon, iLO, Hostinger, 304NotModified."),
    Section("bureau", "Bureau", "travail", "Les bureaux d'Omarchy, les gestes, la session éveillée."),
    Section("securite", "Sécurité", "avance", "Les gardes : commandes, mémoire, actions critiques, projets protégés."),
    Section("veille", "Veille", "avance", "Menaces sur les domaines, les adresses et le réseau. Jarvis propose, rien n'est bloqué."),
)
_SECTIONS = {s.id: s for s in SECTIONS}


def _r(type_: str, section: str, cle: str, env: str, defaut: Any, libelle: str, aide: str, **kw: Any) -> Reglage:
    return Reglage(section, cle, env, type_, defaut, libelle, aide, **kw)


def B(s: str, c: str, e: str, d: bool | None, lib: str, aide: str, **kw: Any) -> Reglage:
    return _r(BOOL, s, c, e, d, lib, aide, **kw)


def F(s: str, c: str, e: str, d: float | None, mn: float, mx: float, lib: str, aide: str, **kw: Any) -> Reglage:
    return _r(FLOAT, s, c, e, d, lib, aide, min=mn, max=mx, **kw)


def I(s: str, c: str, e: str, d: int | None, mn: int, mx: int, lib: str, aide: str, **kw: Any) -> Reglage:  # noqa: E743
    return _r(INT, s, c, e, d, lib, aide, min=mn, max=mx, **kw)


def T(s: str, c: str, e: str, d: str | None, lib: str, aide: str, **kw: Any) -> Reglage:
    return _r(TEXTE, s, c, e, d, lib, aide, **kw)


def L(s: str, c: str, e: str, lib: str, aide: str, **kw: Any) -> Reglage:
    return _r(LISTE, s, c, e, None, lib, aide, **kw)


def C(s: str, c: str, e: str, d: str | None, choix: tuple[str, ...], lib: str, aide: str, **kw: Any) -> Reglage:
    return _r(CHOIX, s, c, e, d, lib, aide, choix=choix, **kw)


_URL = r"^https?://[^\s]+$"
_HEURE = r"^(0|off|non|([01]?\d|2[0-3]):[0-5]\d)$"
_TAILLE = r"^\d+(\.\d+)?[KMG]?$"

# ── Le schéma ────────────────────────────────────────────────────────────────────────────────────────────────────────
# Défaut None : le code garde son propre défaut (calculé, ou constante d'un autre module) ; l'aide dit lequel.
SCHEMA: tuple[Reglage, ...] = (
    # ── voix ──
    C("voix", "moteur", "JARVIS_VOIX", "classique", ("classique", "pipecat"), "Boucle vocale",
      "classique = la boucle d'origine ; pipecat = la voix dans un service à part (jarvis-voix-pipecat).", redemarrage=True),
    B("voix", "flux", "JARVIS_TTS_FLUX", True, "Voix en flux", "Jarvis commence à parler avant d'avoir reçu toute la phrase."),
    B("voix", "phrase_par_phrase", "JARVIS_VOIX_PHRASES", True, "Parler dès la première phrase",
      "Jarvis dit sa réponse phrase par phrase pendant qu'il l'écrit (voix du PC, sans personnage)."),
    T("voix", "langue", "JARVIS_TTS_LANGUAGE", "fr", "Langue de la synthèse", "Code de langue envoyé à ElevenLabs (fr, en…).",
      motif=r"^[a-z]{2}(-[A-Za-z]{2})?$", redemarrage=True),
    T("voix", "voix_anglaise", "JARVIS_TTS_VOICE_EN", None, "Voix anglaise", "Identifiant ElevenLabs de la voix en anglais ; vide = la voix de Jarvis."),
    T("voix", "modele_elevenlabs", "JARVIS_ELEVENLABS_LIVE_MODEL", "eleven_flash_v2_5", "Modèle ElevenLabs",
      "Modèle de synthèse en direct (flash : le plus rapide).", redemarrage=True),
    B("voix", "repli_elevenlabs", "JARVIS_ELEVENLABS_FALLBACK", False, "Voix ElevenLabs activée",
      "La synthèse de la voix de Jarvis. Décochée sans Voicebox : Jarvis ne parle plus.", redemarrage=True),
    T("voix", "voix_jarvis", "JARVIS_ELEVENLABS_VOICE_JARVIS", None, "Voix de Jarvis", "Identifiant ElevenLabs ; vide = la voix d'origine."),
    T("voix", "voix_claude", "JARVIS_ELEVENLABS_VOICE_CLAUDE", None, "Voix de Claude", "Identifiant ElevenLabs ; vide = la voix d'origine."),
    T("voix", "voix_cursor", "JARVIS_ELEVENLABS_VOICE_CURSOR", None, "Voix de Cursor", "Identifiant ElevenLabs ; vide = la voix d'origine."),
    T("voix", "voix_hermes", "JARVIS_ELEVENLABS_VOICE_HERMES", None, "Voix d'Hermes", "Identifiant ElevenLabs ; vide = la voix d'origine."),
    B("voix", "voicebox", "JARVIS_VOICEBOX", True, "Sonder Voicebox", "Désactivé : Voicebox n'est plus sondé ni signalé comme dégradé."),
    B("voix", "voicebox_synthese", "JARVIS_VOICEBOX_TTS", False, "Synthèse par Voicebox", "Expérimental : Voicebox parle à la place d'ElevenLabs."),
    T("voix", "voicebox_url", "JARVIS_VOICEBOX_URL", "http://127.0.0.1:17600", "Adresse de Voicebox", "Serveur Voicebox local.", motif=_URL),
    F("voix", "voicebox_delai_s", "JARVIS_VOICEBOX_TIMEOUT", 60.0, 1, 600, "Délai Voicebox (s)", "Attente maximale d'une synthèse Voicebox."),
    T("voix", "repliques_coupees", "JARVIS_REPLIQUES_OFF", None, "Répliques coupées", "Familles de répliques de la banque à taire : demarrage, attente, systeme (séparées par des virgules)."),
    T("voix", "voicebox_profil_jarvis", "JARVIS_VOICEBOX_PROFILE_JARVIS", None, "Profil Voicebox de Jarvis", "Vide = le profil d'origine."),
    T("voix", "voicebox_profil_fr", "JARVIS_VOICEBOX_PROFILE_FR", "jarvis-fr", "Profil Voicebox français", "Profil de la voix française."),
    T("voix", "voicebox_profil_en", "JARVIS_VOICEBOX_PROFILE_EN", "jarvis-en", "Profil Voicebox anglais", "Profil de la voix anglaise."),
    T("voix", "voicebox_profil_doux", "JARVIS_VOICEBOX_PROFILE_SOFT", "jarvis-soft", "Profil Voicebox doux", "Profil de la voix douce."),
    T("voix", "voicebox_profil_claude", "JARVIS_VOICEBOX_PROFILE_CLAUDE", None, "Profil Voicebox de Claude", "Vide = le profil d'origine."),
    T("voix", "voicebox_profil_cursor", "JARVIS_VOICEBOX_PROFILE_CURSOR", None, "Profil Voicebox de Cursor", "Vide = le profil d'origine."),
    T("voix", "voicebox_profil_hermes", "JARVIS_VOICEBOX_PROFILE_HERMES", None, "Profil Voicebox d'Hermes", "Vide = le profil d'origine."),

    # ── écoute ──
    T("ecoute", "micro", "JARVIS_MIC_DEVICE", None, "Micro", "Nom ou numéro du périphérique ; vide = le micro par défaut.", redemarrage=True),
    T("ecoute", "micro_source", "JARVIS_MIC_SOURCE", None, "Source PipeWire du micro",
      "Nœud lu par le micro de Jarvis (voix classique et Pipecat), ex. jarvis_aec_source (sans écho) ; vide = la source par défaut.",
      motif=r"^[A-Za-z0-9_.:-]+$", redemarrage=True),
    T("ecoute", "micro_requis", "JARVIS_MIC_REQUIRED", None, "Micro attendu", "Morceau du nom d'un micro qui doit être branché ; vide = n'importe lequel."),
    T("ecoute", "casque_bluetooth", "JARVIS_BT_HEADSET", None, "Casque Bluetooth",
      "Adresse du casque du mode casque (AA:BB:CC:DD:EE:FF) ; vide = le premier appareil audio appairé.",
      motif=r"^([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$", prive=True),
    B("ecoute", "chien_de_garde", "JARVIS_MIC_WATCHDOG", True, "Chien de garde du micro", "Rouvre le micro quand il ne livre plus rien."),
    F("ecoute", "micro_muet_s", "JARVIS_MIC_DEAD_S", 4.0, 1, 60, "Micro muet (s)", "Durée de silence numérique avant de juger le micro muet.", redemarrage=True),
    F("ecoute", "micro_bloque_s", "JARVIS_MIC_STALL_S", 5.0, 1, 60, "Micro bloqué (s)", "Durée sans aucun échantillon avant de juger le micro bloqué.", redemarrage=True),
    F("ecoute", "fin_silence_s", "JARVIS_END_SILENCE", 1.0, 0.2, 5, "Fin de phrase (s)", "Silence qui termine une phrase."),
    F("ecoute", "fin_silence_max_s", "JARVIS_END_SILENCE_MAX", 1.5, 0.2, 8, "Fin de phrase au plus (s)", "Silence maximal quand la voix s'est arrêtée en plein niveau."),
    F("ecoute", "fin_chute", "JARVIS_END_FALL", 0.5, 0, 1, "Chute de niveau", "Part du niveau de la voix sous laquelle on compte le silence.", redemarrage=True),
    B("ecoute", "fin_silero", "JARVIS_ENDPOINT_VAD", False, "Fin de phrase par Silero", "Le détecteur de voix Silero juge la fin de phrase, pas le volume seul."),
    F("ecoute", "fin_prob", "JARVIS_ENDPOINT_PROB", 0.8, 0, 1, "Seuil Silero",
      "Probabilité minimale pour « parole » (0,8 : Silero donne 0,75 sur un bruit blanc fort).", perimes=(0.5,)),
    F("ecoute", "fin_prob_reveil", "JARVIS_ENDPOINT_PROB_WAKE", 0.2, 0, 1, "Seuil Silero après le réveil", "Probabilité demandée juste après « Hey Jarvis »."),
    F("cerveau", "limite_reprise_s", "JARVIS_LIMITE_REPRISE_S", 1800.0, 0, 86400, "Reprise après la limite (s)", "Sans heure de remise à zéro connue, la demande gardée repart après ce temps ; 0 = pas de reprise."),
    F("securite", "accords_duree_s", "JARVIS_ACCORDS_TTL_S", 900.0, 30, 3600, "Durée d'une demande d'accord (s)", "Au-delà, une demande d'accord sans réponse expire, sur tous les canaux."),
    F("ecoute", "fin_plancher", "JARVIS_ENDPOINT_FLOOR", 0.4, 0, 1, "Plancher de fin de phrase", "Probabilité sous laquelle la fin de phrase est certaine.", redemarrage=True),
    F("ecoute", "suite_s", "JARVIS_FOLLOWUP_S", 20.0, 0, 300, "Fenêtre de suite (s)", "Après une réponse, Jarvis réécoute sans mot de réveil ; 0 = jamais.", redemarrage=True),
    B("ecoute", "suite_silero", "JARVIS_SUITE_VAD", True, "Suite par Silero", "La fenêtre de suite ne s'ouvre que sur une voix confirmée par Silero (sinon : le volume).", redemarrage=True),
    F("ecoute", "suite_prob", "JARVIS_SUITE_PROB", 0.6, 0, 1, "Seuil Silero de la suite", "Probabilité de voix demandée pour ouvrir la suite.", redemarrage=True),
    F("ecoute", "phrase_max_s", "JARVIS_CAPTURE_MAX_S", 60.0, 5, 300, "Phrase au plus (s)", "Durée maximale d'une phrase écoutée.", redemarrage=True),
    F("ecoute", "morceau_s", "JARVIS_STT_SEGMENT_S", 12.0, 0, 60, "Morceaux de transcription (s)", "Une phrase longue est transcrite par morceaux de cette durée ; 0 = d'un bloc.", redemarrage=True),
    F("ecoute", "peripheriques_s", "JARVIS_MIC_POLL_S", 5.0, 1, 60, "Relecture des micros (s)", "Les périphériques sont relus à cet intervalle ; « sans écho » revérifié à chaque changement.", redemarrage=True),
    F("ecoute", "appel_max_s", "JARVIS_CALL_MAX_S", 7200.0, 60, 21600, "Appel au plus (s)", "Un appel WhatsApp se referme de lui-même au bout de ce délai."),
    B("reveil", "double_verification", "JARVIS_WAKE_VERIFY", True, "Double vérification du réveil", "La phrase transcrite doit contenir « Jarvis », sinon le réveil est annulé sans bruit."),
    F("coupure", "grace_reprise_ms", "JARVIS_BARGE_RESUME_GRACE_MS", 800.0, 0, 5000, "Grâce après une reprise (ms)", "Pas de coupure dans ce délai après la reprise de la voix.", redemarrage=True),
    F("ecoute", "voix_min_rms", "JARVIS_SPEECH_MIN_RMS", 350.0, 0, 30000, "Niveau minimal d'une voix", "Volume (RMS) en dessous duquel ce n'est pas une voix."),
    F("ecoute", "pipecat_volume_min", "JARVIS_PIPECAT_VOLUME_MIN", 0.25, 0.0, 1.0, "Voix Pipecat : volume minimal",
      "Volume (0 à 1) à partir duquel la voix Pipecat entend quelqu'un parler ; à baisser si le micro capte faiblement."),
    F("ecoute", "pipecat_fin_silence_s", "JARVIS_PIPECAT_FIN_SILENCE_S", 0.5, 0.1, 3.0, "Voix Pipecat : silence de fin de parole (s)",
      "Silence après lequel la voix Pipecat juge qu'on a fini de parler ; trop court, une respiration coupe la phrase.", redemarrage=True),
    T("ecoute", "transcription_langue", "JARVIS_STT_LANGUAGE", "fr", "Langue de la transcription", "Code de langue envoyé à la transcription.", motif=r"^[a-z]{2,3}$"),
    T("ecoute", "transcription_modele", "JARVIS_STT_MODEL", "scribe_v1", "Modèle de transcription", "Modèle ElevenLabs Scribe."),
    B("ecoute", "journal_voix", "JARVIS_VOIX_LOG", True, "Journal de la voix", "voix.jsonl : chaque écoute (durée, verdict), sans le texte."),
    B("ecoute", "qui_parle", "JARVIS_SPEAKER_ID", False, "Reconnaître qui parle", "Empreinte vocale des membres du foyer."),
    C("ecoute", "qui_parle_moteur", "JARVIS_SPEAKER_BACKEND", "auto", ("auto", "onnx", "speechbrain", "resemblyzer"),
      "Moteur d'empreinte vocale", "auto = le premier disponible."),
    F("ecoute", "qui_parle_seuil", "JARVIS_SPEAKER_THRESHOLD", 0.5, 0, 1, "Seuil d'empreinte vocale", "Ressemblance minimale pour reconnaître quelqu'un."),
    F("ecoute", "qui_parle_marge", "JARVIS_SPEAKER_MARGIN", 0.05, 0, 0.5, "Marge entre deux voix", "Écart demandé avec la deuxième voix la plus proche.", redemarrage=True),
    F("ecoute", "qui_parle_min_s", "JARVIS_SPEAKER_MIN_S", 0.6, 0.1, 10, "Durée minimale (s)", "Phrase plus courte : personne n'est reconnu.", redemarrage=True),
    B("ecoute", "ignorer_inconnus", "JARVIS_SPEAKER_IGNORE_UNKNOWN", False, "Ignorer les voix inconnues", "Télé, visiteurs : une voix inconnue n'est pas écoutée."),
    B("ecoute", "dialogue_ia", "JARVIS_AI_DIALOGUE", True, "Dialogue avec une autre IA", "Mode où la voix d'une autre IA est une donnée, jamais un ordre."),
    F("ecoute", "dialogue_silence_s", "JARVIS_DIALOGUE_SILENCE_S", 2.0, 0.3, 10, "Dialogue : fin de phrase (s)", "Silence qui termine une phrase de l'autre IA."),
    F("ecoute", "dialogue_suite_s", "JARVIS_DIALOGUE_FOLLOWUP_S", 45.0, 0, 600, "Dialogue : fenêtre de suite (s)", "Réécoute après chaque réponse pendant un dialogue."),
    I("ecoute", "dialogue_min_mots", "JARVIS_DIALOGUE_MIN_WORDS", 3, 1, 50, "Dialogue : mots minimum", "Phrase plus courte : ignorée."),
    F("ecoute", "dialogue_repos_s", "JARVIS_DIALOGUE_IDLE_S", 150.0, 10, 3600, "Dialogue : fin par silence (s)", "Le dialogue s'arrête après ce silence."),
    F("ecoute", "dialogue_collab_s", "JARVIS_DIALOGUE_COLLAB_S", 1800.0, 60, 14400, "Dialogue : collaboration (s)", "Durée d'une collaboration avec une autre IA."),

    # ── coupure de parole ──
    B("coupure", "silero", "JARVIS_BARGE_VAD", False, "Coupure par Silero", "La voix est confirmée par Silero avant de couper Jarvis."),
    F("coupure", "silero_prob", "JARVIS_BARGE_VAD_PROB", 0.6, 0, 1, "Seuil Silero de coupure", "Probabilité minimale pour couper."),
    F("coupure", "tenue_ms", "JARVIS_BARGE_SUSTAIN_MS", 400.0, 0, 5000, "Voix tenue (ms)", "Durée de voix continue qui coupe Jarvis."),
    F("coupure", "ratio_echo", "JARVIS_BARGE_ECHO_RATIO", 2.0, 0.5, 20, "Rapport à l'écho", "La voix doit dépasser l'écho de Jarvis de ce facteur."),
    F("coupure", "grace_ms", "JARVIS_BARGE_GRACE_MS", 800.0, 0, 5000, "Grâce au départ (ms)", "Pas de coupure juste après le début de sa phrase."),
    F("coupure", "plancher", "JARVIS_BARGE_FLOOR", 1.4, 0, 20, "Plancher de coupure", "Niveau minimal au-dessus du bruit de fond."),
    F("coupure", "correlation", "JARVIS_BARGE_CORR", 0.70, 0, 1, "Corrélation avec sa voix", "Au-delà, c'est l'écho de Jarvis, pas une voix."),
    F("coupure", "fin_silence_s", "JARVIS_BARGE_END_SILENCE", 0.55, 0.1, 5, "Fin de phrase après coupure (s)", "Silence qui termine la phrase qui l'a coupé."),
    F("coupure", "tenue_s", "JARVIS_BARGE_HOLD_S", 0.50, 0, 5, "Maintien (s)", "Durée de voix qui confirme la coupure."),
    F("coupure", "tenue_grace_s", "JARVIS_BARGE_HOLD_GRACE_S", 0.12, 0, 2, "Maintien : trou toléré (s)", "Petite pause tolérée pendant le maintien."),
    F("coupure", "volume", "JARVIS_BARGE_RMS", 1e9, 0, 1e9, "Coupure au volume",
      "Volume qui coupe Jarvis ; 1e9 = désactivée (l'écho résiduel la déclenchait).", redemarrage=True),

    # ── mot de réveil ──
    B("reveil", "actif", "JARVIS_WAKE", True, "Mot de réveil", "« Hey Jarvis » écouté en local ; désactivé = clic sur l'orbe seulement.", redemarrage=True),
    F("reveil", "seuil", "JARVIS_WAKE_THRESHOLD", 0.5, 0.05, 0.99, "Seuil du réveil", "Score openWakeWord qui réveille Jarvis.", redemarrage=True),
    F("reveil", "seuil_coupure", "JARVIS_BARGE_THRESHOLD", None, 0.05, 0.99, "Seuil « Jarvis » pendant qu'il parle",
      "Vide = le seuil normal avec le micro sans écho, +0,10 sinon.", redemarrage=True),
    F("reveil", "sourd_apres_nom_s", "JARVIS_NAME_DEAF_S", 1.5, 0, 10, "Sourd après son nom (s)", "Après une phrase où il dit « Jarvis », le réveil reste sourd."),

    # ── cerveau ──
    C("cerveau", "moteur", "JARVIS_MOTEUR", "claude", ("claude", "claude-api", "grok", "mistral", "gpt", "local", "opencode", "codex", "omarchy"),
      "Moteur principal", "claude = compte Claude.ai ; claude-api = clé d'API ; mistral = compte Mistral ; local = Ollama ; omarchy = l'agent par défaut d'Omarchy."),
    L("cerveau", "chaine", "JARVIS_CHAINE", "Chaîne de moteurs", "Ordre de bascule (claude-api, claude, grok, mistral, gpt, local…) ; vide = principal, Grok s'il a une clé, Claude."),
    B("cerveau", "bascule", "JARVIS_BASCULE", True, "Bascule entre moteurs", "Un moteur en panne passe la main au suivant."),
    F("cerveau", "bascule_pause_s", "JARVIS_BASCULE_PAUSE", 900.0, 30, 86400, "Pause d'un moteur en panne (s)", "Durée avant de réessayer un moteur tombé."),
    F("cerveau", "moteur_delai_s", "JARVIS_MOTEUR_DELAI", 60.0, 1, 3600, "Délai d'un moteur (s)", "Attente maximale d'une réponse d'un moteur en ligne de commande."),
    B("cerveau", "local_seulement", "JARVIS_LOCAL_SEULEMENT", False, "Local seulement", "Aucune demande ne sort du poste : seul le cerveau local (Ollama) répond, même en panne."),
    B("cerveau", "routage", "JARVIS_ROUTAGE_MOTEUR", False, "Routage par demande", "La pure conversation va au moteur local, le reste à Claude."),
    C("cerveau", "moteur_local", "JARVIS_MOTEUR_LOCAL", "opencode", ("opencode", "local", "mistral", "grok", "codex"), "Moteur local", "Moteur de la pure conversation (routage)."),
    T("cerveau", "modele", "JARVIS_AGENT_MODEL", "claude-opus-5-5", "Modèle de Claude", "Modèle du cerveau principal."),
    T("cerveau", "modele_rapide", "JARVIS_AGENT_FAST_MODEL", "claude-sonnet-5-5", "Modèle rapide", "Modèle des demandes simples.", redemarrage=True),
    C("cerveau", "effort", "JARVIS_AGENT_EFFORT", "low", ("low", "medium", "high", "xhigh", "max"), "Effort de réflexion", "low : réponses vocales rapides."),
    B("cerveau", "routage_modeles", "JARVIS_AGENT_ROUTING", True, "Modèle selon la demande", "Le modèle rapide pour les demandes simples."),
    F("cerveau", "oubli_s", "JARVIS_AGENT_IDLE_RESET", 1800.0, 60, 86400, "Nouvelle conversation après (s)", "Silence après lequel la conversation repart de zéro."),
    F("cerveau", "delai_tour_s", "JARVIS_AGENT_TURN_TIMEOUT", 240.0, 10, 3600, "Durée maximale d'un tour (s)", "Au-delà, le tour est abandonné."),
    B("cerveau", "lire_fichiers", "JARVIS_AGENT_READ_FILES", False, "Lecture libre des fichiers", "Donne au cerveau Read, Glob et Grep sur tout le disque.", verrou=True),
    B("cerveau", "agents_outils", "JARVIS_AGENTS_OUTILS", True, "Outils pour les autres moteurs", "Grok, opencode et Codex reçoivent les outils de Jarvis."),
    B("cerveau", "experts", "JARVIS_EXPERTS", False, "Experts (sous-agents)", "Jarvis peut confier une tâche à ses experts (agents/experts).", redemarrage=True),
    B("cerveau", "experts_fond", "JARVIS_EXPERTS_FOND", False, "Experts en fond seulement", "Les experts travaillent dans les missions et les automatisations, jamais pendant la conversation."),
    B("cerveau", "rappel_memoire", "JARVIS_MEMOIRE_RAPPEL", False, "Souvenirs joints à la demande", "Les souvenirs utiles joints à chaque demande (et à la tâche d'un expert, dans sa portée), hors de la consigne système."),
    B("cerveau", "recherche_outils", "JARVIS_TOOL_SEARCH", True, "Outils chargés par étages", "Le socle toujours là, le reste chargé à la demande."),
    B("cerveau", "outils_par_modules", "JARVIS_MCP_MODULES", True, "Serveurs MCP par module", "Un serveur par module au lieu d'un seul."),
    B("cerveau", "competence", "JARVIS_COMPETENCE", True, "Compétence « jarvis »", "Le mode d'emploi de Jarvis publié pour les autres agents."),
    B("cerveau", "destinations_fermer", "JARVIS_DESTINATIONS_FERMER", True, "Fermer les destinations au repos", "Les sessions par destination se ferment après une pause."),
    F("cerveau", "destinations_pause_s", "JARVIS_DESTINATIONS_PAUSE_S", 600.0, 60, 86400, "Pause des destinations (s)", "Repos avant de fermer une session de destination."),
    I("cerveau", "destinations_tours", "JARVIS_DESTINATIONS_TOURS", 4, 2, 100, "Tours avant résumé", "Tours d'une destination avant de la compacter."),
    F("cerveau", "destinations_compact_s", "JARVIS_DESTINATIONS_COMPACT_S", 120.0, 5, 3600, "Délai de compaction (s)", "Attente maximale d'une compaction."),
    T("cerveau", "grok_modele", "JARVIS_GROK_MODEL", "grok-4.7", "Modèle de Grok", "Modèle xAI."),
    I("cerveau", "grok_tours", "JARVIS_GROK_TOURS", 6, 1, 50, "Tours d'outils de Grok", "Appels d'outils enchaînés au plus (Grok, Mistral, local)."),
    T("cerveau", "mistral_modele", "JARVIS_MISTRAL_MODEL", "mistral-medium-latest", "Modèle de Mistral",
      "Modèle du compte Mistral (mistral-large-latest, mistral-medium-latest, mistral-small-latest…)."),
    T("cerveau", "openai_modele", "JARVIS_OPENAI_MODEL", "", "Modèle de GPT",
      "Modèle OpenAI du moteur gpt (nom exact de platform.openai.com) ; vide = gpt indisponible."),
    T("cerveau", "local_modele", "JARVIS_LOCAL_MODEL", "qwen3.5:4b", "Modèle local", "Modèle Ollama du cerveau local (ollama list)."),
    B("cerveau", "local_outils", "JARVIS_LOCAL_OUTILS", False, "Outils pour le modèle local",
      "Donne les outils de Jarvis au modèle local ; coupé : il converse seulement (plus rapide sur le processeur)."),
    F("cerveau", "local_delai_s", "JARVIS_LOCAL_DELAI", 180.0, 5, 3600, "Délai du modèle local (s)", "Attente maximale d'une réponse d'Ollama."),
    T("cerveau", "codex_modele", "JARVIS_CODEX_MODEL", None, "Modèle de Codex", "Vide = le modèle par défaut de Codex."),
    T("cerveau", "codex_programme", "JARVIS_CODEX_BIN", None, "Programme Codex", "Chemin du binaire ; vide = celui du PATH."),
    T("cerveau", "opencode_modele", "JARVIS_OPENCODE_MODEL", None, "Modèle d'opencode", "Vide = le modèle par défaut d'opencode."),
    T("cerveau", "opencode_programme", "JARVIS_OPENCODE_BIN", None, "Programme opencode", "Chemin du binaire ; vide = celui du PATH."),
    I("cerveau", "budget_claude_jour", "JARVIS_CLAUDE_DAILY_BUDGET", 20_000_000, 0, 10**10, "Budget Claude par jour (tokens)", "Repère de la jauge de consommation."),
    B("cerveau", "cache_1h", "JARVIS_AGENT_CACHE_1H", True, "Cache des prompts d'1 h", "Pour des tours espacés : écriture plus chère (2 × au lieu de 1,25 ×), mais la consigne reste en cache entre deux demandes."),
    T("cerveau", "advisor_modele", "JARVIS_AGENT_ADVISOR", None, "Modèle conseiller (advisor)", "Le cerveau peut le consulter sur les décisions difficiles ; chaque avis est facturé au tarif de ce modèle. Vide = pas de conseiller."),
    F("cerveau", "credit_api_usd", "JARVIS_API_CREDIT_USD", None, 0, 1_000_000, "Crédit API offert (USD)", "Montant offert par Anthropic ; vide = le compteur montre seulement la dépense."),
    F("cerveau", "taux_usd_eur", "JARVIS_USD_EUR", None, 0, 100, "Taux USD → EUR du compteur", "Pour afficher le crédit en euros ; vide = en dollars."),
    T("cerveau", "anthropic_modele", "JARVIS_ANTHROPIC_MODEL", "claude-sonnet-5", "Modèle Anthropic (ancien chemin)", "Modèle du fournisseur direct, hors agent."),
    T("cerveau", "openrouter_modele", "JARVIS_OPENROUTER_MODEL", "", "Modèle OpenRouter", "Modèle du repli OpenRouter (vide : pas d'OpenRouter, repli Anthropic ; jamais de modèle chinois)."),
    T("cerveau", "openrouter_url", "JARVIS_OPENROUTER_BASE", "https://openrouter.ai/api/v1", "Adresse OpenRouter", "Point d'entrée de l'API.", motif=_URL),
    T("cerveau", "llm_local_url", "JARVIS_REMOTE_LLM_URL", None, "Modèle local (Ollama)", "Adresse du serveur Ollama ; vide = aucun.", motif=_URL),

    # ── mémoire ──
    B("memoire", "fil", "JARVIS_FIL", True, "Fil de conversation", "Chaque tour gardé sur disque et repris après un redémarrage."),
    B("memoire", "fil_capture", "JARVIS_FIL_CAPTURE", True, "Décisions captées", "Les décisions repérées dans un tour sont retenues d'office."),
    B("memoire", "traces", "JARVIS_TRACES", False, "Identifiant de tour dans les journaux",
      "Le fil, la consommation et la latence notent le même identifiant : les mesures (jarvis mesures) se relient sans deviner."),
    T("memoire", "fil_modele", "JARVIS_FIL_MODEL", None, "Modèle des résumés", "Vide = le modèle rapide."),
    I("memoire", "fil_reprise_heures", "JARVIS_FIL_REPRISE_HEURES", 24, 1, 720, "Reprise : heures", "Âge maximal des tours repris au démarrage."),
    I("memoire", "fil_reprise_tours", "JARVIS_FIL_REPRISE_TOURS", 30, 0, 500, "Reprise : tours", "Nombre de tours repris au démarrage."),
    I("memoire", "fil_conservation_jours", "JARVIS_FIL_RETENTION_DAYS", 90, 1, 3650, "Conservation (jours)", "Au-delà, le journal du fil est effacé."),
    I("memoire", "fil_session_s", "JARVIS_FIL_SESSION_IDLE", 1800, 60, 86400, "Fin de session (s)", "Silence qui ferme et résume une session."),
    T("memoire", "obsidian", "JARVIS_OBSIDIAN_VAULT", None, "Coffre Obsidian", "Dossier du coffre ; vide = trouvé tout seul."),
    B("memoire", "missions_index", "JARVIS_MISSIONS_INDEX", True, "Missions dans la mémoire", "Le compte rendu d'une mission est rangé dans le palais."),
    # ── connaissances (les vecteurs des documents ; rien à voir avec le modèle de discussion local du cerveau) ──
    B("connaissances", "actif", "JARVIS_CONNAISSANCES", False, "Bases de connaissances (outils de Jarvis)",
      "Jarvis cherche dans vos documents, avec leurs sources, et en ajoute avec votre accord. Coupé par défaut."),
    T("connaissances", "ollama_url", "JARVIS_OLLAMA_URL", "http://127.0.0.1:11434", "Ollama pour les vecteurs",
      "Adresse du serveur Ollama de ce PC qui calcule les vecteurs des documents (pas le cerveau).", motif=_URL),
    T("connaissances", "modele", "JARVIS_CONNAISSANCES_MODELE", "bge-m3", "Modèle des vecteurs (principal)",
      "Modèle d'Ollama qui transforme chaque passage en vecteur pour la recherche par le sens."),
    T("connaissances", "secours", "JARVIS_CONNAISSANCES_SECOURS", "embeddinggemma", "Modèle des vecteurs (secours)",
      "Modèle d'Ollama pris quand le principal manque ou ne répond pas."),
    C("connaissances", "ordre", "JARVIS_CONNAISSANCES_ORDRE", "principal-secours-mistral",
      ("principal-secours-mistral", "principal-secours", "principal-mistral-secours", "mistral-principal-secours"),
      "Ordre des secours des vecteurs",
      "Principal puis secours (Ollama, sur ce PC), puis mistral-embed (en ligne) si la clé Mistral est au trousseau."),

    # ── famille ──
    B("famille", "programme_scolaire", "JARVIS_PROGRAMME_SCOLAIRE", False, "Programme scolaire de l'année",
      "L'outil des révisions peut rendre le programme officiel de la classe de l'enfant (période en cours, attendus, "
      "notions à revoir) ; coupé par défaut.", redemarrage=True),
    T("famille", "ecole_dossier", "JARVIS_ECOLE_DIR", None, "Dossier des programmes scolaires",
      "Où lire <niveau>/programme.json ; vide = ~/jarvis-data/ecole."),

    # ── veilleur ──
    B("veilleur", "actif", "JARVIS_PROACTIVE", True, "Veilleur", "Jarvis prévient sans qu'on lui demande (réseau, Plex, retour).", redemarrage=True),
    F("veilleur", "absence_min", "JARVIS_AWAY_MIN", 20.0, 1, 1440, "Absence (min)", "Après ce temps loin du PC, Jarvis accueille au retour.", redemarrage=True),
    B("veilleur", "automatisations", "JARVIS_AUTOMATISATIONS", False, "Automatisations",
      "Tâches planifiées dans le Core (cron, intervalle, date, évènement) et leur outil ; coupé par défaut.", redemarrage=True),
    F("veilleur", "routines_attente_s", "JARVIS_ROUTINES_ATTENTE_S", 900.0, 0, 7200, "Attente d'une routine (s)", "Une routine qui tombe pendant une présentation ou un appel attend au plus ce temps, puis elle est reportée."),
    C("veilleur", "brief_auto", "JARVIS_BRIEF_AUTO", "proposer", ("proposer", "lancer", "non"), "Brief du matin et du soir",
      "proposer, lancer d'office, ou non."),
    T("veilleur", "rapport_soir", "JARVIS_RAPPORT_SOIR", "20:00", "Heure du rapport du soir", "HH:MM ; 0 = pas de rapport.", motif=_HEURE),
    B("veilleur", "rapport_telephone", "JARVIS_RAPPORT_TELEPHONE", False, "Rapport sur le téléphone", "Le rapport du soir part aussi sur le téléphone."),
    B("veilleur", "amelioration_hebdo", "JARVIS_IMPROVE_HEBDO", True, "Analyse hebdomadaire", "Le lundi, l'analyse de 304NotModified."),
    C("veilleur", "alertes_telephone", "JARVIS_NTFY_ALERTES", "toujours", ("toujours", "absent"), "Alertes sur le téléphone",
      "toujours, ou seulement en votre absence."),
    F("veilleur", "alerte_temperature", "JARVIS_ALERTE_TEMP", 90.0, 40, 110, "Alerte température (°C)", "Processeur au-delà : alerte."),
    F("veilleur", "alerte_disque", "JARVIS_ALERTE_DISQUE", 90.0, 50, 100, "Alerte disque (%)", "Disque plus plein : alerte."),
    F("veilleur", "alerte_memoire", "JARVIS_ALERTE_MEMOIRE", 5.0, 0, 50, "Alerte mémoire libre (%)", "Mémoire libre en dessous : alerte."),
    B("veilleur", "ressources", "JARVIS_VEILLE_RESSOURCES", True, "Prévenir de ce qui tourne pour rien", "Quand on ne travaille pas : conteneurs et serveurs de projets fermés, programmes gourmands. Rien n'est arrêté sans ton accord."),
    F("veilleur", "ressources_attente_min", "JARVIS_VEILLE_RESSOURCES_MIN", 20.0, 5, 1440, "Ressources : attente (min)", "Depuis combien de temps ça tourne, et depuis combien de temps le PC est inactif, avant de prévenir."),
    F("veilleur", "ressources_rappel_h", "JARVIS_VEILLE_RESSOURCES_RAPPEL_H", 6.0, 1, 168, "Ressources : rappel (h)", "Sans réponse, la même liste n'est redite qu'après ce délai."),
    F("veilleur", "ressources_cpu", "JARVIS_VEILLE_RESSOURCES_CPU", 50.0, 10, 800, "Ressources : seuil du processeur (%)", "Un programme au-dessus (100 % = un cœur) est signalé, jamais arrêté."),
    L("veilleur", "services_surveilles", "JARVIS_SERVICES_SURVEILLES", "Services surveillés", "Services utilisateur ; vide = ceux de Jarvis."),
    L("veilleur", "services_systeme", "JARVIS_SERVICES_SYSTEME", "Services système surveillés", "Vide = tailscaled, sshd."),
    L("veilleur", "services_diagnostic", "JARVIS_DIAGNOSTIC_SERVICES", "Services du diagnostic", "Journaux relus par le diagnostic ; vide = ceux de Jarvis."),
    F("veilleur", "evenements_repos_s", "JARVIS_EVENEMENTS_REPOS", 300.0, 0, 86400, "Même évènement : repos (s)", "Un évènement identique n'est redit qu'après ce délai."),
    B("veilleur", "rituels", "JARVIS_RITUELS", True, "Rituels des personas", "Les personas proposent leurs rendez-vous à l'heure dite."),
    B("veilleur", "actus_reseaux", "JARVIS_ACTUS_RESEAUX", True, "Réseaux dans les actualités", "Facebook et LinkedIn dans le brief."),
    L("veilleur", "actus_sujets", "JARVIS_ACTUS_SUJETS", "Sujets tech du brief", "Six au plus ; vide = mcp, agents IA, claude…"),
    B("veilleur", "monde", "JARVIS_MONDE", True, "Le monde extérieur", "Séismes, catastrophes, feux, avions : outil et panneau du brief."),

    # ── maison ──
    T("maison", "home_assistant_url", "JARVIS_HASS_URL", "http://127.0.0.1:8123", "Home Assistant", "Adresse du serveur.", motif=_URL, prive=True),
    T("maison", "plex_url", "JARVIS_PLEX_URL", None, "Plex", "Adresse du serveur Plex ; vide = pas de Plex.", motif=_URL, prive=True),
    T("maison", "plex_client", "JARVIS_PLEX_CLIENT_ID", "jarvis-os", "Identifiant client Plex", "Nom sous lequel Jarvis se présente à Plex."),
    T("maison", "tele_salon", "JARVIS_SALON_ADB_ENTITY", None, "Télé du salon", "Entité Home Assistant de la télé Android ; vide = celle d'origine.", prive=True),
    T("maison", "freebox_url", "JARVIS_FREEBOX_URL", "http://mafreebox.freebox.fr", "Freebox", "Adresse de la Freebox.", motif=_URL, redemarrage=True),
    T("maison", "freebox_jetons", "JARVIS_FREEBOX_TOKEN_FILE", None, "Jeton Freebox (fichier)", "Fichier de l'intégration Home Assistant ; vide = celui d'origine.", redemarrage=True),
    T("maison", "position", "JARVIS_MAISON", None, "Position de la maison", "« lat,lon » ; vide = monde.json, jamais l'adresse IP.",
      motif=r"^-?\d{1,2}(\.\d+)?,\s*-?\d{1,3}(\.\d+)?$", prive=True),
    I("maison", "tablette_max_min", "JARVIS_TABLETTE_MAX_MIN", 300, 10, 1440, "Temps d'écran des iPads (min)", "Au-delà dans la journée : une notification."),

    # ── appareils ──
    T("appareils", "satellite_url", "JARVIS_SATELLITE_URL", None, "Satellite du salon", "Adresse de l'API du Pi ; vide = trouvé sur le réseau.", motif=_URL, prive=True),
    T("appareils", "salon_oreille_url", "JARVIS_SALON_SPEAKER_URL", None, "Haut-parleur du salon", "Adresse du haut-parleur du Pi.", motif=_URL, prive=True),
    T("appareils", "salon_camera_url", "JARVIS_SALON_CAM_URL", None, "Caméra du salon", "Flux MJPEG du Pi.", motif=_URL, prive=True),
    C("appareils", "camera_source", "JARVIS_CAMERA_SOURCE", "auto", ("auto", "local", "satellite"), "Caméra utilisée",
      "local = webcam du PC, satellite = le Pi, auto = le PC sinon le Pi."),
    T("appareils", "camera", "JARVIS_CAMERA_DEVICE", "/dev/video0", "Webcam du PC", "Périphérique vidéo."),
    C("appareils", "visages", "JARVIS_FACE_BACKEND", None, ("auto", "opencv", "mediapipe"), "Détection des visages",
      "Vide = opencv pour les outils, auto ailleurs.", redemarrage=True),
    B("appareils", "telephone", "JARVIS_TELEPHONE", True, "Jarvis sur le téléphone", "Page de conversation par le réseau privé."),
    L("appareils", "telephone_appareils", "JARVIS_TELEPHONE_APPAREILS", "Téléphones admis", "Noms Tailscale ; vide = iphone-samir.", prive=True),
    T("appareils", "telephone_url", "JARVIS_TELEPHONE_URL", None, "Adresse du téléphone", "Vide = calculée depuis le réseau privé.", motif=_URL, prive=True),
    B("appareils", "tablette", "JARVIS_TABLETTE", True, "Tablette murale", "Page de la tablette murale (https, appairage par code) et tunnel de Home Assistant.", redemarrage=True),
    I("appareils", "tablette_port", "JARVIS_TABLETTE_PORT", 8774, 1024, 65535, "Tablette : port", "Port https de la page de la tablette.", redemarrage=True),
    I("appareils", "tablette_port_ha", "JARVIS_TABLETTE_PORT_HA", 8775, 0, 65535, "Tablette : port de Home Assistant", "Tunnel https vers Home Assistant pour la tablette ; 0 = pas de tunnel.", redemarrage=True),
    T("appareils", "tablette_hote", "JARVIS_TABLETTE_HOTE", "0.0.0.0", "Tablette : adresse d'écoute", "0.0.0.0 = tout le réseau local (la tablette doit être appairée).", redemarrage=True),

    # ── messages ──
    B("messages", "whatsapp_accords", "JARVIS_WA_APPROVALS", True, "Accords par WhatsApp", "Les demandes d'accord passent par WhatsApp quand vous êtes loin."),
    T("messages", "gmail", "JARVIS_GMAIL_USER", None, "Compte Gmail", "Adresse du compte lu par Jarvis.", prive=True),
    T("messages", "ntfy_url", "JARVIS_NTFY_URL", None, "Serveur ntfy", "Notifications sur le téléphone ; vide = pas de ntfy.", motif=_URL, prive=True),
    B("messages", "ntfy_volets", "JARVIS_NTFY_VOLETS", True, "Volets ntfy", "Alertes et messages de Jarvis dans des fils séparés."),
    B("messages", "telegram", "JARVIS_TELEGRAM", True, "Bot Telegram", "Actif dès que son jeton et votre chat id sont posés ; il ne répond qu'à vous."),
    T("messages", "telegram_proprietaire", "JARVIS_TELEGRAM_PROPRIETAIRE", None, "Telegram : votre chat id",
      "Le seul compte auquel le bot répond (un nombre) ; vide = bot éteint.", motif=r"^\d{1,20}$", prive=True),
    B("messages", "discord", "JARVIS_DISCORD", True, "Bot Discord", "Actif dès que son jeton et votre identifiant sont posés ; messages privés seulement."),
    T("messages", "discord_proprietaire", "JARVIS_DISCORD_PROPRIETAIRE", None, "Discord : votre identifiant",
      "Le seul compte auquel le bot répond (mode développeur → copier l'identifiant) ; vide = bot éteint.", motif=r"^\d{15,22}$", prive=True),
    B("messages", "messageries_accords", "JARVIS_MESSAGERIES_ACCORDS", True, "Accords par Telegram et Discord",
      "Boutons Oui / Non sous une demande d'accord ; jamais pour une action critique."),

    # ── projets ──
    T("projets", "racine", "JARVIS_PROJECTS_ROOT", None, "Dossier des projets", "Vide = ~/Projects.", redemarrage=True),
    T("projets", "github", "JARVIS_GITHUB_OWNER", None, "Compte GitHub", "Propriétaire des dépôts de confiance ; vide = foyer.json.", redemarrage=True, prive=True),
    B("projets", "serveurs_dev", "JARVIS_DEVSERVERS", True, "Serveurs de dev", "Un seul serveur de dev par projet, réutilisé."),
    C("projets", "atelier_liberer", "JARVIS_ATELIER_LIBERER", "demander", ("demander", "signaler", "non"),
      "Atelier : place avant un lancement", "demander = il annonce ce qui traîne et l'arrête sur votre oui ; "
      "signaler = il le dit seulement ; non = il ne regarde pas."),
    L("projets", "atelier_proteges", "JARVIS_ATELIER_PROTEGES", "Atelier : jamais proposés à l'arrêt",
      "Projets ou piles Docker que Jarvis ne propose jamais d'arrêter."),
    C("projets", "atelier_pile", "JARVIS_ATELIER_PILE", "legere", ("legere", "complete"), "Atelier : pile Docker",
      "legere = les services sans profil de la fiche du projet ; complete = avec tous ses extras (Langfuse…)."),
    I("projets", "atelier_disque_alerte_go", "JARVIS_ATELIER_DISQUE_GO", 15, 0, 500, "Atelier : alerte disque (Go)",
      "Sous ce seuil de place libre, Jarvis le signale au lancement. 0 = jamais."),
    F("projets", "dev_delai_s", "JARVIS_DEV_EXEC_TIMEOUT", 900.0, 10, 7200, "Commande de dev : délai (s)", "Durée maximale d'une commande sans mot de passe.", redemarrage=True),
    I("projets", "missions_max", "JARVIS_MISSIONS_MAX", 2, 1, 10, "Missions en même temps", "Missions de fond menées ensemble."),
    I("projets", "missions_tours", "JARVIS_MISSIONS_MAX_TURNS", 30, 1, 500, "Tours d'une mission", "Tours d'agent au plus."),
    F("projets", "missions_attente_s", "JARVIS_MISSIONS_DELAI_S", 20.0, 0, 3600, "Attente avant une mission (s)", "Délai avant le départ d'une mission."),
    F("projets", "missions_duree_s", "JARVIS_MISSIONS_TIMEOUT", 3600.0, 60, 86400, "Durée d'une mission (s)", "Au-delà, la mission est arrêtée."),
    T("projets", "missions_modele", "JARVIS_MISSIONS_MODEL", None, "Modèle des missions", "Vide = le modèle de Claude."),
    C("projets", "missions_effort", "JARVIS_MISSIONS_EFFORT", "medium", ("low", "medium", "high", "xhigh", "max"), "Effort des missions", "Réflexion d'une mission."),
    F("projets", "missions_budget_usd", "JARVIS_MISSIONS_BUDGET_USD", None, 0, 1000, "Budget d'une mission ($)", "Vide = sans plafond."),
    F("projets", "atelier_duree_s", "JARVIS_STUDIO_TIMEOUT", 3600.0, 60, 86400, "Atelier : durée (s)", "Durée maximale d'un travail de l'atelier.", redemarrage=True),
    F("projets", "atelier_premier_signe_s", "JARVIS_STUDIO_FIRST_OUTPUT_S", 120.0, 10, 3600, "Atelier : premier signe (s)", "Sans sortie dans ce délai, le travail est jugé bloqué.", redemarrage=True),
    F("projets", "atelier_pause_limite_s", "JARVIS_STUDIO_LIMIT_PAUSE_S", 1200.0, 60, 86400, "Atelier : pause sur limite (s)", "Pause quand la limite d'usage est atteinte.", redemarrage=True),
    C("projets", "atelier_codeur", "JARVIS_STUDIO_CODEUR", "auto", ("auto", "claude", "grok"), "Atelier : codeur", "auto = Grok si Claude Code est en limite ou clé refusée ; sinon Claude Code.", redemarrage=True),
    T("projets", "musique_lancement", "JARVIS_STUDIO_MUSIC", None, "Musique de lancement (fichier)", "Vide = récupérée une fois."),
    T("projets", "musique_lancement_recherche", "JARVIS_STUDIO_MUSIC_QUERY", "Iron Man 2 soundtrack AC/DC Shoot to Thrill",
      "Musique de lancement (recherche)", "Recherche YouTube de la piste.", redemarrage=True),
    T("projets", "musique_travail", "JARVIS_STUDIO_WORK_MUSIC", None, "Musique de travail (fichier)", "Vide = récupérée une fois."),
    T("projets", "musique_travail_recherche", "JARVIS_STUDIO_WORK_MUSIC_QUERY", "Iron Man soundtrack Ramin Djawadi instrumental",
      "Musique de travail (recherche)", "Recherche YouTube de la piste.", redemarrage=True),
    I("projets", "musique_volume", "JARVIS_STUDIO_MUSIC_VOLUME", 75, 0, 130, "Volume de la musique", "Volume mpv de la bande-son."),
    F("projets", "orchestrateur_controle_s", "JARVIS_ORCHESTRATEUR_CONTROLE_S", 1500.0, 60, 14400, "Orchestrateur : contrôle (s)",
      "Tests et build d'un lot, au plus.", redemarrage=True),
    T("projets", "cursor_url", "JARVIS_CURSOR_API_BASE", None, "API Cursor", "Vide = l'adresse officielle.", motif=_URL),
    T("projets", "cursor_depot", "JARVIS_CURSOR_REPO_URL", None, "Dépôt des agents Cursor", "Vide = le dépôt du projet."),
    T("projets", "cursor_branche", "JARVIS_CURSOR_STARTING_REF", None, "Branche de départ Cursor", "Vide = main."),
    T("projets", "artefacts_modele", "JARVIS_ARTIFACT_MODEL", None, "Modèle des artefacts", "Vide = le modèle de Claude."),
    T("projets", "artefacts_modele_question", "JARVIS_ARTIFACT_ASK_MODEL", None, "Modèle des questions d'artefact", "Vide = le modèle rapide."),
    I("projets", "artefacts_questions_heure", "JARVIS_ARTIFACT_ASK_PER_HOUR", 30, 0, 1000, "Questions d'artefact par heure", "Plafond des appels d'une page.", redemarrage=True),
    I("projets", "video_images", "JARVIS_WATCH_IMAGES", 24, 1, 200, "Vidéo : images", "Images extraites d'une vidéo regardée.", redemarrage=True),
    F("projets", "video_delai_s", "JARVIS_WATCH_TIMEOUT", 1200.0, 30, 14400, "Vidéo : délai (s)", "Durée maximale pour regarder une vidéo.", redemarrage=True),

    # ── serveurs ──
    T("serveurs", "vps_hote", "JARVIS_VPS_SSH_HOST", None, "VPS : hôte", "Adresse SSH du VPS ; vide = pas de VPS.", prive=True),
    T("serveurs", "vps_utilisateur", "JARVIS_VPS_SSH_USER", None, "VPS : utilisateur", "Utilisateur SSH.", prive=True),
    T("serveurs", "vps_cle", "JARVIS_VPS_SSH_KEY", None, "VPS : clé SSH", "Chemin de la clé privée (la clé elle-même reste dans son fichier)."),
    I("serveurs", "vps_port", "JARVIS_VPS_SSH_PORT", 22, 1, 65535, "VPS : port SSH", "Port du serveur SSH."),
    T("serveurs", "vps_ichivol", "JARVIS_VPS_ICHIVOL_DIR", "/opt/ichivol", "VPS : dossier IchiVol", "Dossier d'IchiVol sur le VPS."),
    T("serveurs", "pi_hote", "JARVIS_PI_SSH_HOST", None, "Pi : hôte", "Adresse SSH du Pi du salon (posée par l'outil pi).", prive=True),
    T("serveurs", "pi_utilisateur", "JARVIS_PI_SSH_USER", None, "Pi : utilisateur", "Utilisateur SSH du Pi.", prive=True),
    T("serveurs", "pi_cle", "JARVIS_PI_SSH_KEY", None, "Pi : clé SSH", "Chemin de la clé privée."),
    T("serveurs", "ilo_url", "JARVIS_ILO_URL", None, "iLO du ProLiant", "Adresse de l'iLO ; vide = pas de serveur.", motif=_URL, prive=True),
    T("serveurs", "ilo_utilisateur", "JARVIS_ILO_USER", None, "iLO : utilisateur", "Compte de l'iLO.", prive=True),
    T("serveurs", "hostinger_vm", "JARVIS_HOSTINGER_VM_ID", None, "Hostinger : machine", "Identifiant de la VM ; vide = la première."),
    T("serveurs", "s304_api", "JARVIS_304_API_URL", None, "304 : API interne", "Adresse de l'API d'analyse (réseau du VPS).", motif=_URL, prive=True),
    T("serveurs", "s304_url", "JARVIS_304_URL", None, "304 : site public", "Adresse publique de 304NotModified.", motif=_URL),
    T("serveurs", "s304_hote", "JARVIS_304_HOST", "304notfound.com", "304 : domaine", "Domaine compté dans les journaux d'accès."),
    T("serveurs", "s304_routeur", "JARVIS_304_ROUTEUR", "nm304", "304 : routeur Traefik", "Préfixe des routeurs du projet."),
    I("serveurs", "s304_jours", "JARVIS_304_JOURS", 7, 1, 90, "304 : jours analysés", "Fenêtre de l'analyse hebdomadaire."),
    L("serveurs", "s304_chemins_publics", "JARVIS_304_PUBLIC_PATHS", "304 : pages publiques", "Chemins lus sans jeton."),
    T("serveurs", "journal_acces", "JARVIS_ACCESS_LOG", "/opt/goaccess/logs/access.json", "Journal d'accès du VPS", "Fichier GoAccess lu sur le VPS."),

    # ── interface (scène du HUD, 17/11) ──
    C("interface", "moteur", "JARVIS_UI_MOTEUR", "webkit", ("webkit", "chromium"), "Moteur d'affichage",
      "webkit = la surcouche d'origine ; chromium = prototype (11/12), rendu plus stable. L'interface redémarre seule au changement."),
    C("interface", "orbe", "JARVIS_ORBE", "nouvelle", ("nouvelle", "ancienne"), "Orbe de Jarvis",
      "nouvelle : l'orbe en houle de la maquette de veille (21/12) ; ancienne : l'orbe d'avant, pour revenir en arrière."),
    B("interface", "scene", "JARVIS_SCENE", True, "Fenêtres en tuiles (façon Hyprland)",
      "Fenêtres du HUD en tuiles qui restent (réserve, groupes, flottant), pilotées par l'outil scene. Coupé : l'ancien affichage en colonnes."),
    C("interface", "scene_couleurs", "JARVIS_SCENE_COULEURS", "hud", ("hud", "hyprland"), "Couleurs des bordures",
      "hud : cyan du HUD, ou couleur du persona en scène ; hyprland : actif #00ff41, inactif #595959aa."),
    C("interface", "scene_ecart", "JARVIS_SCENE_ECART", "lisible", ("lisible", "aucun"), "Écart entre les tuiles",
      "lisible : un petit écart ; aucun : tuiles collées, comme le bureau Hyprland de samir."),
    I("interface", "scene_max", "JARVIS_SCENE_MAX", 6, 2, 12, "Tuiles à l'écran au plus",
      "Au-delà, les plus anciennes fenêtres inactives passent dans la réserve (jamais fermées)."),
    I("interface", "scene_repli_s", "JARVIS_SCENE_REPLI_S", 30, 0, 600, "Repli d'une fenêtre finie (s)",
      "Quiz terminé, vidéo finie, réponse lue : la fenêtre se replie dans la réserve après ce délai ; 0 = jamais."),

    # ── bureau ──
    B("bureau", "bureaux", "JARVIS_WORKSPACES", True, "Rangement des bureaux", "Jarvis choisit un bureau libre pour ce qu'il affiche."),
    I("bureau", "nombre", "JARVIS_WS_COUNT", 5, 1, 10, "Nombre de bureaux", "Bureaux d'Omarchy suivis.", redemarrage=True),
    F("bureau", "inutilise_s", "JARVIS_WS_IDLE_S", 300.0, 30, 86400, "Bureau inutilisé après (s)", "Sans focus depuis ce temps, Jarvis peut le reprendre.", redemarrage=True),
    B("bureau", "fermer_inconnus", "JARVIS_WS_CLOSE_UNKNOWN", False, "Fermer les fenêtres inconnues", "Reprendre un bureau ferme aussi les fenêtres qui ne sont pas à Jarvis."),
    F("bureau", "eveille_s", "JARVIS_AWAKE_HOLD_S", 240.0, 0, 3600, "Session éveillée (s)", "Après un échange, la session ne se verrouille pas pendant ce temps.", redemarrage=True),
    B("bureau", "gestes", "JARVIS_GESTURES", True, "Gestes de la main", "✋ pause, ✊ reprise, à la caméra."),
    B("bureau", "ramasser_orphelins", "JARVIS_RAMASSER_ORPHELINS", True, "Ramasser les agents abandonnés",
      "Claude, Codex ou opencode dont le programme qui les a lancés est mort : arrêtés après le délai ci-dessous."),
    I("bureau", "orphelin_min", "JARVIS_ORPHELIN_MIN", 20, 5, 240, "Délai avant ramassage (min)",
      "Depuis combien de temps un agent doit être abandonné avant d'être arrêté."),

    # ── sécurité ──
    B("securite", "impact_commandes", "JARVIS_COMMAND_IMPACT", True, "Impact des commandes",
      "Commande classée et journalisée ; le destructif demande une confirmation vocale.", verrou=True),
    B("securite", "garde_memoire", "JARVIS_MEMORY_GUARD", True, "Garde de la mémoire", "Secrets masqués, injections retirées avant d'écrire en mémoire.", verrou=True),
    B("securite", "critique_visage", "JARVIS_CRITIQUE_VISAGE", True, "Visage pour les actions critiques", "Désactivé = l'accord vocal seul.", verrou=True),
    F("securite", "critique_visage_s", "JARVIS_CRITIQUE_VISAGE_S", 60.0, 5, 600, "Visage reconnu depuis (s)", "Fraîcheur demandée du visage.", verrou=True),
    B("securite", "dev_sans_mot_de_passe", "JARVIS_DEV_EXEC", True, "Dev sans mot de passe", "Liste fermée de commandes de dev, sans mot de passe.", verrou=True),
    B("securite", "anti_boucle", "JARVIS_ANTI_BOUCLE", False, "Anti-boucle",
      "Refuse un appel d'outil refait en rafale ou en cycle pendant une même demande (seuils : boucles.toml)."),
    B("securite", "journal_chaine", "JARVIS_JOURNAL_CHAINE", False, "Journal chaîné de la garde",
      "Chaque décision de la garde dans garde.jsonl, chaque ligne liée à la précédente : une ligne retirée se voit (jarvis etat)."),
    B("securite", "contenu_externe", "JARVIS_CONTENU_EXTERNE", False, "Contenu extérieur relu",
      "Un mail, une page ou un serveur extérieur qui contient des consignes est signalé au cerveau comme une donnée (outils : contenu_externe.toml)."),
    B("securite", "debit_outils", "JARVIS_DEBIT_OUTILS", False, "Limite de débit par outil",
      "Refuse un outil appelé en rafale (routine, mission, autre IA) ; limites par niveau de risque : debit.toml."),
    B("securite", "fichiers_sensibles", "JARVIS_FICHIERS_SENSIBLES", False, "Fichiers de secrets fermés à la lecture",
      "Read, Glob et Grep ne lisent ni clés, ni mots de passe, ni sessions, lien symbolique suivi (liste : fichiers_sensibles.toml).",
      redemarrage=True),
    B("securite", "forge", "JARVIS_FORGE", False, "Forge de modules", "Charge les modules écrits par Claude et signés par vous.", verrou=True),
    L("securite", "projets_proteges", "JARVIS_PROTECTED_PROJECTS", "Projets protégés en plus",
      "S'ajoutent à la liste du code (déploiement sur phrase de confirmation)."),

    # ── veille (menaces, 21/12) ──
    B("veille", "actif", "JARVIS_VEILLE_ACTIF", True, "Veille active", "Relève les menaces et répond à la vue Veille."),
    L("veille", "domaines", "JARVIS_VEILLE_DOMAINES", "Domaines surveillés",
      "Noms comparés aux certificats publics. Vide = le domaine 304 déjà réglé, s'il y en a un."),
    L("veille", "adresses", "JARVIS_VEILLE_ADRESSES", "Adresses surveillées",
      "Utilisées seulement si les fuites d'identifiants sont activées."),
    L("veille", "liste_blanche", "JARVIS_VEILLE_BLANCHE", "Cibles ignorées",
      "Une cible (appareil, domaine, hôte) qui ne devient pas une menace."),
    I("veille", "plafond_jour", "JARVIS_VEILLE_PLAFOND", 20, 0, 200, "Appels au modèle par jour",
      "Au-delà, les groupes restants restent « en analyse », sans nouvel appel."),
    I("veille", "fenetre_h", "JARVIS_VEILLE_FENETRE_H", 6, 1, 72, "Fenêtre de regroupement (h)",
      "Signaux de la même cible dans cette fenêtre forment un seul groupe."),
    B("veille", "fuites", "JARVIS_VEILLE_FUITES", False, "Fuites d'identifiants",
      "Envoie une adresse à Have I Been Pwned. Coupé : rien ne part."),
    I("veille", "releve_min", "JARVIS_VEILLE_RELEVE_MIN", 15, 5, 240, "Relève (min)",
      "Intervalle entre deux lectures des sources. La première note le réseau sans alerter."),
)

_PAR_ID = {r.id: r for r in SCHEMA}
_PAR_ENV = {r.env: r for r in SCHEMA}

# Variables qui restent des variables d'environnement : techniques (tests, chemins internes, ports internes, identité
# de la machine, ancien Core), ou trop sensibles pour être réglées ailleurs que dans l'unité du service.
TECHNIQUES: dict[str, str] = {
    "JARVIS_INTERFACE_ORIGINES": "origines de l'interface admises autour d'un artefact (défaut : 127.0.0.1:8768 et localhost:8768 ; bancs d'essai)",
    "JARVIS_FICHES_PROJETS": "dossier des fiches de lancement des projets (défaut ~/.config/jarvis/projets ; tests)",
    "JARVIS_ADB": "binaire adb (outil android)",
    "JARVIS_CONTROLE_FICHIER": "points mis de côté et appareils reconnus du check système (défaut ~/.local/share/jarvis/controle.json ; tests)",
    "JARVIS_ARCHIFY": "binaire archify des illustrations du graphe (défaut ~/.claude/skills/archify/bin/archify.mjs ; tests)",
    "JARVIS_VOSK_MODELE": "dossier du modèle Vosk du réveil par le nom (boucle/pipecat/reveil.py ; tests)",
    "JARVIS_REVEIL_ATTENTE_S": "silence toléré après « Hey Jarvis » seul avant de vérifier le réveil et de répondre « Oui ? » (défaut 2,5 s, de 1 à 5)",
    "JARVIS_MEMOIRE_INDEX": "fichier de l'index de la mémoire (défaut ~/.local/share/jarvis/memoire/index.sqlite3 ; tests)",
    "JARVIS_TABLETTE_DIR": "dossier de la tablette murale : autorité, certificat, appareils appairés (défaut ~/.config/jarvis/tablette ; tests)",
    "JARVIS_SATELLITES_FICHIER": "registre des satellites gardé sur disque (défaut ~/.config/jarvis/satellites.json ; tests)",
    "JARVIS_TABLETTE_INTERFACE": "export de l'interface servi à la tablette (défaut omarchy/interface/out ; tests)",
    "JARVIS_TABLETTE_ENREGISTRER": "dossier où garder les 12 dernières secondes du micro de chaque tablette (diagnostic)",
    "JARVIS_TABLETTE_HA_CIBLE": "cible du tunnel de Home Assistant de la tablette (défaut 127.0.0.1:8123 ; tests)",
    "JARVIS_LIMITE_FICHIER": "fichier d'état de la limite d'usage (tests)",
    "JARVIS_ROUTINES_DIR": "dossier des routines (tests)",
    "JARVIS_ROUTINES_UNITES": "dossier des unités systemd des routines (tests)",
    "JARVIS_AUTOMATISATIONS_DIR": "dossier des automatisations (défaut ~/.local/share/jarvis/automatisations ; tests)",
    "JARVIS_CONNAISSANCES_DIR": "dossier des bases de connaissances (défaut ~/.local/share/jarvis/connaissances ; tests)",
    "JARVIS_MISTRAL_API": "adresse de l'API Mistral (défaut https://api.mistral.ai ; faux serveur des tests)",
    "JARVIS_OPENAI_URL": "adresse de l'API OpenAI du moteur gpt (défaut api.openai.com ; faux serveur des tests)",
    "JARVIS_CONFIG": "chemin de jarvis.toml (tests)",
    "JARVIS_SECRETS_FICHIER": "force le fichier secrets.toml au lieu du trousseau (tests, poste sans trousseau)",
    "JARVIS_REGLAGES_PORT": "port local des routes /config (8772)",
    "JARVIS_DESKTOP": "Core de bureau (posé par l'unité systemd)",
    "JARVIS_LEGACY_CORE": "retour à l'ancien Orchestrator",
    "JARVIS_AGENT_ONLY": "cerveau agent seul (ancien Core)",
    "JARVIS_BRAIN": "choix du cerveau (ancien Core)",
    "JARVIS_FORCE_SYSTEM": "fournisseurs de l'ancien Core",
    "JARVIS_SYSTEM_PROMPT": "consigne de l'ancien Core (texte lu par le modèle : ne change pas sans accord)",
    "JARVIS_OPERATOR_PROMPT": "consigne d'opérateur de l'ancien Core (texte lu par le modèle)",
    "JARVIS_SEMANTIC_ROUTING": "routage de l'ancien Core",
    "JARVIS_BOOT_SILENT": "démarrage muet de l'ancien HUD",
    "JARVIS_VISION": "vision de l'ancien Core",
    "JARVIS_DISK_PATH": "disque surveillé par l'ancien Core",
    "JARVIS_WS_ORIGINS": "origines du WebSocket de l'ancien Core",
    "JARVIS_DEVICE_AGENT_ENABLED": "agents d'appareil (ancien Core)",
    "JARVIS_DEVICE_EXECUTE_TIMEOUT_S": "agents d'appareil (ancien Core)",
    "JARVIS_DEVICE_TTL_S": "agents d'appareil (ancien Core)",
    "JARVIS_PERCEPTION_TIMEOUT_S": "perception distante (ancien Core)",
    "JARVIS_CAMERA_PUBLIC_BASE": "caméra de l'ancien HUD",
    "JARVIS_SALON_CAM_HOST": "caméra de l'ancien HUD",
    "JARVIS_SALON_CAM_PORT": "caméra de l'ancien HUD",
    "JARVIS_DEVICE_ID": "identité de la machine (plusieurs postes)",
    "JARVIS_HOST_ID": "identité de la machine",
    "JARVIS_HOST_ROLE": "rôle de la machine",
    "JARVIS_MAIN_DEVICE_ID": "poste principal (espaces de travail)",
    "JARVIS_MAIN_LOCAL_PATH": "chemin du dépôt sur le poste principal",
    "JARVIS_WORKSPACE_ROOT": "racine des espaces de travail",
    "JARVIS_WORKSPACE_LEGACY_CORE_PATH": "ancien chemin du Core",
    "JARVIS_UI_WS_PORT": "port du pont de l'interface (8767)",
    "JARVIS_UI_PORT": "port de l'interface compilée (8768, omarchy/interface/overlay.py ; lu par la carte des ports)",
    "JARVIS_MCP_PORT": "port du serveur MCP (8771)",
    "JARVIS_ARTIFACTS_PORT": "port des artefacts (8769)",
    "JARVIS_ARTIFACTS_HOST": "nom d'hôte des artefacts",
    "JARVIS_SALON_INGEST_HOST": "écoute de l'ingest du salon",
    "JARVIS_SALON_INGEST_PORT": "port de l'ingest du salon (8766)",
    "JARVIS_WHATSAPP_PORT": "port CDP de la fenêtre WhatsApp (9444)",
    "JARVIS_TELEGRAM_API": "adresse de l'API Bot de Telegram (tests : faux serveur)",
    "JARVIS_DISCORD_API": "adresse de l'API REST de Discord (tests : faux serveur)",
    "JARVIS_DISCORD_GATEWAY": "adresse de la passerelle WebSocket de Discord (tests : faux serveur)",
    "JARVIS_AGENT_SESSION_FILE": "chemin interne (tests)",
    "JARVIS_ARTIFACTS_DIR": "chemin interne (tests)",
    "JARVIS_DECOUVERTE_DIR": "chemin interne (tests)",
    "JARVIS_DECOUVERTE_SYSTEME": "chemin interne (tests)",
    "JARVIS_DEPOT": "chemin du dépôt (tests)",
    "JARVIS_FORGE_DIR": "chemin interne (tests)",
    "JARVIS_MISSIONS_DIR": "chemin interne (tests)",
    "JARVIS_SUPERVISEUR_ETAT": "chemin interne (tests)",
    "JARVIS_SPEAKER_DIR": "chemin interne (empreintes vocales)",
    "JARVIS_SPEAKER_MODEL": "chemin du modèle d'empreinte",
    "JARVIS_VOICE_CACHE": "dossier du cache de voix",
    "JARVIS_VOIX_LOG_PATH": "chemin de voix.jsonl (tests)",
    "JARVIS_JOURNAL_CHAINE_CHEMIN": "chemin du journal chaîné de la garde, garde.jsonl (tests)",
    "JARVIS_WATCH_SKILL": "chemin de la compétence /watch",
    "JARVIS_WATCH_YTDLP": "version épinglée de yt-dlp",
    "JARVIS_ARTIFACT_BROWSER": "navigateur de la commande jarvis artifact",
    "JARVIS_304_ENV_FILE": "fichier du VPS qui contient le jeton de 304",
    "JARVIS_304_TOKEN_VAR": "nom de la variable du jeton dans ce fichier",
    "JARVIS_EMBEDDED_ALEMBIC": "posée par le code pendant une migration de base",
    "JARVIS_PI_MDP": "passée une fois à ssh-copy-id, jamais gardée",
    "JARVIS_MCP_JETON_CERVEAU": "jeton créé à chaque démarrage, hérité par les agents",
    "JARVIS_BRIEF_FIXES": "retour à l'ancien comportement du brief",
    "JARVIS_BRIEF_PAUSE_S": "présentation : pause minimale entre deux étapes (secondes)",
    "JARVIS_BRIEF_LECTURE_S": "présentation : temps laissé pour lire la dernière fenêtre apparue (secondes)",
    "JARVIS_AUTH_ALLOW_UNVERIFIED": "échappatoire de développement : connexion sans attestation (jamais par l'interface)",
    "JARVIS_CLAUDE_ENV_PASS": "variables transmises à Claude Code (sensible : jamais par l'interface)",
    "ANTHROPIC_AUTH_TOKEN": "vidé pour Claude Code (_claude.sur_la_cle) : jamais le forfait",
    "CLAUDE_CODE_OAUTH_TOKEN": "vidé pour Claude Code (_claude.sur_la_cle) : jamais le forfait",
}

# ── Chemins ──────────────────────────────────────────────────────────────────────────────────────────────────────────


def chemin() -> Path:
    if brut := os.environ.get("JARVIS_CONFIG", "").strip():
        return Path(brut).expanduser()
    return Path.home() / ".config/jarvis/jarvis.toml"


def chemin_journal() -> Path:
    return chemin().parent / "reglages.jsonl" if os.environ.get("JARVIS_CONFIG") else \
        Path.home() / ".local/state/jarvis/reglages.jsonl"


def reglage(id_ou_env: str) -> Reglage | None:
    return _PAR_ID.get(id_ou_env) or _PAR_ENV.get(id_ou_env)


def section(id_: str) -> Section | None:
    return _SECTIONS.get(id_)


def reglages(section_id: str | None = None) -> list[Reglage]:
    return [r for r in SCHEMA if section_id is None or r.section == section_id]


# ── Normalisation ────────────────────────────────────────────────────────────────────────────────────────────────────
_VRAI = ("1", "true", "yes", "oui", "on", "vrai")
_FAUX = ("0", "false", "no", "non", "off", "faux")


class Invalide(ValueError):
    pass


def normaliser(r: Reglage, brut: Any, *, strict: bool = True) -> Any:
    """La valeur typée et bornée. `strict` : hors bornes = erreur (l'interface) ; sinon ramenée aux bornes (le fichier).
    None ou texte vide : le défaut. Lève `Invalide` avec une phrase courte."""
    if brut is None or (isinstance(brut, str) and not brut.strip() and r.type != TEXTE) or brut == "":
        return r.defaut
    if r.type == BOOL:
        if isinstance(brut, bool):
            return brut
        s = str(brut).strip().lower()
        if s in _VRAI:
            return True
        if s in _FAUX:
            return False
        raise Invalide("oui ou non attendu")
    if r.type in (INT, FLOAT):
        if isinstance(brut, bool):
            raise Invalide("nombre attendu")
        try:
            v = float(str(brut).strip().replace(",", ".")) if isinstance(brut, str) else float(brut)
        except (TypeError, ValueError):
            raise Invalide("nombre attendu") from None
        if math.isnan(v) or math.isinf(v):
            raise Invalide("nombre attendu")
        if r.type == INT:
            if v != int(v):
                raise Invalide("nombre entier attendu")
            v = int(v)
        if r.min is not None and v < r.min or r.max is not None and v > r.max:
            if strict:
                raise Invalide(f"entre {_nombre(r.min)} et {_nombre(r.max)}")
            v = min(max(v, r.min if r.min is not None else v), r.max if r.max is not None else v)
            v = int(v) if r.type == INT else float(v)
        return v
    if r.type == LISTE:
        items = brut if isinstance(brut, (list, tuple)) else str(brut).split(",")
        out = []
        for it in items:
            s = str(it).strip()
            if not s:
                continue
            if "," in s or "\n" in s or len(s) > 200:
                raise Invalide("un élément par entrée, sans virgule")
            out.append(s)
        if len(out) > 50:
            raise Invalide("50 éléments au plus")
        return out or r.defaut
    s = str(brut).strip()
    if not s:
        return r.defaut
    if "\n" in s or "\r" in s or "\x00" in s or len(s) > 500:
        raise Invalide("une seule ligne, 500 caractères au plus")
    if r.type == CHOIX:
        s = s.lower()
        if s not in r.choix:
            raise Invalide("une valeur parmi : " + ", ".join(r.choix))
        return s
    if r.motif and not re.match(r.motif, s):
        raise Invalide("format inattendu")
    return s


def _nombre(v: float | None) -> str:
    if v is None:
        return "∞"
    return str(int(v)) if float(v).is_integer() and abs(v) < 1e15 else str(v)


def en_env(r: Reglage, v: Any) -> str | None:
    """La chaîne posée dans l'environnement ; None = défaut, la variable est retirée (le code garde son défaut)."""
    if v is None or v == r.defaut:
        return None
    if r.type == BOOL:
        return "1" if v else "0"
    if r.type == LISTE:
        return ",".join(v)
    if r.type == FLOAT:
        s = repr(float(v))
        return s[:-2] if s.endswith(".0") else s
    return str(v)


def _depuis_env(r: Reglage, brut: str | None) -> Any:
    """Valeur typée d'une variable d'environnement (jamais d'erreur : une valeur illisible vaut le défaut)."""
    try:
        return normaliser(r, brut, strict=False)
    except Invalide:
        return r.defaut


def _egal(r: Reglage, a: Any, b: Any) -> bool:
    if r.type == FLOAT and a is not None and b is not None:
        return math.isclose(float(a), float(b), rel_tol=1e-9, abs_tol=1e-12)
    return a == b


def montrer_valeur(r: Reglage, v: Any) -> str:
    """Pour un journal : la valeur lisible. Les réglages ne contiennent pas de secret (secrets.py) ; par prudence, un nom
    qui ressemble à un secret est quand même masqué."""
    if _SECRET_NOM.search(r.env):
        return "•••"
    if v is None:
        return "(défaut)"
    if r.type == LISTE:
        return ", ".join(v)
    if r.type == FLOAT:
        t = repr(float(v))
        return t[:-2] if t.endswith(".0") else t
    return str(v)


_SECRET_NOM = re.compile(r"(TOKEN|_KEY$|SECRET|PASSWORD|_MDP|JETON)")

# ── Lecture du fichier ───────────────────────────────────────────────────────────────────────────────────────────────
_ABSENT = object()
_ETAT: dict[str, Any] = {"mtime": None, "valeurs": {}, "chemin": None, "inconnus": set(), "modules": {}, "mcp": [],
                         "experts": {}, "personas": {}, "mcp_reseaux": [], "greffons": {}}
MODULES = "modules"                      # la section des interrupteurs de modules (hors schéma)
EXPERTS = "experts"                      # la section des interrupteurs d'experts (hors schéma, comme [modules])
PERSONAS = "personas"                    # la section des interrupteurs de personas (voix de Jarvis ; pas les experts)
_ID_MODULE = r"[a-z0-9_]{1,40}"
_ID_EXPERT = r"[a-z0-9][a-z0-9-]{0,39}"  # le motif des dossiers d'experts (agents/chargeur.py)
_ID_PERSONA = _ID_EXPERT                 # le motif des dossiers de personas (core/data/personas/<clé>)
MCP = "mcp"                              # la section des serveurs MCP extérieurs (hors schéma, `[[mcp.serveur]]`)
GREFFONS = "greffons"                    # les greffons installés (présence) et allumés (valeur) ; voir greffons/
_ID_GREFFON = r"[a-z][a-z0-9-]{0,39}"
_VERROU = threading.RLock()
_AU_DEMARRAGE: dict[str, Any] = {}       # id → valeur en vigueur au démarrage (réglages à redémarrage)


def _vider_etat() -> None:
    """Fichier absent ou illisible : plus aucun interrupteur écrit (tout reste actif)."""
    _ETAT.update(modules={}, mcp=[], experts={}, personas={}, mcp_reseaux=[], greffons={})


def _lire() -> dict[str, Any]:
    import tomllib

    p = chemin()
    try:
        data = tomllib.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        _vider_etat()
        return {}
    except (OSError, tomllib.TOMLDecodeError) as exc:
        logger.error("jarvis.toml illisible (%s) : réglages par défaut tant qu'il n'est pas corrigé", exc)
        _vider_etat()
        return {}
    valeurs: dict[str, Any] = {}
    _ETAT["modules"] = _lire_modules(data.get(MODULES))
    _ETAT["experts"] = _lire_modules(data.get(EXPERTS), EXPERTS, _ID_EXPERT)
    _ETAT["personas"] = _lire_modules(data.get(PERSONAS), PERSONAS, _ID_PERSONA)
    _ETAT["mcp"] = _lire_mcp(data.get(MCP))
    _ETAT["mcp_reseaux"] = _lire_reseaux_mcp(data.get(MCP))
    _ETAT["greffons"] = _lire_modules(data.get(GREFFONS), GREFFONS, _ID_GREFFON)
    for sec, contenu in data.items():
        if sec in (MODULES, MCP, EXPERTS, PERSONAS, GREFFONS):
            continue
        if not isinstance(contenu, dict):
            _inconnu(f"{sec}")
            continue
        for cle, brut in contenu.items():
            r = _PAR_ID.get(f"{sec}.{cle}")
            if r is None:
                _inconnu(f"{sec}.{cle}")
                continue
            try:
                v = normaliser(r, brut, strict=False)
            except Invalide as exc:
                logger.warning("jarvis.toml : %s invalide (%s), défaut gardé", r.id, exc)
                continue
            valeurs[r.id] = v          # None : « vide » écrit exprès (le défaut, et l'environnement ignoré)
    return valeurs


def _lire_modules(contenu: Any, section: str = MODULES, motif: str = _ID_MODULE) -> dict[str, bool]:
    """`[modules]` (ou `[experts]`) : {identifiant: actif}. Une valeur qui n'est pas un booléen est ignorée (le module
    ou l'expert reste actif)."""
    if contenu is None:
        return {}
    if not isinstance(contenu, dict):
        logger.warning("jarvis.toml : [%s] doit être une table, ignorée", section)
        return {}
    lus: dict[str, bool] = {}
    for cle, brut in contenu.items():
        v = brut if isinstance(brut, bool) else (True if str(brut).strip().lower() in _VRAI else
                                                   False if str(brut).strip().lower() in _FAUX else None)
        if v is None or not re.fullmatch(motif, str(cle)):
            logger.warning("jarvis.toml : %s.%s invalide (booléen attendu), reste actif", section, str(cle)[:40])
            continue
        lus[str(cle)] = v
    return lus


def _lire_mcp(contenu: Any) -> list[dict[str, Any]]:
    """`[mcp]` : les tables `[[mcp.serveur]]` telles qu'écrites (validées par `connexions/mcp/client.py`)."""
    if contenu is None:
        return []
    serveurs = contenu.get("serveur", []) if isinstance(contenu, dict) else None
    if not isinstance(serveurs, list) or (isinstance(contenu, dict) and contenu.keys() - {"serveur", "reseaux_permis"}):
        logger.warning("jarvis.toml : [mcp] n'attend que [[mcp.serveur]] et reseaux_permis, ignorée")
        return []
    return [dict(s) for s in serveurs if isinstance(s, dict)]


def _lire_reseaux_mcp(contenu: Any) -> list[str]:
    """`[mcp] reseaux_permis = ["192.168.1.0/24"]` : les réseaux privés où un serveur MCP peut être (aucun par
    défaut). Validés par `connexions/mcp/adresses.py`."""
    brut = contenu.get("reseaux_permis", []) if isinstance(contenu, dict) else []
    if not isinstance(brut, list) or not all(isinstance(x, str) for x in brut):
        logger.warning("jarvis.toml : [mcp] reseaux_permis attend une liste de réseaux (ex. 192.168.1.0/24), ignorée")
        return []
    return list(brut)


def _inconnu(id_: str) -> None:
    if id_ not in _ETAT["inconnus"]:
        _ETAT["inconnus"].add(id_)
        logger.warning("jarvis.toml : « %s » inconnu du schéma, ignoré", id_)


def _mtime() -> float | None:
    try:
        return chemin().stat().st_mtime_ns
    except OSError:
        return None


def recharger_si_change() -> list[tuple[Reglage, Any, Any]]:
    """Relit le fichier si son mtime (ou son chemin) a changé ; rend les changements [(réglage, avant, après)]."""
    with _VERROU:
        m, p = _mtime(), chemin()
        if m == _ETAT["mtime"] and p == _ETAT["chemin"]:
            return []
        avant = dict(_ETAT["valeurs"])
        if m is None:
            _vider_etat()
        _ETAT.update(mtime=m, chemin=p, valeurs=_lire() if m is not None else {})
        apres = _ETAT["valeurs"]
        return [(r, avant.get(r.id, _ABSENT), apres.get(r.id, _ABSENT)) for r in SCHEMA
                if (r.id in avant) != (r.id in apres) or not _egal(r, avant.get(r.id), apres.get(r.id))]


def fichier_existe() -> bool:
    return chemin().is_file()


def _effectif(r: Reglage) -> tuple[Any, str]:
    """(valeur, source) : le fichier ; sinon l'environnement (réglage pas encore migré) ; sinon le défaut."""
    if r.id in _ETAT["valeurs"]:
        v = _ETAT["valeurs"][r.id]
        return (r.defaut if v is None else v), "fichier"
    brut = os.environ.get(r.env)
    if brut not in (None, ""):
        return _depuis_env(r, brut), "environnement"
    return r.defaut, "defaut"


def get(id_: str) -> Any:
    """La valeur en vigueur d'un réglage (`section.cle`) : celle que le code voit."""
    recharger_si_change()
    return _effectif(_PAR_ID[id_])[0]


def source(id_: str) -> str:
    """« fichier », « environnement » ou « defaut »."""
    recharger_si_change()
    return _effectif(_PAR_ID[id_])[1]


def valeurs(section_id: str | None = None) -> dict[str, Any]:
    recharger_si_change()
    return {r.id: _effectif(r)[0] for r in reglages(section_id)}


def ecrit(id_: str) -> bool:
    """Le réglage est-il écrit dans le fichier ?"""
    recharger_si_change()
    return id_ in _ETAT["valeurs"]


# ── Interrupteurs des modules ([modules]) ────────────────────────────────────────────────────────────────────────────


def module_actif(module_id: str) -> bool:
    """L'interrupteur d'un module tel que le fichier le dit (actif s'il n'y est pas). Les essentiels, eux, sont décidés
    par le registre (`socle/registre/modules.py`) : ce module-ci ne connaît pas la liste des modules."""
    recharger_si_change()
    return _ETAT["modules"].get(module_id, True)


def modules_ecrits() -> dict[str, bool]:
    """{module: actif} écrits dans `[modules]` (relu si le fichier a changé)."""
    recharger_si_change()
    return dict(_ETAT["modules"])


def serveurs_mcp_ecrits() -> list[dict[str, Any]]:
    """Les tables `[[mcp.serveur]]` écrites dans le fichier (relu s'il a changé) ; aucune par défaut."""
    recharger_si_change()
    return [dict(s) for s in _ETAT["mcp"]]


def reseaux_mcp_permis() -> list[str]:
    """`[mcp] reseaux_permis` tel qu'écrit (relu s'il a changé) ; aucun par défaut."""
    recharger_si_change()
    return list(_ETAT["mcp_reseaux"])


def ecrire_module(module_id: str, actif: bool, *, source: str = "interface") -> bool:
    """Écrit `modules.<id> = actif` (atomique, journalisé). Rend True si la valeur a changé. La validation (module
    connu, essentiel) est faite par `socle/registre/modules.py`, qui seul connaît le registre."""
    return _ecrire_interrupteur(MODULES, _ID_MODULE, module_id, actif, source)


def expert_actif(expert_id: str) -> bool:
    """L'interrupteur d'un expert tel que le fichier le dit (actif s'il n'y est pas). Ne compte que si
    `cerveau.experts` est allumé (`agents/delegation.py`)."""
    recharger_si_change()
    return _ETAT["experts"].get(expert_id, True)


def experts_ecrits() -> dict[str, bool]:
    """{expert: actif} écrits dans `[experts]` (relu si le fichier a changé)."""
    recharger_si_change()
    return dict(_ETAT["experts"])


def ecrire_expert(expert_id: str, actif: bool, *, source: str = "interface") -> bool:
    """Écrit `experts.<id> = actif`, comme `ecrire_module`. La validation (expert connu) est faite par l'appelant
    (`surfaces/reglages_lecture.py`), qui lit la bibliothèque des experts."""
    return _ecrire_interrupteur(EXPERTS, _ID_EXPERT, expert_id, actif, source)


def persona_actif(cle: str) -> bool:
    """L'interrupteur d'un persona tel que le fichier le dit (actif s'il n'y est pas). Un persona coupé n'est plus
    incarnable et ses déclencheurs sont ignorés (`modules/famille/personas/personas.py`)."""
    recharger_si_change()
    return _ETAT["personas"].get(cle, True)


def personas_ecrits() -> dict[str, bool]:
    """{persona: actif} écrits dans `[personas]` (relu si le fichier a changé)."""
    recharger_si_change()
    return dict(_ETAT["personas"])


def ecrire_persona(cle: str, actif: bool, *, source: str = "interface") -> bool:
    """Écrit `personas.<clé> = actif`, comme `ecrire_expert`. La validation (persona connu) est faite par l'appelant
    (`surfaces/reglages_personas.py`)."""
    return _ecrire_interrupteur(PERSONAS, _ID_PERSONA, cle, actif, source)


def _modifier_document(changer: Callable[[Any], None]) -> None:
    """Relit jarvis.toml avec tomlkit (commentaires gardés), applique `changer(doc)`, réécrit atomiquement, relit.
    À appeler sous `_VERROU`."""
    import tomlkit

    p = chemin()
    p.parent.mkdir(parents=True, exist_ok=True)
    try:
        doc = tomlkit.parse(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        doc = _nouveau_document()
    changer(doc)
    _ecrire_atomique(p, tomlkit.dumps(doc))
    _ETAT.update(mtime=_mtime(), chemin=p, valeurs=_lire())


def _journal_ligne(cle: str, avant: Any, apres: Any, source: str) -> None:
    """Une ligne dans le journal des réglages (reglages.jsonl) ; un journal illisible n'empêche rien."""
    try:
        j = chemin_journal()
        j.parent.mkdir(parents=True, exist_ok=True)
        ligne = json.dumps({"t": time.strftime("%Y-%m-%dT%H:%M:%S"), "cle": cle, "avant": avant, "apres": apres,
                            "source": source}, ensure_ascii=False)
        fd = os.open(j, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as f:
            f.write(ligne + "\n")
    except OSError as exc:
        logger.debug("journal des réglages : %s", exc)


def _ecrire_interrupteur(section: str, motif: str, ident: str, actif: bool, source: str) -> bool:
    """Écrit `<section>.<ident> = actif` (atomique, journalisé) ; True si la valeur a changé."""
    import tomlkit

    if not re.fullmatch(motif, ident) or not isinstance(actif, bool):
        raise Invalide("identifiant ou valeur invalide")
    with _VERROU:
        recharger_si_change()
        avant = _ETAT[section].get(ident, True)
        if ident in _ETAT[section] and avant == actif:
            return False

        def changer(doc: Any) -> None:
            if section not in doc:
                doc[section] = tomlkit.table()
            doc[section][ident] = actif

        _modifier_document(changer)
    if avant != actif:
        logger.info("%s %s : %s → %s (%s)", section, ident, "actif" if avant else "coupé", "actif" if actif else "coupé", source)
        _journal_ligne(f"{section}.{ident}", avant, actif, source)
    return avant != actif


# ── Greffons ([greffons]) et blocs MCP qu'ils écrivent ───────────────────────────────────────────────────────────────


def greffons_ecrits() -> dict[str, bool]:
    """{greffon: allumé} écrits dans `[greffons]` (relu si le fichier a changé). Absent = non installé."""
    recharger_si_change()
    return dict(_ETAT["greffons"])


def ecrire_greffon(nom: str, actif: bool | None, *, source: str = "interface") -> bool:
    """Écrit `greffons.<nom> = actif` ; `None` retire la clé (désinstallé). True si quelque chose a changé. Pas de
    défaut « allumé » ici : un greffon absent n'est pas installé."""
    import tomlkit

    if not re.fullmatch(_ID_GREFFON, str(nom)) or not (actif is None or isinstance(actif, bool)):
        raise Invalide("nom de greffon ou valeur invalide")
    with _VERROU:
        recharger_si_change()
        avant = _ETAT["greffons"].get(nom)
        if avant == actif and (nom in _ETAT["greffons"]) == (actif is not None):
            return False

        def changer(doc: Any) -> None:
            if actif is None:
                if GREFFONS in doc and nom in doc[GREFFONS]:
                    del doc[GREFFONS][nom]
                return
            if GREFFONS not in doc:
                doc[GREFFONS] = tomlkit.table()
            doc[GREFFONS][nom] = actif

        _modifier_document(changer)
    logger.info("greffon %s : %s → %s (%s)", nom, avant, actif, source)
    _journal_ligne(f"{GREFFONS}.{nom}", avant, actif, source)
    return True


def ecrire_serveur_mcp(table: dict[str, Any], *, verifier: Callable[[dict[str, Any]], str] | None = None,
                       source: str = "interface") -> bool:
    """Ajoute `table` à `[[mcp.serveur]]`. False s'il existe déjà un bloc du même `nom` (rien n'est écrit : un bloc
    écrit à la main est adopté tel quel). `verifier(table)` rend « » si la table est bonne, sinon ce qui ne va pas
    (lève Invalide) : c'est l'appelant qui la donne, `socle` ne connaît pas le client MCP (`connexions/mcp`)."""
    import tomlkit

    nom = str(table.get("nom") or "")
    if verifier is not None and (erreur := verifier(table)):
        raise Invalide(erreur)
    with _VERROU:
        recharger_si_change()
        if any(s.get("nom") == nom for s in _ETAT["mcp"]):
            return False

        def changer(doc: Any) -> None:
            if MCP not in doc:
                doc[MCP] = tomlkit.table()
            if "serveur" not in doc[MCP]:
                doc[MCP]["serveur"] = tomlkit.aot()
            doc[MCP]["serveur"].append(table)

        _modifier_document(changer)
    _journal_ligne(f"{MCP}.serveur.{nom}", None, "écrit", source)
    return True


def retirer_serveur_mcp(nom: str, *, source: str = "interface") -> bool:
    """Retire le bloc `[[mcp.serveur]]` de ce nom ; False s'il n'y en a pas."""
    with _VERROU:
        recharger_si_change()
        if not any(s.get("nom") == nom for s in _ETAT["mcp"]):
            return False

        def changer(doc: Any) -> None:
            blocs = doc[MCP]["serveur"]
            for i in reversed(range(len(blocs))):
                if blocs[i].get("nom") == nom:
                    del blocs[i]
            if not len(blocs):
                del doc[MCP]["serveur"]
                if not len(doc[MCP]):
                    del doc[MCP]

        _modifier_document(changer)
    _journal_ligne(f"{MCP}.serveur.{nom}", "écrit", None, source)
    return True


# ── Écriture ─────────────────────────────────────────────────────────────────────────────────────────────────────────


def valider(section_id: str, changes: dict[str, Any], *, interface: bool = True) -> tuple[dict[str, Any], dict[str, str]]:
    """({id: valeur normalisée}, {clé: erreur}). `interface` : les réglages verrouillés sont refusés."""
    ok: dict[str, Any] = {}
    erreurs: dict[str, str] = {}
    if section_id not in _SECTIONS:
        return {}, {"_": "section inconnue"}
    if not isinstance(changes, dict):
        return {}, {"_": "objet {clé: valeur} attendu"}
    for cle, brut in changes.items():
        r = _PAR_ID.get(f"{section_id}.{cle}")
        if r is None:
            erreurs[str(cle)[:60]] = "réglage inconnu"
            continue
        if interface and r.verrou:
            erreurs[cle] = "verrouillé : se change dans jarvis.toml"
            continue
        try:
            ok[r.id] = normaliser(r, brut, strict=True)
        except Invalide as exc:
            erreurs[cle] = str(exc)
    return ok, erreurs


def set(section_id: str, changes: dict[str, Any], *, source: str = "interface",  # noqa: A001 — get/set, comme Cindy
        interface: bool = True) -> tuple[dict[str, Any], dict[str, str]]:
    """Valide puis écrit une section. Tout ou rien : une erreur, rien n'est écrit. Rend (valeurs de la section, erreurs)."""
    ok, erreurs = valider(section_id, changes, interface=interface)
    if erreurs:
        return {}, erreurs
    with _VERROU:
        recharger_si_change()
        avant = {i: _effectif(_PAR_ID[i])[0] for i in ok}
        # Écrit si la valeur change, ou si le réglage venait encore de l'environnement : le fichier le prend en main.
        changes_reels = {i: v for i, v in ok.items()
                         if i not in _ETAT["valeurs"] or not _egal(_PAR_ID[i], _ETAT["valeurs"][i], v)}
        if changes_reels:
            _ecrire(changes_reels)
            for i, v in changes_reels.items():
                r = _PAR_ID[i]
                if not _egal(r, avant[i], r.defaut if v is None else v):
                    _journaliser(r, avant[i], r.defaut if v is None else v, source)
                _poser(r, v)
    return valeurs(section_id), {}


def set_env(valeurs_env: dict[str, str], *, source: str) -> bool:
    """Pour le code qui écrivait `core/.env` (outil pi) : écrit les variables connues du schéma dans le TOML, s'il
    existe. Rend False sans TOML (l'appelant garde l'ancien chemin)."""
    if not fichier_existe():
        return False
    par_section: dict[str, dict[str, Any]] = {}
    for nom, v in valeurs_env.items():
        r = _PAR_ENV.get(nom)
        if r is None:
            raise KeyError(f"{nom} n'est pas au schéma")
        par_section.setdefault(r.section, {})[r.cle] = v
    for sec, ch in par_section.items():
        _, err = set(sec, ch, source=source, interface=False)
        if err:
            raise ValueError(f"{sec} : {err}")
    return True


def _toml_valeur(r: Reglage, v: Any) -> Any:
    return list(v) if r.type == LISTE else v


def _ecrire(changes: dict[str, Any]) -> None:
    """Fichier temporaire à côté, 0600, puis rename : jamais un jarvis.toml à moitié écrit. Les commentaires restent."""
    import tomlkit

    p = chemin()
    p.parent.mkdir(parents=True, exist_ok=True)
    try:
        doc = tomlkit.parse(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        doc = _nouveau_document()
    for i, v in changes.items():
        r = _PAR_ID[i]
        if r.section not in doc:
            doc[r.section] = tomlkit.table()
        # Vide (None) : écrit « "" » (ou [] pour une liste) — le défaut du code, ET l'environnement ignoré.
        doc[r.section][r.cle] = ([] if r.type == LISTE else "") if v is None else _toml_valeur(r, v)
    _ecrire_atomique(p, tomlkit.dumps(doc))
    _ETAT.update(mtime=_mtime(), chemin=p, valeurs=_lire())


def _nouveau_document() -> Any:
    import tomlkit

    doc = tomlkit.document()
    doc.add(tomlkit.comment("Configuration de Jarvis : un seul fichier, le schéma est dans core/jarvis_core/config.py."))
    doc.add(tomlkit.comment("Ce fichier fait foi sur l'environnement (core/.env, drop-ins systemd). Les secrets sont dans le trousseau."))
    doc.add(tomlkit.nl())
    return doc


def _ecrire_atomique(p: Path, texte: str) -> None:
    tmp = p.with_name(f".{p.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(texte)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, p)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _journaliser(r: Reglage, avant: Any, apres: Any, source: str) -> None:
    logger.info("réglage %s : %s → %s (%s)", r.id, montrer_valeur(r, avant), montrer_valeur(r, apres), source)
    _journal_ligne(r.id, montrer_valeur(r, avant), montrer_valeur(r, apres), source)


# ── Environnement ────────────────────────────────────────────────────────────────────────────────────────────────────


def _poser(r: Reglage, v: Any) -> None:
    s = en_env(r, v)
    if s is None:
        os.environ.pop(r.env, None)
    else:
        os.environ[r.env] = s


def appliquer(environ: dict[str, str] | None = None) -> dict[str, list[str]]:
    """Au démarrage du Core, AVANT les imports qui lisent l'environnement : pose dans `os.environ` chaque réglage écrit
    dans le TOML. Rend {"ignorees": [...], "prises_env": [...]} (noms de variables, jamais de valeur)."""
    env = os.environ if environ is None else environ
    bilan: dict[str, list[str]] = {"ignorees": [], "prises_env": []}
    with _VERROU:
        _ETAT["mtime"] = object()               # force la relecture
        recharger_si_change()
        if not fichier_existe():
            logger.info("pas de %s : l'environnement fait foi (python -m jarvis_core.socle.config.config migrer)", chemin().name)
            return bilan
        vals = _ETAT["valeurs"]
        for r in SCHEMA:
            actuel = env.get(r.env)
            if r.id in vals:
                v = vals[r.id]
                if actuel is not None and not _egal(r, _depuis_env(r, actuel), v):
                    bilan["ignorees"].append(r.env)
                    logger.warning("%s=%s ignorée, le TOML fait foi : %s = %s", r.env, montrer_valeur(r, _depuis_env(r, actuel)),
                                   r.id, montrer_valeur(r, v))
                s = en_env(r, v)
                if s is None:
                    env.pop(r.env, None)
                else:
                    env[r.env] = s
            elif actuel not in (None, ""):
                bilan["prises_env"].append(r.env)
            _AU_DEMARRAGE[r.id] = vals.get(r.id, _depuis_env(r, env.get(r.env)))
        if bilan["prises_env"]:
            logger.info("%d réglage(s) pris de l'environnement faute d'être dans le TOML (migrer les reprendra) : %s",
                        len(bilan["prises_env"]), ", ".join(bilan["prises_env"]))
    return bilan


def a_redemarrer(id_: str) -> bool:
    """Réglage lu une seule fois et changé depuis le démarrage : il attend le prochain démarrage du Core."""
    r = _PAR_ID[id_]
    return r.redemarrage and id_ in _AU_DEMARRAGE and not _egal(r, _AU_DEMARRAGE[id_], get(id_))


_SURVEILLANT: dict[str, Any] = {"fil": None}


def surveiller(intervalle: float = 2.0) -> None:
    """Fil de fond : le fichier modifié à la main (ou par un autre processus) est relu et l'environnement reposé."""
    if _SURVEILLANT["fil"] is not None:
        return

    def boucle() -> None:
        while True:
            time.sleep(intervalle)
            try:
                for r, avant, apres in recharger_si_change():
                    a = r.defaut if avant in (None, _ABSENT) else avant
                    b = r.defaut if apres in (None, _ABSENT) else apres
                    _journaliser(r, a, b, "fichier")
                    _poser(r, None if apres is _ABSENT else apres)
            except Exception:  # noqa: BLE001 — la surveillance ne doit jamais tomber
                logger.exception("surveillance de jarvis.toml")

    t = threading.Thread(target=boucle, name="jarvis-config", daemon=True)
    _SURVEILLANT["fil"] = t
    t.start()


# ── Vue pour l'interface ─────────────────────────────────────────────────────────────────────────────────────────────


def vue(masquer_prive: bool = False) -> dict[str, Any]:
    """Le schéma et les valeurs, rangés comme la page Paramètres (sans aucun secret : secrets.etats() à part)."""
    recharger_si_change()
    sections = []
    for s in SECTIONS:
        items = []
        for r in reglages(s.id):
            v, src = _effectif(r)
            items.append({
                "cle": r.cle, "type": r.type, "libelle": r.libelle, "aide": r.aide,
                "valeur": ("•••" if (masquer_prive and r.prive and v not in (None, "", [])) else v),
                "defaut": r.defaut, "min": r.min, "max": r.max, "choix": list(r.choix),
                "source": src, "redemarrage": r.redemarrage, "verrou": r.verrou,
                "masque": bool(masquer_prive and r.prive), "a_redemarrer": a_redemarrer(r.id), "variable": r.env,
            })
        sections.append({"id": s.id, "titre": s.titre, "groupe": s.groupe, "aide": s.aide, "reglages": items})
    return {"groupes": [{"id": g, "titre": t} for g, t in GROUPES], "sections": sections,
            "fichier": "~/.config/jarvis/jarvis.toml" if not os.environ.get("JARVIS_CONFIG") else chemin().name,
            "existe": fichier_existe()}


# ── Migration (une fois) ─────────────────────────────────────────────────────────────────────────────────────────────
_CORE = Path(__file__).resolve().parents[3]


def env_par_defaut() -> Path:
    return _CORE / ".env"


def dropins_par_defaut() -> Path:
    return Path.home() / ".config/systemd/user/jarvis-core.service.d"


def lire_dotenv(p: Path) -> dict[str, str]:
    if not p.is_file():
        return {}
    try:
        from dotenv import dotenv_values

        return {k: v for k, v in dotenv_values(p).items() if v is not None}
    except ImportError:
        out = {}
        for ligne in p.read_text(encoding="utf-8").splitlines():
            ligne = ligne.strip()
            if ligne and not ligne.startswith("#") and "=" in ligne:
                k, v = ligne.removeprefix("export ").split("=", 1)
                out[k.strip()] = v.strip().strip("'\"")
        return out


def lire_dropins(dossier: Path) -> list[tuple[Path, dict[str, str]]]:
    """[(fichier, {VAR: valeur})] des `Environment=` des drop-ins systemd, dans l'ordre où systemd les applique."""
    import shlex

    out = []
    if not dossier.is_dir():
        return out
    for f in sorted(dossier.glob("*.conf")):
        vals: dict[str, str] = {}
        for ligne in f.read_text(encoding="utf-8", errors="replace").splitlines():
            ligne = ligne.strip()
            if not ligne.startswith("Environment="):
                continue
            try:
                morceaux = shlex.split(ligne[len("Environment="):])
            except ValueError:
                continue
            for m in morceaux:
                if "=" in m:
                    k, v = m.split("=", 1)
                    vals[k] = v
        out.append((f, vals))
    return out


def migrer(env_fichier: Path | None = None, dropins: Path | None = None, environ: dict[str, str] | None = None,
           *, ecrire: bool = False) -> dict[str, Any]:
    """Lit l'état effectif (core/.env, drop-ins systemd, environnement) et prépare jarvis.toml. Rapport :
    repris, conflits (avec la valeur choisie et pourquoi), égaux au défaut, techniques, secrets, inconnus, lignes à
    retirer des drop-ins. N'écrit que si `ecrire` ; ne modifie jamais .env ni les drop-ins."""
    from jarvis_core.socle.config import secrets as _secrets

    env_fichier = env_fichier or env_par_defaut()
    dropins = dropins or dropins_par_defaut()
    environ = dict(os.environ if environ is None else environ)
    dotenv = lire_dotenv(env_fichier)
    sources: list[tuple[str, float, dict[str, str]]] = []      # (nom, mtime, valeurs)
    if dotenv:
        sources.append((str(env_fichier.name if env_fichier.parent == _CORE else env_fichier), env_fichier.stat().st_mtime, dotenv))
    for f, vals in lire_dropins(dropins):
        sources.append((f.name, f.stat().st_mtime, vals))
    env_jarvis = {k: v for k, v in environ.items() if k.startswith("JARVIS_") or k in _secrets.NOMS}
    if env_jarvis:
        sources.append(("environnement", 0.0, env_jarvis))

    rapport: dict[str, Any] = {"repris": [], "conflits": [], "techniques": [], "secrets": [],
                               "inconnues": [], "dropins_a_retirer": [], "invalides": [], "deja": [], "ecrit": False}
    vus: dict[str, list[tuple[str, float, str]]] = {}
    for nom, mt, vals in sources:
        for k, v in vals.items():
            vus.setdefault(k, []).append((nom, mt, v))

    a_ecrire: dict[str, Any] = {}
    existant = _lire() if fichier_existe() else {}
    for var, occ in sorted(vus.items()):
        if var in _secrets.NOMS or var in _secrets.ALIAS:
            rapport["secrets"].append(var)
            continue
        if var in TECHNIQUES:
            rapport["techniques"].append(var)
            continue
        r = _PAR_ENV.get(var)
        if r is None:
            if var.startswith("JARVIS_"):
                rapport["inconnues"].append(var)
            continue
        for nom, _, _ in occ:
            if nom.endswith(".conf"):
                rapport["dropins_a_retirer"].append(f"{nom} : {var}")
        valeurs_typees = []
        for nom, mt, brut in occ:
            try:
                valeurs_typees.append((nom, mt, normaliser(r, brut, strict=False)))
            except Invalide as exc:
                rapport["invalides"].append(f"{var} ({nom}) : {exc}")
        if not valeurs_typees:
            continue
        distinctes = []
        for _, _, v in valeurs_typees:
            if not any(_egal(r, v, d) for d in distinctes):
                distinctes.append(v)
        # La plus récente l'emporte (fichier modifié en dernier) ; l'environnement du shell ne vaut qu'en dernier recours.
        choisie_nom, _, choisie = max(valeurs_typees, key=lambda x: x[1])
        pourquoi = ""
        if len(distinctes) > 1:
            pourquoi = f"la plus récente ({choisie_nom})"
        if any(_egal(r, choisie, p) for p in r.perimes):
            detail = " ; ".join(f"{n} {montrer_valeur(r, v)}" for n, _, v in valeurs_typees)
            rapport["conflits"].append(f"{r.id} ({var}) : {detail} contre le défaut du code {montrer_valeur(r, r.defaut)} — "
                                       f"{montrer_valeur(r, choisie)} est une valeur périmée, {montrer_valeur(r, r.defaut)} retenu")
            choisie = r.defaut
        elif pourquoi:
            detail = " ; ".join(f"{n} {montrer_valeur(r, v)}" for n, _, v in valeurs_typees)
            rapport["conflits"].append(f"{r.id} ({var}) : {detail} — {montrer_valeur(r, choisie)} retenu, {pourquoi}")
        if r.id in existant:
            rapport["deja"].append(f"{r.id} = {montrer_valeur(r, existant[r.id])} (déjà dans jarvis.toml, gardé)")
            continue
        # Écrit même égal au défaut : le TOML le prend en main, un drop-in oublié ne l'emportera plus.
        a_ecrire[r.id] = choisie
        egal = " (= défaut)" if _egal(r, choisie, r.defaut) else ""
        rapport["repris"].append(f"{r.id} = {montrer_valeur(r, choisie)}{egal}  ← {var}")
    rapport["dropins_a_retirer"] = sorted(dict.fromkeys(rapport["dropins_a_retirer"]))
    if ecrire and a_ecrire:
        with _VERROU:
            recharger_si_change()
            avant = dict(_ETAT["valeurs"])
            _ecrire(a_ecrire)
            for i, v in a_ecrire.items():
                r = _PAR_ID[i]
                _journaliser(r, avant.get(i, r.defaut) if avant.get(i) is not None else r.defaut,
                             r.defaut if v is None else v, "migration")
        rapport["ecrit"] = True
    rapport["chemin"] = str(chemin())
    return rapport


def _imprimer_rapport(rap: dict[str, Any], ecrire: bool) -> None:
    def bloc(titre: str, lignes: Iterable[str]) -> None:
        lignes = list(lignes)
        if lignes:
            print(f"\n{titre} ({len(lignes)})")
            for l in lignes:
                print(f"  - {l}")

    print(f"Migration vers {rap['chemin']} — {'ÉCRITURE' if ecrire else 'à blanc (rien n’est écrit ; --ecrire pour écrire)'}")
    bloc("Repris", rap["repris"])
    bloc("Conflits (valeur retenue et pourquoi)", rap["conflits"])
    bloc("Déjà dans jarvis.toml", rap["deja"])
    bloc("Valeurs illisibles", rap["invalides"])
    bloc("Secrets (python -m jarvis_core.socle.config.secrets migrer)", rap["secrets"])
    bloc("Techniques, restent des variables d'environnement", rap["techniques"])
    bloc("Inconnues du schéma (lues par aucun code ?)", rap["inconnues"])
    bloc("Lignes des drop-ins systemd à retirer une fois le TOML écrit", rap["dropins_a_retirer"])
    if ecrire:
        print("\nÉcrit." if rap["ecrit"] else "\nRien à écrire.")


def main(argv: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(prog="python -m jarvis_core.socle.config.config", description="Configuration unique de Jarvis.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("migrer", help="reprendre core/.env et les drop-ins systemd dans jarvis.toml (une fois)")
    g = m.add_mutually_exclusive_group()
    g.add_argument("--a-blanc", action="store_true", default=True, help="ne rien écrire (par défaut)")
    g.add_argument("--ecrire", action="store_true", help="écrire jarvis.toml")
    m.add_argument("--env", type=Path, default=None, help="fichier .env (défaut core/.env)")
    m.add_argument("--dropins", type=Path, default=None, help="dossier des drop-ins (défaut ~/.config/systemd/user/jarvis-core.service.d)")
    sub.add_parser("montrer", help="les valeurs en vigueur (fichier ou défaut)")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="[%(name)s] %(message)s")
    if a.cmd == "migrer":
        rap = migrer(a.env, a.dropins, ecrire=a.ecrire)
        _imprimer_rapport(rap, a.ecrire)
        return 0
    for s in SECTIONS:
        print(f"[{s.id}]  {s.titre}")
        for r in reglages(s.id):
            v = get(r.id)
            print(f"  {r.cle:<28} {montrer_valeur(r, v):<30} {'(fichier)' if ecrit(r.id) else ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
