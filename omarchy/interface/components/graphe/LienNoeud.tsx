"use client";

/** Un lien du graphe : un trait fin en coude, un point à chaque bout, son nom près du bout le moins encombré. */
import { BaseEdge, EdgeLabelRenderer, getSmoothStepPath, type Edge, type EdgeProps } from "@xyflow/react";

/** `decale` : la descente de ce lien, écartée de celles des cartes voisines. `pres` : où se pose son nom. */
export type DonneesLien = { couleur: string; decale: number; pres: "source" | "cible" | "milieu"; etat: "" | "vif" | "loin" };
export type LienGraphe = Edge<DonneesLien, "lien">;

function Lien({ id, sourceX, sourceY, targetX, targetY, sourcePosition, targetPosition, label, data }: EdgeProps<LienGraphe>) {
  const { couleur, decale, pres, etat } = data!, ecart = targetX - sourceX, avant = ecart > 60;
  const centerX = avant ? sourceX + ecart / 2 + decale : undefined;
  const [trace, milieuX, milieuY] = getSmoothStepPath({ sourceX, sourceY, targetX, targetY, sourcePosition, targetPosition, borderRadius: 14, centerX });
  const [x, y, ancre] = !avant || pres === "milieu" ? [milieuX, milieuY, "-50%"] : pres === "cible" ? [targetX - 12, targetY, "-100%"] : [sourceX + 12, sourceY, "0"];
  return (
    <g className={`gr-lien ${etat && `gr-lien-${etat}`}`} style={{ ["--c" as string]: couleur }}>
      <BaseEdge id={id} path={trace} />
      <circle cx={sourceX} cy={sourceY} r="3" /><circle cx={targetX} cy={targetY} r="3" />
      {label && etat !== "loin" && <EdgeLabelRenderer>
        <div className={`gr-relation${etat ? " gr-relation-vive" : ""}`} style={{ transform: `translate(${ancre}, -50%) translate(${x}px, ${y}px)` }}>{label}</div>
      </EdgeLabelRenderer>}
    </g>
  );
}
export const LIENS = { lien: Lien };
