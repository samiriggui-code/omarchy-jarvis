/** @type {import('next').NextConfig} */
// Export statique : l'interface JARVIS est servie en fichiers locaux à la
// surcouche du bureau (omarchy/interface/overlay.py), sans serveur Node.
const nextConfig = { output: "export", trailingSlash: true, images: { unoptimized: true } };

export default nextConfig;
