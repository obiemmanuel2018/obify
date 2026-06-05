import {AbsoluteFill, interpolate, useCurrentFrame, useVideoConfig} from "remotion";
import {SceneMedia} from "../../../components/SceneMedia";
import type {SceneAsset, ResolvedScene, StylePack} from "../../../schema";
import {EditorialFrame} from "./shared";

export const FullFrameVisual = ({
  assets,
  stylePack,
}: {
  scene: ResolvedScene;
  assets: SceneAsset[];
  stylePack: StylePack;
}) => {
  const frame = useCurrentFrame();
  const {durationInFrames} = useVideoConfig();
  const scale = interpolate(frame, [0, durationInFrames], [1.03, 1.1], {
    extrapolateRight: "clamp",
  });
  return (
    <EditorialFrame stylePack={stylePack}>
      <AbsoluteFill style={{transform: `scale(${scale})`}}>
        <SceneMedia assets={assets} stylePack={stylePack} />
      </AbsoluteFill>
      <AbsoluteFill style={{boxShadow: "inset 0 0 180px rgba(0,0,0,0.42)"}} />
    </EditorialFrame>
  );
};
