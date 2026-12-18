"""La santé du ProDesk, surveillée par le veilleur (14/10, cahier des charges §5.2) : ce qui doit remonter sur le téléphone.

Chaque contrôle compare l'état à celui d'avant et ne PUBLIE qu'un changement (`evenements.publier`) : passage en alerte
(priorité 4, téléphone), puis retour à la normale (priorité 3, envoyé aussi au téléphone puisque l'alerte y était).
Rien n'est publié tant que tout va bien. Lecture seule : aucun contrôle ne relance ni ne modifie quoi que ce soit ; un
service tombé est une QUESTION (« je le relance ? », boutons Oui / Non), et c'est le cerveau qui agit après le « oui ».

  - température du processeur (capteur coretemp / k10temp / x86_pkg_temp) : alerte au-dessus de
    `JARVIS_ALERTE_TEMP` (90 °C) deux contrôles de suite, retour sous le seuil moins 10 °C ;
  - disque (/ et /home) : alerte au-delà de `JARVIS_ALERTE_DISQUE` % (90), priorité 5 au-delà de 97 % ;
  - mémoire disponible sous `JARVIS_ALERTE_MEMOIRE` % (5) deux contrôles de suite ;
  - services : ceux de `JARVIS_SERVICES_SURVEILLES` (utilisateur) et `JARVIS_SERVICES_SYSTEME` (système), s'ils
    étaient actifs au premier contrôle (un service qu'on n'utilise pas ne déclenche rien), deux contrôles de suite.

`resume()` donne l'état en une ligne pour le rapport du soir (température max du jour comprise).
"""
from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

SERVICES_UTILISATEUR = "jarvis-interface,jarvis-whatsapp,jarvis-artifacts,jarvis-mdns,autark"
SERVICES_SYSTEME = "tailscaled,sshd"


def _env_float(nom: str, defaut: float) -> float:
    try:
        return float(os.environ.get(nom, defaut))
    except ValueError:
        return defaut


def temperature() -> float | None:
    """Température du processeur en °C (le capteur « Package » s'il existe), ou None."""
    for hw in sorted(Path("/sys/class/hwmon").glob("hwmon*")):
        try:
            nom = (hw / "name").read_text().strip()
        except OSError:
            continue
        if nom not in ("coretemp", "k10temp", "zenpower", "cpu_thermal"):
            continue
        valeurs: list[float] = []
        for entree in sorted(hw.glob("temp*_input")):
            try:
                v = int(entree.read_text()) / 1000
            except (OSError, ValueError):
                continue
            label = entree.with_name(entree.name.replace("_input", "_label"))
            try:
                if label.read_text().strip().startswith(("Package", "Tctl", "Tdie")):
                    return v
            except OSError:
                pass
            valeurs.append(v)
        if valeurs:
            return max(valeurs)
    for zone in Path("/sys/class/thermal").glob("thermal_zone*"):
        try:
            if (zone / "type").read_text().strip() == "x86_pkg_temp":
                return int((zone / "temp").read_text()) / 1000
        except (OSError, ValueError):
            continue
    return None


def memoire_disponible_pct() -> float | None:
    try:
        info = dict(l.split(":", 1) for l in Path("/proc/meminfo").read_text().splitlines() if ":" in l)
        total = int(info["MemTotal"].split()[0])
        dispo = int(info["MemAvailable"].split()[0])
    except (OSError, KeyError, ValueError):
        return None
    return 100.0 * dispo / total if total else None


def disques() -> dict[str, float]:
    """Point de montage → % utilisé (un même disque n'est compté qu'une fois, même en sous-volumes)."""
    vus: set[tuple[int, int]] = set()
    res: dict[str, float] = {}
    for point in ("/", str(Path.home())):
        try:
            u = shutil.disk_usage(point)
        except OSError:
            continue
        if (u.total, u.used) in vus:                 # sous-volumes btrfs : même disque, st_dev différent
            continue
        vus.add((u.total, u.used))
        res[point] = 100.0 * u.used / u.total if u.total else 0.0
    return res


def service_actif(nom: str, *, utilisateur: bool) -> bool | None:
    cmd = ["systemctl", *(["--user"] if utilisateur else []), "is-active", nom]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() == "active"


def _liste(nom: str, defaut: str) -> list[str]:
    return [s.strip() for s in os.environ.get(nom, defaut).split(",") if s.strip()]


