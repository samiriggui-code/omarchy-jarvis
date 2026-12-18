# Satellite salon — Raspberry Pi `jarvis-salon.local`

Le Pi est les oreilles, la bouche et la caméra du salon, et les mains sur le Freebox Player.
Le cerveau reste sur le poste Omarchy (Core `:8766`). Runtime Pi : `/opt/jarvis/pi-salon/` + systemd.

| Fichier | Rôle |
|---|---|
| `jarvis_ear.py` / `jarvis-ear.service` | HTTP `:8767` — « hey_jarvis » (openWakeWord) puis envoi au Core, lecture des WAV sur le jack, ADB Freebox |
| `jarvis_cam.py` / `jarvis-cam.service` | MJPEG `:8768` (`/stream.mjpg`) |
| `jarvis_device_announce.py` / `jarvis-device-announce.service` | S'inscrit au Core (`pi-salon`), signe de vie toutes les 45 s |
| `test_push_beep.py` | Test de la bouche depuis le Core |

## Circuits

```
Oreilles : Pi « hey jarvis » → POST http://jarvis-core.local:8766/v1/salon/utterance.json
           → Core : STT → commandes instantanées ou cerveau → TTS
Bouche   : Core → POST http://jarvis-salon.local:8767/v1/play.json → aplay (jack)
Freebox  : Core → POST http://jarvis-salon.local:8767/v1/player.json → adb freebox-player.local:5555
Présence : Pi → POST http://jarvis-core.local:8766/v1/devices/…
```

Toutes les requêtes portent `Authorization: Bearer <JARVIS_SALON_TOKEN>`. Le même jeton est
dans `core/.env` (poste) et dans `/etc/jarvis/salon.env` (Pi), jamais dans git. Sans jeton,
le Core refuse d'écouter sur le LAN et reste en local.

## Côté poste Omarchy

- `core/.env` : bloc `JARVIS_SALON_*` (voir `omarchy/env.example`).
- Pare-feu : `sudo ufw allow from jarvis-salon.local to any port 8766 proto tcp`
- Adresses fixes conseillées (bail DHCP réservé dans la Freebox) : poste .187, Pi .158.

## Installer / mettre à jour le Pi

```bash
scp jarvis_*.py *.service pi@jarvis-salon.local:/tmp/
ssh pi@jarvis-salon.local
sudo mkdir -p /opt/jarvis/pi-salon /etc/jarvis
sudo cp /tmp/jarvis_*.py /opt/jarvis/pi-salon/
sudo cp /tmp/jarvis-*.service /etc/systemd/system/
echo "JARVIS_SALON_TOKEN=<jeton de core/.env>" | sudo tee /etc/jarvis/salon.env >/dev/null
sudo chmod 640 /etc/jarvis/salon.env && sudo chgrp pi /etc/jarvis/salon.env
sudo systemctl daemon-reload
sudo systemctl enable --now jarvis-ear jarvis-cam jarvis-device-announce
# wake (une fois) : pip3 install --break-system-packages --no-deps openwakeword
#                   + onnxruntime numpy scipy scikit-learn tqdm, puis modèles hey_jarvis
```

Vérifier : `curl http://jarvis-salon.local:8767/health` doit montrer `"core": "http://jarvis-core.local:8766"`.
