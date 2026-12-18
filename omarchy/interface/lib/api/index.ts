/* Le client unique de l'interface vers le Core (étape 10) : les composants importent d'ici, jamais une adresse en dur.
 *   hote.ts        où joindre le Core (PC ou tablette), et l'écran téléphone
 *   pont.ts        attendre que le pont écoute avant d'ouvrir le WebSocket
 *   requetes.ts    relais, cockpit Maison, WebSocket du pont
 *   parametres.ts  la page Paramètres (127.0.0.1:8772, jeton de session) */
export * from "./hote";
export * from "./pont";
export * from "./requetes";
export * from "./parametres";
