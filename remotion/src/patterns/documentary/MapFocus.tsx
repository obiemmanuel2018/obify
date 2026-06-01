import {AbsoluteFill} from "remotion";
import {SceneMedia} from "../../components/SceneMedia";
import type {SceneAsset, ResolvedScene, StylePack} from "../../schema";
import {EditorialFrame, firstText, useEditorialEntrance} from "./shared";

export const MapFocus = ({
  scene,
  assets,
  stylePack,
}: {
  scene: ResolvedScene;
  assets: SceneAsset[];
  stylePack: StylePack;
}) => {
  const enter = useEditorialEntrance();
  const location = firstText(scene.props, ["location", "caption"], "LOCATION CONTEXT");
  return (
    <EditorialFrame stylePack={stylePack}>
      <SceneMedia assets={assets} stylePack={stylePack} fit="contain" />
      <AbsoluteFill style={{backgroundColor: "rgba(23,25,28,0.2)"}} />
      <div
        style={{
          position: "absolute",
          left: 86,
          bottom: 76,
          padding: "18px 24px",
          borderLeft: `5px solid ${stylePack.colors.signal}`,
          backgroundColor: stylePack.colors.ink,
          color: stylePack.colors.paper,
          fontFamily: stylePack.fonts.mono,
          fontSize: 28,
          opacity: enter,
        }}
      >
        {location}
      </div>
    </EditorialFrame>
  );
};
