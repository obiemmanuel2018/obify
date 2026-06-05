import {AbsoluteFill} from "remotion";
import {SceneMedia} from "../../../components/SceneMedia";
import type {SceneAsset, ResolvedScene, StylePack} from "../../../schema";
import {EditorialFrame, firstText, useEditorialEntrance} from "./shared";

export const ArchiveFocus = ({
  scene,
  assets,
  stylePack,
}: {
  scene: ResolvedScene;
  assets: SceneAsset[];
  stylePack: StylePack;
}) => {
  const enter = useEditorialEntrance();
  const caption = firstText(scene.props, ["caption", "title"], "ARCHIVAL RECORD");
  return (
    <EditorialFrame stylePack={stylePack}>
      <AbsoluteFill style={{padding: 92, backgroundColor: stylePack.colors.paper}}>
        <div
          style={{
            height: "100%",
            border: `2px solid ${stylePack.colors.accent}`,
            padding: 20,
            opacity: enter,
            transform: `translateY(${28 - enter * 28}px)`,
          }}
        >
          <SceneMedia assets={assets} stylePack={stylePack} fit="contain" />
        </div>
        <div
          style={{
            position: "absolute",
            left: 118,
            bottom: 58,
            color: stylePack.colors.ink,
            fontFamily: stylePack.fonts.mono,
            fontSize: 24,
          }}
        >
          {caption}
        </div>
      </AbsoluteFill>
    </EditorialFrame>
  );
};
