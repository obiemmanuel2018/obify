import {AbsoluteFill, Easing, interpolate, useCurrentFrame} from "remotion";
import type {PatternComponent} from "../../../registry/types";
import {Backdrop, BreakingRail, NewsFrame, NewsPanel, firstText} from "./shared";
import {resolveNewsStyleTokens} from "../styleTokens";

export const NewsMapFocus: PatternComponent = ({scene, assets, stylePack}) => {
  const frame = useCurrentFrame();
  const tokens = resolveNewsStyleTokens({stylePack, scene});
  const location = firstText(scene.props, ["location", "caption", "title"], "Location context");
  const trace = interpolate(frame, [14, 72], [0, 1], {
    easing: Easing.bezier(0.16, 1, 0.3, 1),
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  return (
    <NewsFrame stylePack={stylePack}>
      <Backdrop assets={assets} stylePack={stylePack} opacity={0.48} />
      {tokens.labelPolicy.showTopRail ? <BreakingRail stylePack={stylePack} text="LOCATION" /> : null}
      <AbsoluteFill
        style={{
          opacity: 0.2,
          backgroundImage: `linear-gradient(${stylePack.colors.paper} 1px, transparent 1px), linear-gradient(90deg, ${stylePack.colors.paper} 1px, transparent 1px)`,
          backgroundSize: "84px 84px",
        }}
      />
      <svg viewBox="0 0 1920 1080" style={{position: "absolute", inset: 0, width: "100%", height: "100%"}}>
        <path
          d="M270 690 C 470 530, 690 520, 870 610 S 1180 710, 1450 430"
          fill="none"
          stroke={stylePack.colors.signal}
          strokeWidth="10"
          strokeLinecap="round"
          strokeDasharray="1040"
          strokeDashoffset={1040 - 1040 * trace}
        />
        <circle cx="1450" cy="430" r={18 + trace * 18} fill="none" stroke={stylePack.colors.accent} strokeWidth="6" opacity={trace} />
        <circle cx="1450" cy="430" r="12" fill={stylePack.colors.accent} opacity={trace} />
      </svg>
      <AbsoluteFill style={{justifyContent: "flex-start", alignItems: "flex-end", padding: "72px 84px"}}>
        <NewsPanel style={{width: 410, padding: "13px 16px", background: tokens.overlays.dataPanel, borderTop: `3px solid ${stylePack.colors.accent}`, boxShadow: tokens.overlays.panelShadow, backdropFilter: `blur(${tokens.overlays.panelBlur}px)`}}>
          <div style={{height: 2, width: "100%", background: stylePack.colors.accent, marginBottom: 9, opacity: 0.86}} />
          <div style={{fontFamily: tokens.fonts.body, fontSize: 22, fontWeight: 760, lineHeight: 1.08}}>
            {limitText(location, 42)}
          </div>
        </NewsPanel>
      </AbsoluteFill>
    </NewsFrame>
  );
};

const limitText = (text: string, max: number) =>
  text.length > max ? `${text.slice(0, Math.max(0, max - 1)).trim()}...` : text;
