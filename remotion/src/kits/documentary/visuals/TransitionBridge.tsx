import {AbsoluteFill} from "remotion";
import {GradientTransition, StaggeredMotion} from "remotion-bits";
import type {SceneAsset, ResolvedScene, StylePack} from "../../../schema";
import {EditorialFrame, firstText} from "./shared";

export const TransitionBridge = ({
  scene,
  stylePack,
}: {
  scene: ResolvedScene;
  assets: SceneAsset[];
  stylePack: StylePack;
}) => {
  const title = firstText(scene.props, ["title", "caption"], "A shift in the story");

  return (
    <EditorialFrame stylePack={stylePack}>
      <GradientTransition
        gradient={[
          `linear-gradient(135deg, ${stylePack.colors.ink}, ${stylePack.colors.cool})`,
          `linear-gradient(135deg, ${stylePack.colors.ink}, ${stylePack.colors.accent})`,
        ]}
        duration={90}
        easing="easeInOutCubic"
      />
      <AbsoluteFill style={{background: "radial-gradient(circle at 70% 40%, rgba(255,255,255,0.14), transparent 36%)"}} />
      <AbsoluteFill style={{alignItems: "center", justifyContent: "center", padding: "0 180px"}}>
        <StaggeredMotion
          transition={{opacity: [0, 1], y: [24, 0], stagger: 8, duration: 32, easing: "easeOutQuart"}}
        >
          <div style={{width: 130, height: 3, backgroundColor: stylePack.colors.signal, margin: "0 auto 32px"}} />
          <div
            style={{
              color: stylePack.colors.paper,
              fontFamily: stylePack.fonts.display,
              fontSize: 76,
              lineHeight: 1.05,
              textAlign: "center",
            }}
          >
            {title}
          </div>
        </StaggeredMotion>
      </AbsoluteFill>
    </EditorialFrame>
  );
};
