import {AbsoluteFill} from "remotion";
import {SceneMedia} from "../../components/SceneMedia";
import type {SceneAsset, ResolvedScene, StylePack} from "../../schema";
import {EditorialFrame, firstText, useEditorialEntrance} from "./shared";

export const EvidenceSplit = ({
  scene,
  assets,
  stylePack,
}: {
  scene: ResolvedScene;
  assets: SceneAsset[];
  stylePack: StylePack;
}) => {
  const enter = useEditorialEntrance();
  const caption = firstText(scene.props, ["caption", "title"], "EVIDENCE / CONTEXT");
  return (
    <EditorialFrame stylePack={stylePack}>
      <AbsoluteFill style={{padding: 78, backgroundColor: stylePack.colors.paper}}>
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "1fr 1fr",
            gap: 28,
            height: "100%",
            opacity: enter,
            transform: `translateY(${24 - enter * 24}px)`,
          }}
        >
          <div
            style={{
              position: "relative",
              backgroundColor: stylePack.colors.ink,
              overflow: "hidden",
            }}
          >
            <SceneMedia assets={assets} stylePack={stylePack} fit="cover" />
          </div>
          <div
            style={{
              border: `2px solid ${stylePack.colors.accent}`,
              padding: 42,
              color: stylePack.colors.ink,
              display: "flex",
              flexDirection: "column",
              justifyContent: "space-between",
            }}
          >
            <div style={{fontFamily: stylePack.fonts.mono, fontSize: 22}}>
              DOCUMENTARY FILE
            </div>
            <div
              style={{
                fontFamily: stylePack.fonts.display,
                fontSize: 58,
                lineHeight: 1.08,
              }}
            >
              {caption}
            </div>
          </div>
        </div>
      </AbsoluteFill>
    </EditorialFrame>
  );
};
