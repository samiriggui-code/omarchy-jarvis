import Parametres from "@/components/parametres/Parametres";

// Page à part (127.0.0.1:8768/parametres/), ouverte dans une fenêtre d'application : la surcouche n'est pas touchée.
export const metadata = { title: "Paramètres · Jarvis" };

export default function PageParametres() {
  return <Parametres />;
}
