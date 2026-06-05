import {AbsoluteFill, Easing, interpolate, useCurrentFrame} from "remotion";
import type {PatternComponent} from "../../../registry/types";
import {SceneMedia} from "../../../components/SceneMedia";
import {NewsFrame, NewsPanel, firstText} from "./shared";
import {resolveNewsStyleTokens} from "../styleTokens";

export const HeadlineCard: PatternComponent = ({scene, assets, stylePack}) => {
  const frame = useCurrentFrame();
  const tokens = resolveNewsStyleTokens({stylePack, scene});
  const title = firstText(scene.props, ["title", "headline"], "Developing story");
  const caption = firstText(scene.props, ["caption", "context"], "");
  const wipe = interpolate(frame, [0, 22], [-100, 0], {
    easing: Easing.bezier(0.16, 1, 0.3, 1),
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  return (
    <NewsFrame stylePack={stylePack}>
      <SceneMedia assets={assets} stylePack={stylePack} fit="cover" />
      <AbsoluteFill style={{background: tokens.overlays.baseDim}} />
      <AbsoluteFill
        style={{
          background: `linear-gradient(90deg, ${stylePack.colors.accent} 0 5px, transparent 5px)`,
          transform: `translateX(${wipe}%)`,
          opacity: tokens.overlays.headlineAccentOpacity,
        }}
      />
      <AbsoluteFill style={{justifyContent: "flex-end", padding: "0 84px 72px"}}>
        <NewsPanel
          style={{
            maxWidth: 610,
            padding: "16px 20px 18px",
            border: "1px solid rgba(255,255,255,0.11)",
            borderLeft: `4px solid ${stylePack.colors.accent}`,
            background: tokens.overlays.headlinePanel,
            boxShadow: "0 18px 48px rgba(0,0,0,0.20)",
            backdropFilter: `blur(${tokens.overlays.panelBlur}px)`,
          }}
        >
          {tokens.labelPolicy.showBaseHeadlineLabel ? (
            <div style={{color: stylePack.colors.accent, fontFamily: tokens.fonts.label, fontSize: tokens.typeScale.label, fontWeight: tokens.weights.label, textTransform: "uppercase", marginBottom: 8}}>
              {scene.variant.includes("breaking") ? "Breaking" : "Report"}
            </div>
          ) : null}
          <div
            style={{
              color: stylePack.colors.paper,
              fontFamily: tokens.fonts.display,
              fontSize: tokens.typeScale.headline,
              fontWeight: tokens.weights.headline,
              letterSpacing: 0,
              lineHeight: 1.06,
              textShadow: "0 7px 24px rgba(0,0,0,0.58)",
            }}
          >
            {limitText(title, 58)}
          </div>
          {caption ? (
            <div style={{fontFamily: tokens.fonts.body, fontSize: tokens.typeScale.caption, lineHeight: 1.18, marginTop: 9, opacity: 0.88}}>
              {limitText(caption, 82)}
            </div>
          ) : null}
        </NewsPanel>
      </AbsoluteFill>
    </NewsFrame>
  );
};

const limitText = (text: string, max: number) =>
  text.length > max ? `${text.slice(0, Math.max(0, max - 1)).trim()}...` : text;
