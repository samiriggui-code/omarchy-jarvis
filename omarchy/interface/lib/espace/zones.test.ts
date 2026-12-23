// Zones de l'écran (Lot 1) sur plusieurs tailles d'écran.   node --test omarchy/interface/lib/espace/zones.test.ts
// Mêmes valeurs que JarvisHolo.tsx : k = min(W/1920, H/1080), orbe protégée = (270 + 95)·k, barre du bas = 62.
import { test } from "node:test";
import assert from "node:assert/strict";
import { placer, zones, type Geometrie, type Placable } from "./zones.ts";

const BARRE_BAS = 62;
const geo = (W: number, H: number, reserveBasL = 0): Geometrie => {
  const k = Math.min(W / 1920, H / 1080);
  return { W, H, cx: W / 2, k, orbR: 365 * k, reserveBas: BARRE_BAS, reserveBasL };
};
// Tailles de page en px CSS : 1080p, 720p, 768p, 1440p, 4K à l'échelle 1,5, ultra-large, 4:3, 5:4.
const ECRANS: [number, number][] = [[1920, 1080], [1280, 720], [1366, 768], [2560, 1440], [3840 / 1.5, 2160 / 1.5],
  [3440, 1440], [1024, 768], [1280, 1024]];

const fenetres = (): Placable[] => [
  { id: "a", zone: "L", width: 420 }, { id: "b", zone: "L", width: 380 }, { id: "c", zone: "L", width: 400 },
  { id: "d", zone: "R", width: 560 }, { id: "live-video", zone: "R", width: 640 }, { id: "e", zone: "R", width: 300 },
  { id: "md-diag", zone: "L", width: 700, flat: true },
];
const derniere = (_z: "L" | "R", pages: unknown[][]) => pages.length - 1;
const premiere = () => 0;
type R = { id: string; x0: number; y0: number; x1: number; y1: number };
const rect = (p: { id: string; left: number; top: number; w: number; maxH: number }): R =>
  ({ id: p.id, x0: p.left, y0: p.top - p.maxH / 2, x1: p.left + p.w, y1: p.top + p.maxH / 2 });
const chevauche = (a: R, b: R) => a.x0 < b.x1 - 0.5 && b.x0 < a.x1 - 0.5 && a.y0 < b.y1 - 0.5 && b.y0 < a.y1 - 0.5;

test("1080p : les places d'avant (mêmes formules)", () => {
  const z = zones(geo(1920, 1080));
  assert.equal(z.margin, 36); assert.equal(z.colW, 523); assert.equal(z.gap, 14); assert.equal(z.haut, 118);
  assert.equal(z.basDe("L"), 1080 - 62); assert.equal(zones(geo(1920, 1080, 216)).basDe("L"), 1080 - 62 - 216);
});

for (const [W, H] of ECRANS) for (const [nom, page] of [["dernière page", derniere], ["première page", premiere]] as const) {
  test(`${W}×${H} (${nom}) : dans l'écran, rien l'un sur l'autre, l'orbe dégagée, 2 par colonne au plus`, () => {
    const g = geo(W, H), z = zones(g);
    const vues = placer(fenetres(), g, page).filter((p) => !p.cachee);
    const rs = vues.map(rect);
    for (const r of rs) {
      assert.ok(r.x0 >= 0 && r.x1 <= W + 0.5, `${r.id} sort de l'écran en largeur (${r.x0}…${r.x1})`);
      assert.ok(r.y0 >= 0 && r.y1 <= H - BARRE_BAS + 0.5, `${r.id} sort de l'écran ou couvre la barre (${r.y0}…${r.y1})`);
    }
    for (let i = 0; i < rs.length; i++) for (let j = i + 1; j < rs.length; j++)
      assert.ok(!chevauche(rs[i], rs[j]), `${rs[i].id} et ${rs[j].id} se chevauchent`);
    for (const p of vues) {
      if (p.p.zone === "L") assert.ok(p.left + p.w <= g.cx - g.orbR + 0.5, `${p.id} empiète sur l'orbe (${p.left + p.w} > ${g.cx - g.orbR})`);
      else assert.ok(p.left >= g.cx + g.orbR - 0.5, `${p.id} empiète sur l'orbe (${p.left} < ${g.cx + g.orbR})`);
    }
    for (const c of ["L", "R"]) assert.ok(vues.filter((p) => p.p.zone === c).length <= 2, `plus de 2 fenêtres en colonne ${c}`);
    assert.ok(z.colW >= Math.min(300, g.cx - g.orbR - z.margin) - 0.5, "colonne lisible");
  });
}

test("une grande fenêtre est centrée, dans l'écran, au-dessus de la barre", () => {
  for (const [W, H] of ECRANS) {
    const g = geo(W, H);
    const [p] = placer([{ id: "x", zone: "R", width: 600, grand: true }], g, derniere);
    const r = rect(p);
    assert.ok(Math.abs(r.x0 - (W - r.x1)) < 0.5 && r.x0 >= 0, `${W}×${H} : grande fenêtre non centrée`);
    assert.ok(r.y1 <= H - BARRE_BAS + 0.5, `${W}×${H} : grande fenêtre sur la barre`);
  }
});
