import {AbsoluteFill} from "remotion";
import {SceneMedia} from "../../../../components/SceneMedia";
import type {SceneAsset, StylePack} from "../../../../schema";

export const Backdrop = ({
  assets,
  stylePack,
  opacity = 0.42,
  overlay = "editorial",
}: {
  assets: SceneAsset[];
  stylePack: StylePack;
  opacity?: number;
  overlay?: "editorial" | "balanced" | "light";
}) => (
  <AbsoluteFill>
    <AbsoluteFill style={{opacity}}>
      <SceneMedia assets={assets} stylePack={stylePack} />
    </AbsoluteFill>
    <AbsoluteFill style={{background: overlayGradient(overlay)}} />
  </AbsoluteFill>
);

const overlayGradient = (overlay: "editorial" | "balanced" | "light") => {
  if (overlay === "light") {
    return "linear-gradient(90deg, rgba(17,20,24,0.32), rgba(17,20,24,0.12), rgba(17,20,24,0.42))";
  }
  if (overlay === "balanced") {
    return "linear-gradient(90deg, rgba(17,20,24,0.52), rgba(17,20,24,0.18), rgba(17,20,24,0.58)), linear-gradient(0deg, rgba(0,0,0,0.5), transparent 38%)";
  }
  return "linear-gradient(90deg, rgba(17,20,24,0.78), rgba(17,20,24,0.34), rgba(17,20,24,0.62))";
};
