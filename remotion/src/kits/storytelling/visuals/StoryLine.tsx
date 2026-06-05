import {AbsoluteFill, Easing, interpolate, useCurrentFrame} from "remotion";
import {AnimatedText} from "remotion-bits";
import {SceneMedia} from "../../../components/SceneMedia";
import {firstText} from "../../documentary/visuals/shared";
import {StoryAtmosphere, StoryFrame, type StoryPatternProps} from "./shared";

export const StoryLine = ({scene, assets, stylePack}: StoryPatternProps) => {
  const frame = useCurrentFrame();
  const quoteAsset = assets.find((asset) => asset.kind === "quote");
  const quote = quoteAsset?.text ?? firstText(scene.props, ["quote"], "Some lines stay with us.");
  const attribution = quoteAsset?.attribution ?? firstText(scene.props, ["attribution"], "");
  const bloom = interpolate(frame, [16, 58], [0, 1], {
    easing: Easing.bezier(0.16, 1, 0.3, 1),
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  return (
    <StoryFrame stylePack={stylePack}>
      <AbsoluteFill style={{opacity: assets.some((asset) => asset.src) ? 0.24 : 0}}>
        <SceneMedia assets={assets} stylePack={stylePack} />
      </AbsoluteFill>
      <StoryAtmosphere stylePack={stylePack} glow={0.36} />
      <AbsoluteFill style={{justifyContent: "center", padding: "0 170px"}}>
        <div
          style={{
            width: 80 + bloom * 170,
            height: 3,
            backgroundColor: stylePack.colors.accent,
            marginBottom: 36,
          }}
        />
        <AnimatedText
          transition={{split: "word", splitStagger: 4, opacity: [0, 1], y: [30, 0], blur: [14, 0], duration: 42, easing: "easeOutCubic"}}
          style={{
            maxWidth: 1240,
            color: stylePack.colors.paper,
            fontFamily: stylePack.fonts.display,
            fontSize: 78,
            lineHeight: 1.12,
            textShadow: "0 10px 38px rgba(0,0,0,0.78)",
          }}
        >
          {quote}
        </AnimatedText>
        {attribution ? (
          <div style={{color: stylePack.colors.signal, fontFamily: stylePack.fonts.mono, fontSize: 20, letterSpacing: 2.2, marginTop: 34, textTransform: "uppercase"}}>
            {attribution}
          </div>
        ) : null}
      </AbsoluteFill>
    </StoryFrame>
  );
};
