import type { Metadata } from "next";
import "./globals.css";
import "./police-essai.css";   // ESSAI police Courier Prime partout : retirer cette ligne pour revenir

export const metadata: Metadata = {
  title: "JARVIS",
  description:
    "An open-source (MIT) animated orb + reasoning-graph UI. Hand-written SVG/CSS, no 3D libraries.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="fr">
      <body>{children}</body>
    </html>
  );
}
