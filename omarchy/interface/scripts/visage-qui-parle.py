"""Prépare le visage pour qu'il parle : public/formes/visage-parle.{webp,bin,json}.

    core/.venv/bin/python omarchy/interface/scripts/visage-qui-parle.py <portrait de face, bouche fermée> <face_landmarker.task>

La tête est une grille en relief (visage-relief.bin, fait par visage-en-points.py) fendue le long de la bouche : la moitié du haut et celle du bas se
touchent quand elle est fermée, s'écartent quand il parle. Le .json donne les repères (lèvres, paupières, sourcils, menton) que Visage.tsx anime.
Repère : x vers la droite, y vers le bas, z vers l'œil, en demi-hauteurs d'image.
"""
import json
import sys
from pathlib import Path

import cv2
import mediapipe as mp
import numpy as np
from mediapipe.tasks.python import vision
from mediapipe.tasks.python.core.base_options import BaseOptions

F = Path(__file__).resolve().parents[1] / "public/formes"
im = cv2.imread(sys.argv[1])
H, W = im.shape[:2]
det = vision.FaceLandmarker.create_from_options(vision.FaceLandmarkerOptions(base_options=BaseOptions(model_asset_path=sys.argv[2]), num_faces=1))
L = np.array([[p.x * W, p.y * H] for p in det.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(im, cv2.COLOR_BGR2RGB))).face_landmarks[0]], np.float32)
cx, ech = L[:468, 0].mean(), H * 0.5
n = lambda p: [round(float((p[0] - cx) / ech), 4), round(float((p[1] - H * 0.49) / ech), 4)]  # noqa: E731
gx0, gx1 = int(cx - 0.62 * H), int(cx + 0.62 * H)

# l'image, deux fois plus fine, avec la découpe déjà faite pour le portrait
fin = cv2.resize(im[:, gx0:gx1], None, fx=2, fy=2, interpolation=cv2.INTER_LANCZOS4)
fin = np.clip(fin.astype(np.float32) * 1.45 - cv2.GaussianBlur(fin, (0, 0), 2.2).astype(np.float32) * 0.45, 0, 255).astype(np.uint8)
alpha = cv2.imread(str(F / "visage.webp"), cv2.IMREAD_UNCHANGED)[:, :, 3]
cv2.imwrite(str(F / "visage-parle.webp"), np.dstack([fin, cv2.resize(alpha, (fin.shape[1], fin.shape[0]), interpolation=cv2.INTER_CUBIC)]), [cv2.IMWRITE_WEBP_QUALITY, 88])

# la fente : le milieu des lèvres intérieures, prolongé à plat de chaque côté
haut, bas = [78, 191, 80, 81, 82, 13, 312, 311, 310, 415, 308], [78, 95, 88, 178, 87, 14, 317, 402, 318, 324, 308]
fx, fy = (L[haut, 0] + L[bas, 0]) / 2, (L[haut, 1] + L[bas, 1]) / 2
g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY).astype(np.float32)
for i in range(1, 10):   # la vraie ligne sombre entre les lèvres, à quelques pixels du repère
    x, y = int(fx[i]), int(fy[i])
    col = cv2.GaussianBlur(g, (5, 5), 0)[y - 6:y + 7, x]
    fy[i] = y - 6 + int(np.argmin(col))
fy = np.convolve(np.pad(fy, 1, mode="edge"), [0.25, 0.5, 0.25], "valid")
b = np.fromfile(F / "visage-relief.bin", "<i2")
gw, gh = int(b[0]), int(b[1])
Z = (b[2:].reshape(gh, gw, 3)[:, :, 2] / 32767 * 1.6).astype(np.float32)
NC, NH, NB = 190, 130, 100
xs = np.linspace(gx0, gx1 - 1, NC)
fente = np.interp(xs, fx, fy)
t1, t2 = 1 - (1 - np.linspace(0, 1, NH)) ** 1.25, np.linspace(0, 1, NB) ** 1.4
nappes = [np.stack([np.tile(xs, (len(t), 1)), y0 + (y1 - y0) * t[:, None]], -1) for t, y0, y1 in ((t1, 0.0, fente), (t2, fente, H - 1.0))]
sortie = [np.array([NC, NH, NB, 0], "<i2")]
for p in nappes:
    z = cv2.remap(Z, ((p[:, :, 0] - gx0) / (gx1 - 1 - gx0) * (gw - 1)).astype(np.float32), (p[:, :, 1] / (H - 1) * (gh - 1)).astype(np.float32), cv2.INTER_LINEAR)
    q = np.stack([(p[:, :, 0] - cx) / ech, (p[:, :, 1] - H * 0.49) / ech, z], -1)
    sortie.append((np.clip(q / 1.6, -1, 1) * 32767).astype("<i2").ravel())
np.concatenate(sortie).tofile(F / "visage-parle.bin")

def paupiere(idx: list[int]) -> list[list[float]]:
    p = L[idx][np.argsort(L[idx, 0])]
    return [n((x, np.interp(x, p[:, 0], p[:, 1]))) for x in np.linspace(p[0, 0], p[-1, 0], 9)]

json.dump({
    "cadre": [n((gx0, 0))[0], n((0, 0))[1], n((gx1, 0))[0], n((0, H))[1]],
    "coins": [n((fx[0], fy[0])), n((fx[-1], fy[-1]))], "bouche": n((fx[5], fy[5])), "levreH": n(L[0]), "levreB": n(L[17]), "menton": n(L[152]), "nez": n(L[2]), "machoire": [n(L[172]), n(L[397])], "oreilles": [n(L[234]), n(L[454])],
    "yeux": [{"haut": paupiere([33, 246, 161, 160, 159, 158, 157, 173, 133]), "bas": paupiere([33, 7, 163, 144, 145, 153, 154, 155, 133]), "iris": n(L[468])}, {"haut": paupiere([362, 398, 384, 385, 386, 387, 388, 466, 263]), "bas": paupiere([362, 382, 381, 380, 374, 373, 390, 249, 263]), "iris": n(L[473])}],
    "sourcils": [n(L[105]), n(L[334])],
}, open(F / "visage-parle.json", "w"), indent=0)
print("fente", [n(p) for p in zip(fx, fy)][::5], "menton", n(L[152]))
