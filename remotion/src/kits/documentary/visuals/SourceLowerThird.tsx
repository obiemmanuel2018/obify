import {AbsoluteFill} from "remotion";
import {AnimatedText, StaggeredMotion} from "remotion-bits";
import {SceneMedia} from "../../../components/SceneMedia";
import type {SceneAsset, ResolvedScene, StylePack} from "../../../schema";
import {EditorialFrame, firstText} from "./shared";

export const SourceLowerThird = ({
  scene,
  assets,
  stylePack,
}: {
  scene: ResolvedScene;
  assets: SceneAsset[];
  stylePack: StylePack;
}) => {
  const name = firstText(scene.props, ["name", "title", "source"], "PRIMARY SOURCE");
  const context = firstText(scene.props, ["context", "caption", "date"], "Archive context");

  return (
    <EditorialFrame stylePack={stylePack}>
      <SceneMedia assets={assets} stylePack={stylePack} />
      <AbsoluteFill style={{boxShadow: "inset 0 -260px 180px rgba(0,0,0,0.55)"}} />
      <AbsoluteFill style={{justifyContent: "flex-end", padding: "0 110px 92px"}}>
        <StaggeredMotion
          transition={{
            opacity: [0, 1],
            y: [22, 0],
            stagger: 5,
            duration: 28,
            easing: "easeOutCubic",
          }}
        >
          <div style={{width: 92, height: 3, backgroundColor: stylePack.colors.accent, marginBottom: 22}} />
          <AnimatedText
            transition={{split: "word", splitStagger: 2, opacity: [0, 1], y: [16, 0], duration: 24}}
            style={{
              color: stylePack.colors.paper,
              fontFamily: stylePack.fonts.display,
              fontSize: 46,
              lineHeight: 1.05,
            }}
          >
            {name}
          </AnimatedText>
          <div
            style={{
              marginTop: 12,
              color: stylePack.colors.signal,
              fontFamily: stylePack.fonts.mono,
              fontSize: 21,
            }}
          >
            {context}
          </div>
        </StaggeredMotion>
      </AbsoluteFill>
    </EditorialFrame>
  );
};
