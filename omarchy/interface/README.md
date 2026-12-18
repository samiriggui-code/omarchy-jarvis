# Interface de Jarvis

L'interface plein écran de Jarvis, en surcouche du bureau Omarchy : orbe, scènes et fenêtres pilotées par le Core.
Next.js et React ; `overlay.py` l'affiche, le service `jarvis-interface` la lance.

```sh
npm install
npx tsc --noEmit    # vérification
```

Variante unique : `JarvisHolo` (`components/hud/Variant.tsx`).

Rangement (étape 10 du chantier « Jarvis structuré ») : `lib/api/` est le client unique vers le Core (adresses,
pont, relais, cockpit Maison, Paramètres) ; les composants sont rangés par domaine dans `components/` : `hud/`,
`maison/`, `medias/`, `monde/`, `satellites/`, `parametres/` ; `lib/locale.ts` suit la langue de Jarvis. Sources des données : [CREDITS.md](./CREDITS.md).
Licence : voir [LICENSE](../../LICENSE) à la racine du dépôt.
