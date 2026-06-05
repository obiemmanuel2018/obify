import {AbsoluteFill, Easing, interpolate, useCurrentFrame} from "remotion";
import {StaggeredMotion} from "remotion-bits";
import {SceneMedia} from "../../../components/SceneMedia";
import {firstText} from "../../documentary/visuals/shared";
import {StoryAtmosphere, StoryFrame, scenePurpose, type StoryPatternProps} from "./shared";

export const StoryChapterCard = ({scene, assets, stylePack}: StoryPatternProps) => {
  const frame = useCurrentFrame();
  const title = firstText(scene.props, ["title", "chapter"], "A story begins");
  const caption = firstText(scene.props, ["caption"], "A quiet turn in the memory");
  const purpose = scenePurpose(scene, "story movement");
  const reveal = interpolate(frame, [0, 44], [0, 1], {
    easing: Easing.bezier(0.16, 1, 0.3, 1),
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  return (
    <StoryFrame stylePack={stylePack}>
      <AbsoluteFill style={{opacity: assets.some((asset) => asset.src) ? 0.3 : 0}}>
        <SceneMedia assets={assets} stylePack={stylePack} />
      </AbsoluteFill>
      <StoryAtmosphere stylePack={stylePack} glow={0.3} />
      <div
        style={{
          position: "absolute",
          left: 104,
          top: 96,
          width: 220 + reveal * 360,
          height: 2,
          backgroundColor: stylePack.colors.signal,
          boxShadow: `0 0 28px ${stylePack.colors.signal}66`,
        }}
      />
      <AbsoluteFill style={{justifyContent: "center", padding: "0 140px"}}>
        <StaggeredMotion
          transition={{opacity: [0, 1], y: [36, 0], stagger: 8, duration: 42, easing: "easeOutQuart"}}
        >
          <div style={{color: stylePack.colors.signal, fontFamily: stylePack.fonts.mono, fontSize: 20, letterSpacing: 2.6, textTransform: "uppercase"}}>
            {purpose}
          </div>
          <div
            style={{
              maxWidth: 1120,
              color: stylePack.colors.paper,
              fontFamily: stylePack.fonts.display,
              fontSize: 104,
              lineHeight: 1.02,
              marginTop: 26,
              textShadow: "0 12px 42px rgba(0,0,0,0.72)",
            }}
          >
            {title}
          </div>
          <div style={{color: "rgba(244,234,220,0.78)", fontFamily: stylePack.fonts.body, fontSize: 30, marginTop: 26}}>
            {caption}
          </div>
        </StaggeredMotion>
      </AbsoluteFill>
    </StoryFrame>
  );
};
