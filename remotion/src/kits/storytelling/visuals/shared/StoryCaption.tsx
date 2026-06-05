import {StaggeredMotion} from "remotion-bits";
import type {ResolvedScene, StylePack} from "../../../../schema";
import {scenePurpose} from "./scenePurpose";

export const StoryCaption = ({
  scene,
  stylePack,
  title,
  caption,
}: {
  scene: ResolvedScene;
  stylePack: StylePack;
  title: string;
  caption?: string;
}) => (
  <StaggeredMotion transition={{opacity: [0, 1], y: [20, 0], stagger: 6, duration: 30, easing: "easeOutCubic"}}>
    <div style={{width: 76, height: 3, backgroundColor: stylePack.colors.accent, marginBottom: 20}} />
    <div style={{color: stylePack.colors.paper, fontFamily: stylePack.fonts.display, fontSize: 48, lineHeight: 1.04}}>
      {title}
    </div>
    <div style={{color: stylePack.colors.signal, fontFamily: stylePack.fonts.mono, fontSize: 18, letterSpacing: 1.6, marginTop: 12, textTransform: "uppercase"}}>
      {caption ?? scenePurpose(scene, "story beat")}
    </div>
  </StaggeredMotion>
);
