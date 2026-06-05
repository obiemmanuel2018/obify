import {AbsoluteFill, interpolate, useCurrentFrame} from "remotion";
import {SceneMedia} from "../../../components/SceneMedia";
import {firstText} from "../../documentary/visuals/shared";
import {StoryAtmosphere, StoryFrame, type StoryPatternProps} from "./shared";

export const StoryTransition = ({scene, assets, stylePack}: StoryPatternProps) => {
  const frame = useCurrentFrame();
  const title = firstText(scene.props, ["title", "caption"], "Then everything changed");
  const drift = interpolate(frame, [0, 90], [-24, 24], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  return (
    <StoryFrame stylePack={stylePack}>
      <AbsoluteFill style={{opacity: assets.some((asset) => asset.src) ? 0.2 : 0}}>
        <SceneMedia assets={assets} stylePack={stylePack} />
      </AbsoluteFill>
      <StoryAtmosphere stylePack={stylePack} glow={0.42} />
      <AbsoluteFill style={{alignItems: "center", justifyContent: "center", padding: "0 180px", transform: `translateY(${drift}px)`}}>
        <div style={{width: 120, height: 3, backgroundColor: stylePack.colors.signal, marginBottom: 34}} />
        <div style={{color: stylePack.colors.paper, fontFamily: stylePack.fonts.display, fontSize: 78, lineHeight: 1.06, textAlign: "center"}}>
          {title}
        </div>
      </AbsoluteFill>
    </StoryFrame>
  );
};
