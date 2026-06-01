import {AbsoluteFill} from "remotion";
import {AnimatedText} from "remotion-bits";
import {SceneMedia} from "../../components/SceneMedia";
import type {SceneAsset, ResolvedScene, StylePack} from "../../schema";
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
  const quoteAsset = assets.find((asset) => asset.kind === "quote");
  const hasMedia = assets.some((asset) => asset.src);
  const quote = quoteAsset?.text ?? firstText(scene.props, ["quote"], "A decisive line belongs here.");
  const attribution = quoteAsset?.attribution ?? firstText(scene.props, ["attribution"], "DOCUMENTARY SOURCE");
  return (
    <EditorialFrame stylePack={stylePack}>
      {hasMedia ? (
        <AbsoluteFill style={{opacity: 0.22}}>
          <SceneMedia assets={assets} stylePack={stylePack} />
        </AbsoluteFill>
      ) : null}
      <AbsoluteFill style={{padding: "150px 190px", justifyContent: "center"}}>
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
            fontSize: 82,
            lineHeight: 1.12,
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
          }}
        >
          {attribution}
        </AnimatedText>
      </AbsoluteFill>
    </EditorialFrame>
  );
};
