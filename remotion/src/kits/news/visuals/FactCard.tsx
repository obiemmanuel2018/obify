import {AbsoluteFill, Easing, interpolate, useCurrentFrame} from "remotion";
import type {PatternComponent} from "../../../registry/types";
import {Backdrop, BreakingRail, NewsFrame, NewsPanel, firstText, sourceLine} from "./shared";
import {resolveNewsStyleTokens} from "../styleTokens";

export const FactCard: PatternComponent = ({scene, assets, stylePack}) => {
  const frame = useCurrentFrame();
  const tokens = resolveNewsStyleTokens({stylePack, scene});
  const value = firstText(scene.props, ["value"], "0");
  const label = firstText(scene.props, ["label", "title", "caption"], "Reported fact");
  const source = sourceLine(scene.props);
  const valueScale = interpolate(frame, [0, 18, 36], [0.82, 1.06, 1], {
    easing: Easing.bezier(0.16, 1, 0.3, 1),
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  return (
    <NewsFrame stylePack={stylePack}>
      <Backdrop assets={assets} stylePack={stylePack} opacity={0.62} overlay="balanced" />
      {tokens.labelPolicy.showTopRail ? <BreakingRail stylePack={stylePack} text="Reported figure" /> : null}
      <AbsoluteFill style={{justifyContent: "flex-end", alignItems: "flex-start", padding: "0 92px 82px"}}>
        <NewsPanel style={{width: 620, padding: "18px 22px 20px", background: tokens.overlays.dataPanel, borderTop: `4px solid ${stylePack.colors.accent}`, boxShadow: tokens.overlays.panelShadow, backdropFilter: `blur(${tokens.overlays.panelBlur}px)`}}>
          <div style={{height: 3, width: 150, background: stylePack.colors.accent, marginBottom: 15, opacity: 0.92}} />
          <div
            style={{
              color: stylePack.colors.paper,
              fontFamily: tokens.fonts.display,
              fontSize: 118,
              fontWeight: 860,
              letterSpacing: 0,
              lineHeight: 0.9,
              transform: `scale(${valueScale})`,
              transformOrigin: "left center",
            }}
          >
            {limitText(value, 12)}
          </div>
          <div style={{fontFamily: tokens.fonts.body, fontSize: 26, fontWeight: 720, lineHeight: 1.13, marginTop: 12, opacity: 0.9}}>
            {limitText(label, 76)}
          </div>
          {source ? (
            <div style={{color: stylePack.colors.signal, fontFamily: tokens.fonts.label, fontSize: 15, fontWeight: 750, marginTop: 14, textTransform: "uppercase"}}>
              {limitText(source, 54)}
            </div>
          ) : null}
        </NewsPanel>
      </AbsoluteFill>
    </NewsFrame>
  );
};

const limitText = (text: string, max: number) =>
  text.length > max ? `${text.slice(0, Math.max(0, max - 1)).trim()}...` : text;
