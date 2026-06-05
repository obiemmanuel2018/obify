import {AbsoluteFill, Easing, interpolate, useCurrentFrame, useVideoConfig} from "remotion";
import {AnimatedText} from "remotion-bits";
import {SceneMedia} from "../../../components/SceneMedia";
import type {SceneAsset, ResolvedScene, StylePack} from "../../../schema";
import {EditorialFrame, firstText} from "./shared";

export const KineticQuote = ({
  scene,
  assets,
  stylePack,
}: {
  scene: ResolvedScene;
  assets: SceneAsset[];
  stylePack: StylePack;
}) => {
  const frame = useCurrentFrame();
  const {durationInFrames} = useVideoConfig();
  const quoteAsset = assets.find((asset) => asset.kind === "quote");
  const hasMedia = assets.some((asset) => asset.src);
  const quote = quoteAsset?.text ?? firstText(scene.props, ["quote"], "A decisive line belongs here.");
  const attribution = quoteAsset?.attribution ?? firstText(scene.props, ["attribution"], "DOCUMENTARY SOURCE");
  const purpose = typeof scene.metadata.purpose === "string" ? scene.metadata.purpose : "quote emphasis";
  const tension = intensityTension(scene.intensity);
  const reveal = interpolate(frame, [8, 42], [0, 1], {
    easing: Easing.bezier(0.16, 1, 0.3, 1),
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const exitShade = interpolate(frame, [durationInFrames - 42, durationInFrames], [0, 0.28], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const ruleWidth = interpolate(frame, [16, 58], [0, 420 * tension], {
    easing: Easing.bezier(0.16, 1, 0.3, 1),
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  return (
    <EditorialFrame stylePack={stylePack}>
      {hasMedia ? (
        <AbsoluteFill style={{opacity: 0.26}}>
          <SceneMedia assets={assets} stylePack={stylePack} />
        </AbsoluteFill>
      ) : null}
      <AbsoluteFill
        style={{
          background:
            "linear-gradient(90deg, rgba(12,13,15,0.86), rgba(12,13,15,0.34) 54%, rgba(12,13,15,0.82))",
        }}
      />
      <AbsoluteFill
        style={{
          background: `radial-gradient(circle at 58% 46%, transparent 0%, rgba(0,0,0,${0.18 + exitShade}) 72%)`,
        }}
      />
      <AbsoluteFill style={{padding: "150px 190px", justifyContent: "center"}}>
        <div
          style={{
            width: ruleWidth,
            height: 4,
            backgroundColor: stylePack.colors.accent,
            boxShadow: `0 0 24px ${stylePack.colors.accent}66`,
            marginBottom: 42,
          }}
        />
        <AnimatedText
          transition={{
            split: scene.variant.includes("character") ? "character" : "word",
            splitStagger: scene.variant.includes("character") ? 1 : 3,
            opacity: [0, 1],
            y: [42, 0],
            blur: [12, 0],
            duration: 38,
            easing: "easeOutCubic",
          }}
          style={{
            color: stylePack.colors.paper,
            fontFamily: stylePack.fonts.display,
            fontSize: scene.intensity === "high" ? 92 : 82,
            lineHeight: 1.08,
            maxWidth: 1380,
            opacity: 0.94 + reveal * 0.06,
            textShadow: "0 10px 38px rgba(0,0,0,0.84)",
          }}
        >
          {quote}
        </AnimatedText>
        <AnimatedText
          transition={{
            split: "character",
            splitStagger: 1,
            opacity: [0, 1],
            y: [18, 0],
            delay: 34,
            duration: 28,
            easing: "easeOutSine",
          }}
          style={{
            display: "block",
            marginTop: 42,
            color: stylePack.colors.signal,
            fontFamily: stylePack.fonts.mono,
            fontSize: 22,
            letterSpacing: 2,
          }}
        >
          {attribution}
        </AnimatedText>
        <div
          style={{
            marginTop: 24,
            color: "rgba(241,238,231,0.38)",
            fontFamily: stylePack.fonts.mono,
            fontSize: 17,
            letterSpacing: 2.6,
            opacity: reveal,
            textTransform: "uppercase",
          }}
        >
          {purpose}
        </div>
      </AbsoluteFill>
    </EditorialFrame>
  );
};

const intensityTension = (intensity: ResolvedScene["intensity"]) => {
  if (intensity === "high") {
    return 1.25;
  }
  if (intensity === "restrained" || intensity === "low") {
    return 0.72;
  }
  return 1;
};
