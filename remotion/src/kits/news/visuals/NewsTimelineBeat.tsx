import {AbsoluteFill, Easing, interpolate, useCurrentFrame} from "remotion";
import type {PatternComponent} from "../../../registry/types";
import {Backdrop, BreakingRail, Eyebrow, NewsFrame, NewsPanel, firstText} from "./shared";
import {resolveNewsStyleTokens} from "../styleTokens";

export const NewsTimelineBeat: PatternComponent = ({scene, assets, stylePack}) => {
  const frame = useCurrentFrame();
  const tokens = resolveNewsStyleTokens({stylePack, scene});
  const date = firstText(scene.props, ["date", "timestamp", "value"], "NOW");
  const title = firstText(scene.props, ["title", "caption"], "What changed");
  const progress = interpolate(frame, [12, 64], [0, 1], {
    easing: Easing.bezier(0.16, 1, 0.3, 1),
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  return (
    <NewsFrame stylePack={stylePack}>
      <Backdrop assets={assets} stylePack={stylePack} opacity={0.22} />
      {tokens.labelPolicy.showTopRail ? <BreakingRail stylePack={stylePack} text="TIMELINE" /> : null}
      <AbsoluteFill style={{justifyContent: "center", padding: "0 130px"}}>
        <NewsPanel style={{maxWidth: 1300, background: tokens.overlays.dataPanel, boxShadow: tokens.overlays.panelShadow, backdropFilter: `blur(${tokens.overlays.panelBlur}px)`}}>
          {tokens.labelPolicy.showDataEyebrow ? <Eyebrow stylePack={stylePack} text="Timeline" /> : null}
          <div style={{display: "flex", alignItems: "center", gap: 30}}>
            <div style={{color: stylePack.colors.signal, fontFamily: tokens.fonts.mono, fontSize: 56, fontWeight: 900}}>
              {date}
            </div>
            <div style={{height: 5, flex: 1, backgroundColor: "rgba(255,255,255,0.16)"}}>
              <div style={{height: "100%", width: `${progress * 100}%`, backgroundColor: stylePack.colors.accent}} />
            </div>
          </div>
          <div style={{fontFamily: tokens.fonts.display, fontSize: 72, fontWeight: 900, lineHeight: 1.02, marginTop: 32}}>
            {title}
          </div>
        </NewsPanel>
      </AbsoluteFill>
    </NewsFrame>
  );
};
