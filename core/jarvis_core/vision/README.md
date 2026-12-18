# Vision / Face — MVP Core (§6.8)

## Stack

- **MediaPipe Face Mesh** — 468 landmarks → embedding normalisé (neutre, inter-oculaire)
- **OpenCV** — decode JPEG uniquement
- Algo stocké : `mediapipe_facemesh` (profils v3)

Seuil match cosine : `VERIFY_THRESHOLD = 0.88`.

Les profils `opencv_sface` (v2) sont ignorés — **ré-enrôlement** requis après migration.

## WS `type: holomat`

| Action | Effet |
|--------|--------|
| `status` | `holomat_status` + `algo: mediapipe_facemesh` |
| `face_enroll_begin` + **`user_id`** | reset buffer |
| `face_frame` + `mode` + `jpeg_b64` | `FACE_*` |
| `face_enroll_commit` | `users/<id>/face_profile` |

Contrat : `docs/architecture/FACE_AUTH_CONTRACT.md`.

Tout le pipeline (detect, enroll, verify, attestation) est **dans le Core**.
Le client (HUD futur, `ws_cli`, script) n'envoie que des **JPEG** — pas de landmarks côté client.

## Dépendances

```bash
pip install mediapipe opencv-python-headless
```

Python **3.10–3.12** recommandé (roue mediapipe). Sur 3.14+, installer un venv 3.12 pour le Core si besoin.

## Tests

```bash
  python -m jarvis_core._smoke_face_webcam
  python -m jarvis_core._smoke_face_webcam --ws   # + Core WS si actif
  python tools/face_smoke_serve.py               # viewer HTML webcam + mesh
python tools/ws_cli.py face --image photo.jpg
```

## Source de la caméra : PC ou satellite

`camera_source.py` décide d'où viennent les images des outils du cerveau (`camera_look`, `who_is_there`,
`face_enroll`, `camera_live`, `camera_scan`, `object_focus`) :

| `JARVIS_CAMERA_SOURCE` | Source |
|---|---|
| `local` | webcam USB du PC (`JARVIS_CAMERA_DEVICE`, `/dev/video0`) |
| `satellite` | flux MJPEG du Pi : port et chemin de sa capacité `camera.capture`, hôte de son annonce (`satellite.adresses()`) |
| `auto` (défaut) | la webcam du PC si le périphérique existe, sinon le satellite |

- `open_capture()` rend un objet au contrat de `cv2.VideoCapture` (`isOpened`, `read`, `release`). Les outils et la
  boucle `desktop/gestures_cam.py` ne savent pas d'où vient l'image.
- `SatelliteCapture` lit le flux dans un fil et ne garde que la dernière image : un lecteur lent ne prend pas de retard.
  Jeton : `JARVIS_SALON_TOKEN`, en en-tête seulement.
- Sur le satellite, le flux ne s'ouvre que le temps d'une prise de vue ou de la caméra en direct. Pas de gestes à
  distance, pas de flux permanent sur le Wi-Fi du Pi.
- Les messages d'erreur et les journaux ne disent que « la caméra du PC » ou « la caméra du satellite » : ni adresse,
  ni port, ni jeton.
- Test : `python -m jarvis_core.tests camera_source` (faux satellite, flux de vrais JPEG).

Pas encore branché sur le satellite : le signal de présence `face.presence`. Il naît des images que le HUD envoie
(`ws/handlers/holomat.py`) et aucune séquence ne l'attend aujourd'hui.

## Suite

Capture caméra locale Core (sans client WS) · service `jarvis-holomat` séparé · calibration Charuco.
