/** @type {import('next').NextConfig} */
// Export statique : l'interface JARVIS est servie en fichiers locaux à la
// surcouche du bureau (omarchy/interface/overlay.py), sans serveur Node.
// JARVIS_UI_DIST (19/12) : compiler ailleurs que dans out/ (tests, essais) sans toucher l'interface affichée.
const distDir = process.env.JARVIS_UI_DIST || undefined;
const nextConfig = { output: "export", trailingSlash: true, images: { unoptimized: true }, ...(distDir ? { distDir } : {}) };

export default nextConfig;
