"""Phase 2 — handlers WS."""
from __future__ import annotations

import json
import os
import logging
import re
from typing import Any

logger = logging.getLogger("jarvis.core")

from jarvis_core.socle.securite.policy import RiskLevel
from ...ws.routes import _SalonNullWs


class ChatHandlerMixin:

    async def handle_salon_utterance(self, data: dict[str, Any]) -> dict[str, Any]:
        """WAV du Pi → STT → même pipeline chat que le HUD (sans client WS)."""
        b64 = str(data.get("audio_b64") or "")
        filename = str(data.get("filename") or "salon.wav")
        if not b64:
            return {"ok": False, "error": "audio_b64 manquant"}
        language = data.get("language") or "fr"
        result: dict[str, Any] = {"ok": False, "reason": "voicebox_unavailable"}
        if self.voice is not None:
            result = await self.voice.transcribe(b64, filename=filename, language=language)
        if result.get("reason") == "voicebox_unavailable":
            # Voicebox éteint (JARVIS_VOICEBOX=0) : même STT que le micro du bureau (Scribe).
            import base64

            from ....boucle.transcription import transcribe as scribe

            try:
                result = {"ok": True, "text": await scribe(base64.b64decode(b64), language)}
            except Exception as exc:  # noqa: BLE001
                result = {"ok": False, "error": str(exc)[:200], "reason": "stt_error"}
        text = (result.get("text") or "").strip() if result.get("ok") else ""
        if not text:
            return {
                "ok": bool(result.get("ok")),
                "text": "",
                "error": result.get("error") or "silence",
                "reason": result.get("reason"),
            }

        # Garde anti-télé : wake Pi (`woken=true`) OU « Jarvis » dans la phrase.
        woken = data.get("woken") is True
        has_name = bool(re.search(r"\b(hey\s+)?jarvis\b", text, flags=re.I))
        if not woken and not has_name:
            logger.info("salon IGNORÉ (pas de wake) · « %s »", text[:48])
            return {"ok": True, "text": text, "ignored": True, "reason": "no_wake"}

        logger.info("salon · « %s »", text[:80])
        # Garde unique (étape 6B) : un satellite (Pi du salon) ou la tablette est un APPAREIL, origine fixée à l'entrée.
        from jarvis_core import canaux

        canaux.entrer(canaux.adaptateurs.satellite(data.get("source")))   # chaîne des canaux (8c), comme avant
        sink = _SalonNullWs()
        # Réponse audio → device qui a parlé (discovery `audio.output`).
        self._salon_turn = True
        self._tts_output_device_id = str(
            data.get("device_id") or data.get("deviceId") or "pi-salon"
        ).strip() or "pi-salon"
        try:
            # Même raccourci que le micro du bureau : « mets Netflix sur la télé du
            # salon » s'exécute sans l'IA, la réplique repart vers le jack.
            from ....desktop.fastpath import try_fast

            said = await try_fast(text)
            if said and said.startswith("§"):      # réplique préenregistrée : on la redit en clair
                said = {"mission_dev_music_stop": "Je coupe la musique.",
                        "mission_dev_music_resume": "Je relance la musique."}.get(said[1:], "C'est fait.")
            if said:
                await self.speak(said)
            else:
                await self.handle_user_chat(sink, text)
        finally:
            self._salon_turn = False
            self._tts_output_device_id = None
        return {"ok": True, "text": text}
    async def handle_user_chat(self, ws: Any, text: str) -> None:
        if getattr(self, "_salon_turn", False):
            # Tour du satellite : la sortie est déjà le Pi qui a parlé (fixée et effacée par handle_salon_utterance).
            await self._handle_user_chat_body(ws, text)
            return
        self._bind_output_route(ws)
        try:
            await self._handle_user_chat_body(ws, text)
        finally:
            self._clear_output_route()

    async def _handle_user_chat_body(self, ws: Any, text: str) -> None:
        from ....auth.profiles import load_hud_preferences, resolve_user_id, save_hud_preferences
        from ....capabilities import match_intent
        from jarvis_core.socle.langue.locale import resolve_reply_language, system_prompt_language
        from ....personality import LLMCallMode, PersonalityRequest, SpeakerEntity, resolve_personality

        # ── Commande avant conversation ──────────────────────────────────────
        #
        # « Jarvis, allume le salon » partait droit dans la complétion, évaluée
        # `action="chat", risk=INFO`. La phrase était donc jugée au risque d'une
        # question, alors qu'elle demande d'agir sur la maison. Aucune lampe ne
        # s'allumait — mais le jour où le pont a existé, c'est ce chemin-là qui
        # aurait contourné la Policy.
        #
        # Une phrase reconnue emprunte maintenant EXACTEMENT le chemin d'un clic
        # sur la tuile, à son vrai niveau de risque. `match_intent` refuse de
        # deviner en cas d'ambiguïté : dans le doute, la phrase reste une
        # conversation, ce qui est le repli sûr.

        # Écho micro de nos propres phrases de lock/veille / interim (STT pendant TTS).
        # Poste bureau : pas d'écho à filtrer (même raison qu'en dessous) — ce filtre jetait « continue de travailler
        # sur IchiVol » ou « dis à bientôt à ma fille », sans un mot.
        _echo = " ".join(text.lower().replace("'", " ").split())
        if not os.environ.get("JARVIS_DESKTOP") and any(
            marker in _echo
            for marker in (
                "verrouillage automatique",
                "inactivité détectée",
                "inactivite detectee",
                "mise en veille des systèmes",
                "mise en veille des systemes",
                "session verrouillée",
                "session verrouillee",
                "déconnexion effectuée",
                "deconnexion effectuee",
                "à bientôt",
                "a bientot",
                # Interim Hermes (2026-08-16) : réentendu → fausse « suite recherche ».
                "continue de travailler",
                "prend un peu plus",
                "temps que prévu",
                "temps que prevu",
            )
        ) and any(
            w in _echo
            for w in (
                "verrouill", "veille", "session", "déconnexion", "deconnexion",
                "bientôt", "bientot", "travailler", "prévu", "prevu",
            )
        ):
            logger.info("phrase IGNORÉE (écho TTS lock/veille/interim) · « %s »", text[:48])
            return

        # Écho micro générique — le HUD n'a pas d'annulation d'écho acoustique
        # matérielle : sans ça, le micro réentend N'IMPORTE QUELLE parole de
        # JARVIS (annonces de boot comprises, pas seulement lock/veille
        # ci-dessus) et la re-transcrit comme une commande. Incident constaté
        # (2026-08-15) : « Noyau cognitif en ligne… » réentendu a interrompu
        # une séquence de boot en cours. Généralise le garde ci-dessus à tout
        # texte réellement parlé récemment (`orchestrator_speech.py`), sans
        # liste de phrases à maintenir à la main.
        # Poste bureau : l'écoute ne reprend qu'APRÈS la voix (réveil + fenêtre de
        # suite), il n'y a pas d'écho à filtrer — et ce filtre par mots communs
        # jetait les réponses courtes d'un enfant (« on commence la fiche »).
        if not os.environ.get("JARVIS_DESKTOP") and self.is_echo_of_recent_speech(text):
            logger.info("phrase IGNORÉE (écho TTS générique) · « %s »", text[:48])
            return

        # Poste bureau + cerveau agent : l'agent a ses propres outils (bureau,
        # web). Les intents du NUC (Plex, HA, salon) n'ont rien à piloter ici
        # et volaient des phrases comme « mets le volume à 30 ».
        from ....brain import agent_brain_enabled

        agent_only = agent_brain_enabled() and os.environ.get("JARVIS_AGENT_ONLY", "1") == "1"

        if not agent_only and (cap := match_intent(text)):
            logger.info("phrase ROUTÉE · « %s » → %s", text[:48], cap.intent)
            await ws.send(json.dumps(self.cmd("set_orb_state", state="thinking")))
            await self._open_intent(ws, cap, text)
            return

        # Filet déterministe recherche — entre triggers exacts et sémantique
        # (LLM). Attrape les formulations larges (« cherche la météo »,
        # « recherche sur github ») qu'une liste de triggers exacts rate.
        from ....chat_research_route import looks_like_web_search

        if not agent_only and looks_like_web_search(text):
            from ....capabilities import for_intent

            if (web_cap := for_intent("web.search")) is not None:
                logger.info("phrase ROUTÉE (filet recherche) · « %s » → web.search", text[:48])
                await ws.send(json.dumps(self.cmd("set_orb_state", state="thinking")))
                await self._open_intent(ws, web_cap, text)
                return

        # ── Chat libre ───────────────────────────────────────────────────────
        # Ordre Gateway : triggers → recherche → sémantique → Provider Manager.
        from ....gateway import semantic_routing_enabled

        if not agent_only and semantic_routing_enabled():
            from ....capability_routing import resolve_semantic_route

            routing_context_note = ""
            role_for_routing = self._session_role(ws)
            routing = await resolve_semantic_route(text, orch=self, role=role_for_routing)
            if routing.action == "use_capability" and routing.capability:
                from ....capabilities import for_intent as _for_intent_routed

                routed_cap = _for_intent_routed(routing.capability)
                if routed_cap is not None:
                    logger.info(
                        "phrase ROUTÉE (sémantique) · « %s » → %s · confiance=%.2f",
                        text[:48], routed_cap.intent, routing.confidence,
                    )
                    await ws.send(json.dumps(self.cmd("set_orb_state", state="thinking")))
                    await self._open_intent(ws, routed_cap, text)
                    return
            else:
                logger.info(
                    "phrase NON ROUTÉE (sémantique) · « %s » → chat · %s",
                    text[:48], routing.reason[:80],
                )
                routing_context_note = (
                    " [Contexte système : les capacités JARVIS disponibles ont déjà "
                    "été évaluées pour cette demande ; aucune n'était appropriée. Ne "
                    "prétends jamais ignorer tes outils — dis simplement que tu n'as "
                    "pas de fonction dédiée pour ça.]"
                )
        else:
            routing_context_note = ""

        # « root » comme NOM DE COMPTE (« utilisateur root », « en root », « root@… ») n'est pas une action : la phrase
        # « configure l'accès au Pi, utilisateur root » était refusée avant même d'atteindre le cerveau (12/10). Les
        # vrais gestes (rm -rf, format, shutdown…) restent refusés ; les actions sur le Pi passent par le mot de passe.
        texte_regle = re.sub(r"(?i)\b(?:utilisateur|user|login|compte|identifiant|nom d'utilisateur|en|as)\s*:?\s+root\b|\broot@",
                             "<compte>", text)
        decision = self.policy.evaluate(action="chat", text=texte_regle, risk=RiskLevel.INFO)
        if not decision.allowed:
            logger.info("phrase REFUSÉE par la Policy Engine · « %s »", texte_regle[:60])
        await ws.send(json.dumps(self.cmd("set_orb_state", state="thinking")))

        if not decision.allowed:
            refusal = decision.reason or "Action refusée par la Policy Engine."
            await ws.send(
                json.dumps(
                    self.cmd("display_notification", message=refusal, duration=4.0)
                )
            )
            if getattr(self, "_texte_seul", False) or getattr(ws, "texte_seul", False):   # téléphone, voix Pipecat
                await ws.send(json.dumps({"type": "tts_skipped", "reason": "telephone" if getattr(self, "_texte_seul", False) else "voix_pipecat", "text": refusal}))
                return
            ev = await self.speak(refusal, user_id=self._session_user_id(ws) or "local")
            await ws.send(json.dumps(ev))
            if ev.get("type") == "tts_skipped":
                await ws.send(json.dumps(self.cmd("set_orb_state", state="idle")))
            return

        uid = self._session_user_id(ws) or "local"
        prefs = load_hud_preferences(uid) or {}
        locale = prefs.get("locale") if isinstance(prefs.get("locale"), dict) else {}
        lang_res = resolve_reply_language(locale=locale, utterance=text)
        # Poste bureau (famille, enfants) : français sauf demande explicite
        # (« passe en anglais ») — la détection automatique prenait
        # « Papa ? Papa ! » pour de l'anglais.
        # Mode Friday (`langue.json` = en) : ne pas forcer le français, sinon le
        # repli (Mistral, Grok…) répond en français alors que la voix est EN.
        from jarvis_core.socle.langue.lang import english as _friday_en

        if _friday_en():
            lang_res = {**lang_res, "language": "en", "voicePreset": "jarvis_en", "stickyUpdate": None}
        elif os.environ.get("JARVIS_DESKTOP") and not lang_res.get("switchAck"):
            lang_res = {**lang_res, "language": "fr", "stickyUpdate": None}
        reply_lang = lang_res["language"]

        # Sticky « passe en anglais » → persist
        if lang_res.get("stickyUpdate"):
            next_locale = {
                **locale,
                "stickyLanguage": lang_res["stickyUpdate"],
                "mode": "sticky",
            }
            prefs = {**prefs, "locale": next_locale, "userId": resolve_user_id(uid)}
            save_hud_preferences(uid, prefs)

        await ws.send(json.dumps({
            "type": "locale_resolved",
            "user_id": uid,
            "language": reply_lang,
            "voicePreset": lang_res.get("voicePreset"),
            "detected": lang_res.get("detected"),
            "switchAck": bool(lang_res.get("switchAck")),
        }))

        say_ctx = self._say_context(ws)
        bindings = say_ctx.get("bindings") if isinstance(say_ctx.get("bindings"), dict) else {}
        personality = resolve_personality(
            PersonalityRequest(
                speaker=SpeakerEntity.JARVIS,
                user_role=self._session_role(ws),
                language=reply_lang,
                context=LLMCallMode.NARRATIVE,
                address=say_ctx.get("address"),
                title=bindings.get("titre"),
                user_name=bindings.get("user"),
            )
        )
        # Contexte mémoire foyer — lecture seule (recherche), jamais d'écriture
        # depuis le chat libre. « Un LLM ne produit jamais » la décision
        # d'enregistrer (cf. orchestrator_lifecycle.py) : ça reste vrai ici,
        # cette recherche ne fait QUE lire ce qui existe déjà.
        memory_context_note = ""
        try:
            from ....memory.service import jarvis_memory_search

            mem_result = jarvis_memory_search({
                "query": text,
                "user_id": uid,
                "role": self._session_role(ws) or "user",
                "limit": 3,
            })
            # Seulement les souvenirs VRAIMENT liés : sans rapport, la recherche rend quand même les 3 mêmes au score
            # plancher (0,2) — « Policy Engine » revenait à chaque phrase et Jarvis finissait par en parler.
            hits = [h for h in (mem_result.get("hits") or []) if float(h.get("score") or 0) >= 0.3] if mem_result.get("ok") else []
            if hits:
                snippets = "; ".join(
                    f"«{h.get('title') or h.get('snippet') or ''}»" for h in hits if h.get("title") or h.get("snippet")
                )
                if snippets:
                    memory_context_note = (
                        f" [Mémoire foyer — éléments passés possiblement liés : {snippets}. "
                        "Utilise-les seulement s'ils sont vraiment pertinents à la demande "
                        "actuelle ; ne les invente jamais s'ils sont absents ; ne les récite "
                        "pas mot pour mot, intègre-les naturellement.]"
                    )
        except Exception as exc:  # noqa: BLE001
            logger.debug("recherche mémoire ignorée : %s", exc)

        prompt = (
            f"{system_prompt_language(reply_lang)}{routing_context_note}{memory_context_note} "
            f"L'utilisateur dit : {text}"
        )
        structured = await self.providers.complete_structured(
            prompt,
            call_mode=LLMCallMode.NARRATIVE,
            personality=personality,
        )
        speech = structured["speech"]
        logger.info(
            "chat libre · provider=%s · composant=%s · « %s » → %d car.",
            self.providers.current_mode(),
            structured["component"],
            text[:48],
            len(speech or ""),
        )
        await ws.send(json.dumps(self.cmd("set_orb_state", state="speaking")))
        await ws.send(
            json.dumps(self.cmd(
                "display_notification",
                message=speech,
                duration=5.0,
            ))
        )
        await ws.send(json.dumps({
            "type": "chat_reply",
            "text": speech,
            "language": reply_lang,
            "voicePreset": lang_res.get("voicePreset"),
        }))

        component = structured["component"]
        props = structured["props"]
        if component == "ImageViewer":
            from jarvis_core.socle.moteur.providers import verify_image_url

            src = str(props.get("src") or "")
            if not await verify_image_url(src):
                logger.warning("ImageViewer refusé — URL invalide/injoignable · %s", src[:120])
                component = "ResultPanel"
                props = {"title": "Jarvis", "body": speech, "source": "chat", "items": []}

        # Agentic UI — carte visible en plus de la voix, composant choisi par
        # le LLM (ResultPanel/DataTable/ImageViewer/ChartCard). Réutilise la
        # tuile `reach` (déjà au catalogue HUD) — pas de tuile "assistant"
        # dédiée pour l'instant, fast-follow si besoin. `_publish_component_surface`
        # avale ses propres échecs (catalogue absent, document refusé) :
        # jamais de risque de casser la voix/le chat_reply au-dessus.
        await self._publish_component_surface(
            "reach",
            component=component,
            props=props,
        )

        if getattr(self, "_texte_seul", False) or getattr(ws, "texte_seul", False):
            # Tour du téléphone (telephone.py) ou de la voix Pipecat (boucle/pipecat/prise.py, état de la connexion) :
            # la réponse est partie en texte, le Core ne dit rien.
            await ws.send(json.dumps({"type": "tts_skipped", "reason": "telephone" if getattr(self, "_texte_seul", False) else "voix_pipecat", "text": speech}))
            return

        # Parole anticipée (boucle/parole_anticipee.py) : le début de la réponse est déjà dit, phrase par phrase, pendant qu'elle
        # s'écrivait ; il ne reste à dire que la fin, par le chemin habituel (fin de voix, suite, orbe).
        a_dire = speech
        from ....boucle import parole_anticipee as phrases

        if phrases.courante is not None:
            a_dire = await phrases.courante.terminer(speech)
            if not a_dire.strip():
                a_dire = speech if not phrases.courante.a_parle else ""
        if not a_dire.strip():
            await ws.send(json.dumps({"type": "tts_skipped", "reason": "deja_dit", "text": speech}))
            await ws.send(json.dumps(self.cmd("set_orb_state", state="idle")))
            return

        # TTS voicebox. L'orbe repasse en standby sur le vrai `voice/playback
        # end` renvoyé par le HUD — plus de sleep(0.4) à l'aveugle.
        ev = await self.speak(
            a_dire,
            user_id=uid,
            language=reply_lang,
            preset=lang_res.get("voicePreset"),
            speaker_entity=personality.speaker_entity.value,
            voice_instruct=personality.voice_instruct,
            voice_personality=personality.voice_personality,
        )
        await ws.send(json.dumps(ev))
        if ev.get("type") == "tts_skipped":
            await ws.send(json.dumps(self.cmd("set_orb_state", state="idle")))
    async def handle_chat(self, ws: Any, data: dict[str, Any]) -> None:
        if data.get("event") != "chat":
            return
        from jarvis_core import canaux

        canaux.entrer(canaux.adaptateurs.hud())      # garde unique (6B), chaîne des canaux (8c) : tapé dans l'interface
        await self.handle_user_chat(ws, str(data.get("text", "")))
