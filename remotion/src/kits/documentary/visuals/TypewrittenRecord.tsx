import {AbsoluteFill} from "remotion";
import {TypeWriter} from "remotion-bits";
import type {SceneAsset, ResolvedScene, StylePack} from "../../../schema";
import {EditorialFrame, firstText} from "./shared";

export const TypewrittenRecord = ({
  scene,
  stylePack,
}: {
  scene: ResolvedScene;
  assets: SceneAsset[];
  stylePack: StylePack;
}) => {
  const heading = firstText(scene.props, ["title", "source"], "ARCHIVE NOTE");
  const body = firstText(
    scene.props,
    ["body", "quote", "caption"],
    "The record does not explain itself. It waits for context.",
  );

  return (
    <EditorialFrame stylePack={stylePack}>
      <AbsoluteFill style={{backgroundColor: stylePack.colors.paper, padding: "92px 150px", color: stylePack.colors.ink}}>
        <div
          style={{
            height: "100%",
            border: `2px solid ${stylePack.colors.ink}`,
            padding: "64px 74px",
            boxShadow: "18px 18px 0 rgba(0,0,0,0.1)",
          }}
        >
          <div style={{fontFamily: stylePack.fonts.mono, color: stylePack.colors.accent, fontSize: 24}}>
            {heading}
          </div>
          <div
            style={{
              marginTop: 44,
              maxWidth: 1260,
              fontFamily: stylePack.fonts.mono,
              fontSize: 44,
              lineHeight: 1.34,
              whiteSpace: "pre-wrap",
            }}
          >
            <TypeWriter text={body} typeSpeed={1.6} errorRate={0.015} cursor />
          </div>
        </div>
      </AbsoluteFill>
    </EditorialFrame>
  );
};
