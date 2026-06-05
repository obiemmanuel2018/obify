import {AbsoluteFill, Easing, interpolate, useCurrentFrame} from "remotion";
import type {PatternComponent} from "../../../registry/types";
import {Backdrop, BreakingRail, ComparisonCell, NewsFrame, NewsPanel, firstText, textItems} from "./shared";
import {resolveNewsStyleTokens} from "../styleTokens";

export const ComparisonCard: PatternComponent = ({scene, assets, stylePack}) => {
  const frame = useCurrentFrame();
  const tokens = resolveNewsStyleTokens({stylePack, scene});
  const items = textItems(scene.props).slice(0, 2);
  const left = items[0] ?? firstText(scene.props, ["before", "left"], "Before");
  const right = items[1] ?? firstText(scene.props, ["after", "right"], "Now");
  const title = firstText(scene.props, ["title", "caption"], "What changed");
  const divider = interpolate(frame, [16, 46], [0, 1], {
    easing: Easing.bezier(0.16, 1, 0.3, 1),
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  return (
    <NewsFrame stylePack={stylePack}>
      <Backdrop assets={assets} stylePack={stylePack} opacity={0.68} overlay="balanced" />
      {tokens.labelPolicy.showTopRail ? <BreakingRail stylePack={stylePack} text="Verified context" /> : null}
      <AbsoluteFill style={{justifyContent: "flex-end", padding: "0 84px 72px"}}>
        <NewsPanel style={{width: 610, background: tokens.overlays.dataPanel, boxShadow: tokens.overlays.panelShadow, backdropFilter: `blur(${tokens.overlays.panelBlur}px)`}}>
          <div style={{borderLeft: `5px solid ${stylePack.colors.accent}`, paddingLeft: 18}}>
            <div style={{color: stylePack.colors.paper, fontFamily: tokens.fonts.label, fontSize: 15, fontWeight: tokens.weights.label, opacity: 0.72, textTransform: "uppercase"}}>
              Context shift
            </div>
            <div style={{fontFamily: tokens.fonts.display, fontSize: 44, fontWeight: tokens.weights.headline, lineHeight: 1.02, marginTop: 8}}>
              {limitText(title, 44)}
            </div>
          </div>
          <div style={{display: "grid", gridTemplateColumns: "1fr", gap: 10, marginTop: 18}}>
            <ComparisonCell stylePack={stylePack} label="Earlier account" text={left} />
            <ComparisonCell stylePack={stylePack} label="Latest record" text={right} emphasis />
          </div>
          <div
            style={{
              marginTop: 14,
              height: 3,
              width: `${divider * 100}%`,
              background: `linear-gradient(90deg, ${stylePack.colors.cool}, ${stylePack.colors.accent})`,
              opacity: 0.86,
            }}
          />
        </NewsPanel>
      </AbsoluteFill>
    </NewsFrame>
  );
};

const limitText = (text: string, max: number) =>
  text.length > max ? `${text.slice(0, Math.max(0, max - 1)).trim()}...` : text;