class Sante:
    """L'état d'avant, pour ne publier que les changements."""

    def __init__(self) -> None:
        self.alertes: set[str] = set()               # clés en alerte (temp, memoire, disque:/, service:x)
        self.suspects: dict[str, int] = {}           # clé → contrôles de suite en anomalie (avant l'alerte)
        self.services: dict[str, bool] | None = None  # « nom|u » ou « nom|s » → surveillé (actif au départ)
        self.temp_max: tuple[str, float] = ("", 0.0)  # (jour, max)
        self.courbe: tuple[str, dict[int, float]] = ("", {})   # (jour, heure → température max de l'heure)
        self.derniere: dict[str, Any] = {}

    def _publier(self, type_: str, texte: str, priorite: int, cle: str, **donnees: Any) -> None:
        from .evenements import publier

        publier("prodesk", type_, texte, priorite=priorite, cle=f"prodesk|{cle}|{type_}", **donnees)

    def _basculer(self, cle: str, anomalie: bool, *, confirmations: int, alerte: tuple[str, str, int, dict],
                  retour: tuple[str, str]) -> None:
        """Anomalie `confirmations` fois de suite → alerte ; puis retour à la normale → message de retour."""
        if anomalie:
            self.suspects[cle] = self.suspects.get(cle, 0) + 1
            if cle not in self.alertes and self.suspects[cle] >= confirmations:
                self.alertes.add(cle)
                type_, texte, prio, donnees = alerte
                self._publier(type_, texte, prio, cle, **donnees)
        else:
            self.suspects.pop(cle, None)
            if cle in self.alertes:
                self.alertes.discard(cle)
                self._publier(retour[0], retour[1], 3, cle, telephone=True)

    def verifier(self) -> None:
        seuil_t = _env_float("JARVIS_ALERTE_TEMP", 90)
        t = temperature()
        if t is not None:
            jour = time.strftime("%Y-%m-%d")
            self.temp_max = (jour, max(t, self.temp_max[1]) if self.temp_max[0] == jour else t)
            if self.courbe[0] != jour:
                self.courbe = (jour, {})
            h = int(time.strftime("%H"))
            self.courbe[1][h] = max(t, self.courbe[1].get(h, 0.0))
            chaud = t >= seuil_t or ("temp" in self.alertes and t > seuil_t - 10)
            self._basculer("temp", chaud, confirmations=2,
                           alerte=("temperature", f"Le processeur du ProDesk chauffe : {t:.0f} °C (seuil {seuil_t:.0f}).",
                                   4, {}),
                           retour=("temperature_ok", f"La température du ProDesk est redescendue : {t:.0f} °C."))
        seuil_d = _env_float("JARVIS_ALERTE_DISQUE", 90)
        for point, pct in disques().items():
            nom = "le disque principal" if point == "/" else f"le disque {point}"
            plein = pct >= seuil_d or (f"disque:{point}" in self.alertes and pct >= seuil_d - 3)
            self._basculer(f"disque:{point}", plein, confirmations=1,
                           alerte=("disque", f"Sur le ProDesk, {nom} est plein à {pct:.0f} %.", 5 if pct >= 97 else 4, {}),
                           retour=("disque_ok", f"Sur le ProDesk, {nom} est revenu à {pct:.0f} %."))
        seuil_m = _env_float("JARVIS_ALERTE_MEMOIRE", 5)
        m = memoire_disponible_pct()
        if m is not None:
            self._basculer("memoire", m < seuil_m, confirmations=2,
                           alerte=("memoire", f"La mémoire du ProDesk est presque pleine : {m:.0f} % libre.", 4, {}),
                           retour=("memoire_ok", f"La mémoire du ProDesk est revenue à {m:.0f} % libre."))
        self._verifier_services()
        self.derniere = {"temp": t, "disques": disques(), "memoire": m}

    def _verifier_services(self) -> None:
        cibles = [(n, True) for n in _liste("JARVIS_SERVICES_SURVEILLES", SERVICES_UTILISATEUR)]
        cibles += [(n, False) for n in _liste("JARVIS_SERVICES_SYSTEME", SERVICES_SYSTEME)]
        etats = {f"{n}|{'u' if u else 's'}": service_actif(n, utilisateur=u) for n, u in cibles}
        if self.services is None:                    # premier contrôle : on ne surveille que ce qui tourne
            self.services = {k: bool(v) for k, v in etats.items()}
            return
        for k, actif in etats.items():
            if not self.services.get(k) or actif is None:
                if actif:
                    self.services[k] = True          # démarré depuis : surveillé désormais
                continue
            nom, genre = k.split("|")
            portee = "" if genre == "u" else " (service du système)"
            self._basculer(f"service:{k}", not actif, confirmations=2,
                           alerte=("service_arrete",
                                   f"Le service {nom}{portee} s'est arrêté sur le ProDesk. Je le relance ?", 4,
                                   {"question": True, "service": nom, "utilisateur": genre == "u"}),
                           retour=("service_ok", f"Le service {nom} tourne de nouveau sur le ProDesk."))

    def resume(self) -> str:
        """L'état du ProDesk en une ligne (rapport du soir)."""
        d = self.derniere or {}
        morceaux = []
        if d.get("temp") is not None:
            mx = self.temp_max[1] if self.temp_max[0] == time.strftime("%Y-%m-%d") else d["temp"]
            morceaux.append(f"processeur {d['temp']:.0f} °C (max du jour {mx:.0f} °C)")
        for point, pct in (d.get("disques") or {}).items():
            morceaux.append(f"disque {point} {pct:.0f} %")
        if d.get("memoire") is not None:
            morceaux.append(f"mémoire libre {d['memoire']:.0f} %")
        en_alerte = sorted(self.alertes)
        etat = "en alerte : " + ", ".join(en_alerte) if en_alerte else "tout va bien"
        return f"ProDesk : {etat}" + (" ; " + ", ".join(morceaux) if morceaux else "") + "."


INSTANCE: Sante | None = None            # celle du veilleur (courbe et max du jour), pour l'outil journee


__all__ = ["INSTANCE", "Sante", "disques", "memoire_disponible_pct", "service_actif", "temperature"]
