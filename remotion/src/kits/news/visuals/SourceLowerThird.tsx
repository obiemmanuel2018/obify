import {AbsoluteFill, Easing, interpolate, useCurrentFrame} from "remotion";
import {SceneMedia} from "../../../components/SceneMedia";
import type {PatternComponent} from "../../../registry/types";
import {firstText} from "./shared";
import {resolveNewsStyleTokens} from "../styleTokens";

export const SourceLowerThird: PatternComponent = ({scene, assets, stylePack}) => {
  const frame = useCurrentFrame();
  const tokens = resolveNewsStyleTokens({stylePack, scene});
  const source = firstText(scene.props, ["source", "title"], "Source");
  const context = firstText(scene.props, ["context", "caption", "date"], "");
  const reveal = interpolate(frame, [0, 22], [0, 1], {
    easing: Easing.bezier(0.16, 1, 0.3, 1),
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  return (
    <AbsoluteFill style={{backgroundColor: stylePack.colors.ink, color: stylePack.colors.paper, overflow: "hidden"}}>
      <SceneMedia assets={assets} stylePack={stylePack} fit="cover" />
      <AbsoluteFill style={{background: tokens.overlays.baseDim}} />
      <div
        style={{
          position: "absolute",
          left: 72,
          right: 72,
          bottom: 62,
          minHeight: 78,
          display: "grid",
          gridTemplateColumns: "5px 1fr auto",
          gap: 22,
          alignItems: "center",
          padding: "18px 22px",
          background: tokens.overlays.sourcePanel,
          border: "1px solid rgba(255,255,255,0.14)",
          boxShadow: tokens.overlays.panelShadow,
          backdropFilter: `blur(${tokens.overlays.panelBlur}px)`,
          opacity: reveal,
          transform: `translateY(${(1 - reveal) * 20}px)`,
        }}
      >
        <span style={{height: "100%", minHeight: 58, background: stylePack.colors.accent}} />
        <div>
          <div style={{color: stylePack.colors.accent, fontFamily: tokens.fonts.label, fontSize: 15, fontWeight: 900, textTransform: "uppercase", marginBottom: 6}}>
            {tokens.labelPolicy.sourceEyebrow}
          </div>
          <div style={{fontFamily: tokens.fonts.body, fontSize: 29, fontWeight: 800, lineHeight: 1.12}}>
            {source}
          </div>
          {context ? (
            <div style={{fontFamily: tokens.fonts.body, color: stylePack.colors.paper, fontSize: 21, lineHeight: 1.22, opacity: 0.82, marginTop: 6}}>
              {context}
            </div>
          ) : null}
        </div>
        <div style={{fontFamily: tokens.fonts.label, color: stylePack.colors.signal, fontSize: 18, fontWeight: 800}}>
          VERIFIED CONTEXT
        </div>
      </div>
    </AbsoluteFill>
  );
};
