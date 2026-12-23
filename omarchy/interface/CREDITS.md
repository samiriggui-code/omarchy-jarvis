# Crédits

## Salle de situation (`components/monde/SalleSituation.tsx`)

- **Frontières et côtes** — `public/monde/frontieres-110m.json`, tiré de Natural Earth 1:110m (domaine public)
- **Europe en détail** — `public/monde/europe-10m.json` (côtes, frontières, régions et départements), tiré de Natural Earth 1:10m (domaine public), découpé sur l'Europe
  via le paquet npm [world-atlas](https://github.com/topojson/world-atlas) 2.0.2 de Mike Bostock (licence ISC :
  « Copyright 2013-2019 Michael Bostock », notice conservée ici). Arcs TopoJSON décodés en lignes de longitudes et latitudes.
- **Données des couches** — USGS (séismes, domaine public), GDACS (catastrophes), NASA FIRMS (feux), adsb.lol
  (avions, ODbL), relayées par le Core ; la page n'appelle aucun service extérieur.
- Saira Semi Condensed (Omnibus-Type), licence SIL OFL 1.1 : `public/polices/`.
