"""Transforme un portrait (de face, sur fond noir) en nuage de points en relief : public/formes/visage.bin.

    core/.venv/bin/python omarchy/interface/scripts/visage-en-points.py <image> <sortie.bin> <face_landmarker.task>

Le relief du visage vient des repères de MediaPipe ; celui du crâne, du cou et des épaules, de la silhouette gonflée. Les points vont où il
y a de la lumière et des traits (paupières, nez, lèvres). À côté : visage-relief.bin (la même tête en grille, pour l'état solide) et visage.webp. Format : n points, chacun x, y, z en int16 (−1..1 → ±32767) puis l'éclat en int16.
"""
import sys

import cv2
import mediapipe as mp
import numpy as np
from mediapipe.tasks.python import vision
from mediapipe.tasks.python.core.base_options import BaseOptions

N = 22000
im = cv2.imread(sys.argv[1])
H, W = im.shape[:2]
g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY).astype(np.float32) / 255
masque = cv2.morphologyEx((cv2.GaussianBlur(g, (0, 0), 2) > 0.045).astype(np.uint8), cv2.MORPH_CLOSE, np.ones((25, 25), np.uint8))
n, lab, st, _ = cv2.connectedComponentsWithStats(masque)
masque = (lab == 1 + int(np.argmax(st[1:, cv2.CC_STAT_AREA]))).astype(np.uint8)
det = vision.FaceLandmarker.create_from_options(vision.FaceLandmarkerOptions(base_options=BaseOptions(model_asset_path=sys.argv[3]), num_faces=1))
pts = det.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(im, cv2.COLOR_BGR2RGB))).face_landmarks[0]
P = np.array([[p.x * W, p.y * H, -p.z * W] for p in pts], np.float32)
# relief gonflé de la silhouette, demi-largeur par demi-largeur
larg = np.zeros((H, W), np.float32)
for y in range(H):
    xs = np.flatnonzero(masque[y])
    if len(xs) > 4:
        a, b = xs[0], xs[-1]
        r = (b - a) / 2
        u = (np.arange(a, b + 1) - (a + b) / 2) / r
        larg[y, a:b + 1] = np.sqrt(np.clip(1 - u ** 2, 0, 1)) * min(r, 190) * 0.86
larg = cv2.GaussianBlur(larg, (0, 0), 7)
# relief du visage : interpolation des repères par triangles
relief, poids = np.zeros((H, W), np.float32), np.zeros((H, W), np.float32)
sub = cv2.Subdiv2D((0, 0, W, H))
idx = {}
for i, (x, y, _) in enumerate(P):
    if 0 < x < W - 1 and 0 < y < H - 1:
        sub.insert((float(x), float(y)))
        idx[(round(float(x), 2), round(float(y), 2))] = i
for t in sub.getTriangleList():
    k = [idx.get((round(float(t[j]), 2), round(float(t[j + 1]), 2))) for j in (0, 2, 4)]
    if None in k:
        continue
    q = P[k]
    x0, x1, y0, y1 = int(q[:, 0].min()), int(q[:, 0].max()) + 2, int(q[:, 1].min()), int(q[:, 1].max()) + 2
    X, Y = np.meshgrid(np.arange(x0, x1), np.arange(y0, y1))
    d = (q[1, 1] - q[2, 1]) * (q[0, 0] - q[2, 0]) + (q[2, 0] - q[1, 0]) * (q[0, 1] - q[2, 1])
    if abs(d) < 1e-6:
        continue
    a = ((q[1, 1] - q[2, 1]) * (X - q[2, 0]) + (q[2, 0] - q[1, 0]) * (Y - q[2, 1])) / d
    b = ((q[2, 1] - q[0, 1]) * (X - q[2, 0]) + (q[0, 0] - q[2, 0]) * (Y - q[2, 1])) / d
    ok = (a >= -0.01) & (b >= -0.01) & (a + b <= 1.01) & (X < W) & (Y < H)
    relief[Y[ok], X[ok]] = (a * q[0, 2] + b * q[1, 2] + (1 - a - b) * q[2, 2])[ok]
    poids[Y[ok], X[ok]] = 1
bord = np.clip(cv2.distanceTransform((poids > 0).astype(np.uint8), cv2.DIST_L2, 5) / 46, 0, 1)
bord = bord * bord * (3 - 2 * bord)
dec = np.median((larg - relief)[(bord > 0) & (bord < 0.4)])
z = larg * (1 - bord) + (relief + dec) * bord
z = cv2.GaussianBlur(z, (0, 0), 2.2)
# où vont les points : la lumière, les traits, et un voile partout pour tenir le volume
f = cv2.GaussianBlur(g, (0, 0), 1.0)
trait = np.hypot(cv2.Sobel(f, cv2.CV_32F, 1, 0), cv2.Sobel(f, cv2.CV_32F, 0, 1))
trait = np.clip(trait / 0.32, 0, 1)
visage = cv2.GaussianBlur((poids > 0).astype(np.float32), (0, 0), 12)
fondu = np.clip((H - np.arange(H)) / (0.17 * H), 0, 1)[:, None] ** 1.3      # les épaules se perdent dans le noir
dens = masque * (0.10 + 0.55 * g ** 2.2 + 1.5 * trait * (0.5 + 1.1 * visage)) * (0.55 + 1.35 * visage) * fondu
r = np.random.default_rng(7)
c = np.cumsum(dens.ravel())
q = np.searchsorted(c, (np.arange(N) + r.random(N)) / N * c[-1]).clip(0, H * W - 1)
y, x = np.divmod(q, W)
px, py = x + r.random(N), y + r.random(N)
cx, ech = P[:468, 0].mean(), H * 0.5
eclat = np.clip(0.14 + 0.62 * g[y, x] ** 1.5 + 0.75 * trait[y, x], 0, 1) * fondu[y, 0]
o = np.stack([(px - cx) / ech, (py - H * 0.49) / ech, (z[y, x] - 95) / ech, eclat], 1)
print(len(o), o.min(0).round(2), o.max(0).round(2))
(np.clip(o / np.array([1.6, 1.6, 1.6, 1]), -1, 1) * 32767).astype("<i2").tofile(sys.argv[2])

# l'état solide : une grille en relief, et l'image détourée qui l'habille
gx0, gx1, GW, GH = int(cx - 0.62 * H), int(cx + 0.62 * H), 150, 170
xs, ys = np.linspace(gx0, gx1 - 1, GW), np.linspace(0, H - 1, GH)
X, Y = np.meshgrid(xs, ys)
Z = cv2.remap(z, X.astype(np.float32), Y.astype(np.float32), cv2.INTER_LINEAR)
grille = np.stack([(X - cx) / ech, (Y - H * 0.49) / ech, (Z - 95) / ech], -1).reshape(-1, 3)
dossier = sys.argv[2].rsplit("/", 1)[0]
np.concatenate([np.array([GW, GH], "<i2"), (np.clip(grille / 1.6, -1, 1) * 32767).astype("<i2").ravel()]).tofile(f"{dossier}/visage-relief.bin")
alpha = cv2.GaussianBlur(cv2.erode(masque, np.ones((3, 3), np.uint8)).astype(np.float32), (0, 0), 1.1) * fondu
cote = np.clip((0.62 * H - np.abs(np.arange(W) - cx)) / (0.16 * H), 0, 1)[None, :]
bgra = np.dstack([im, (np.clip(alpha * cote, 0, 1) * 255).astype(np.uint8)])[:, gx0:gx1]
cv2.imwrite(f"{dossier}/visage.webp", bgra, [cv2.IMWRITE_WEBP_QUALITY, 90])
