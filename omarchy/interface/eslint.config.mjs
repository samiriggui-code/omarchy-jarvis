// Config plate ESLint (Next 16 : `next lint` n'existe plus). Règles Next « Core Web Vitals » seules,
// sans la couche TypeScript stricte (le projet n'avait aucune config ESLint avant : on ne change pas le code).
import nextVitals from "eslint-config-next/core-web-vitals";

const config = [...nextVitals, { ignores: [".next/**", "out/**", "node_modules/**", "next-env.d.ts"] }];

export default config;
