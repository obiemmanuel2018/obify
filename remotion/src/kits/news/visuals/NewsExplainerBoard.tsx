import {AbsoluteFill, Easing, interpolate, useCurrentFrame} from "remotion";
import {SceneMedia} from "../../../components/SceneMedia";
import type {PatternComponent, VisualComponentContract} from "../../../registry/types";
import {firstText, textItems} from "./shared";
import {resolveNewsStyleTokens} from "../styleTokens";

export const NewsExplainerBoard: PatternComponent = ({scene, assets, stylePack}) => {
  const frame = useCurrentFrame();
  const tokens = resolveNewsStyleTokens({stylePack, scene});
  const title = firstText(scene.props, ["title", "caption"], "What changed");
  const items = textItems(scene.props).slice(0, 3);
  const source = firstText(scene.props, ["source", "attribution"], "Verified context");
  const railReveal = interpolate(frame, [0, 24], [0, 1], {
    easing: Easing.bezier(0.16, 1, 0.3, 1),
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  return (
    <AbsoluteFill style={{backgroundColor: stylePack.colors.ink, color: stylePack.colors.paper, overflow: "hidden"}}>
      <SceneMedia assets={assets} stylePack={stylePack} fit="cover" />
      <AbsoluteFill style={{background: tokens.overlays.baseDim}} />

      {tokens.labelPolicy.showTopRail ? (
        <div
          style={{
            position: "absolute",
            left: 72,
            right: 72,
            top: 54,
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            opacity: railReveal,
            transform: `translateY(${(1 - railReveal) * -14}px)`,
          }}
        >
          <div style={{fontFamily: tokens.fonts.label, fontSize: 19, fontWeight: 820, textTransform: "uppercase"}}>
            Evidence read
          </div>
          <div style={{fontFamily: tokens.fonts.label, color: stylePack.colors.signal, fontSize: 18, fontWeight: 780}}>
            {limitText(source, 34)}
          </div>
        </div>
      ) : null}

      <div style={{position: "absolute", right: 78, top: 146, width: 500, display: "grid", gap: 12}}>
        {(items.length ? items : ["Earlier record", "Latest verified update"]).map((item, index) => {
          const reveal = interpolate(frame, [16 + index * 8, 42 + index * 8], [0, 1], {
            easing: Easing.bezier(0.16, 1, 0.3, 1),
            extrapolateLeft: "clamp",
            extrapolateRight: "clamp",
          });
          const accent = index === 0 ? stylePack.colors.accent : stylePack.colors.signal;
          return (
            <div
              key={`${item}-${index}`}
              style={{
                display: "grid",
                gridTemplateColumns: "14px 1fr",
                gap: 12,
                alignItems: "start",
                padding: "14px 16px",
                background: tokens.overlays.dataPanel,
                border: "1px solid rgba(255,255,255,0.16)",
                boxShadow: tokens.overlays.panelShadow,
                backdropFilter: `blur(${tokens.overlays.panelBlur}px)`,
                opacity: reveal,
                transform: `translateX(${(1 - reveal) * 28}px)`,
              }}
            >
              <span style={{width: 13, height: 13, marginTop: 6, border: `2px solid ${accent}`}} />
              <div>
                <div style={{color: accent, fontFamily: tokens.fonts.label, fontSize: 13, fontWeight: tokens.weights.label, textTransform: "uppercase", marginBottom: 6}}>
                  {index === 0 ? "Control point" : `Evidence ${index + 1}`}
                </div>
                <div style={{fontFamily: tokens.fonts.body, fontSize: 23, fontWeight: 760, lineHeight: 1.1}}>
                  {limitText(item, 58)}
                </div>
              </div>
            </div>
          );
        })}
      </div>

      <div
        style={{
          position: "absolute",
          left: 72,
          bottom: 62,
          width: 560,
          padding: "15px 18px",
          borderLeft: `4px solid ${stylePack.colors.accent}`,
          background: tokens.overlays.headlinePanel,
          opacity: railReveal,
        }}
      >
        <div style={{fontFamily: tokens.fonts.display, fontSize: 40, fontWeight: tokens.weights.headline, lineHeight: 1.05}}>
          {limitText(title, 44)}
        </div>
      </div>
    </AbsoluteFill>
  );
};

export const newsExplainerBoardContract: VisualComponentContract = {
  id: "comparison_card",
  label: "News Explainer Board",
  purpose: "Explain a reported change with a headline thesis and staged verified beats.",
  variants: ["earlier_latest", "before_after", "claim_vs_record", "developing_explainer"],
  requiredProps: ["items"],
  optionalProps: ["title", "source"],
  supportedAssetKinds: ["still", "motion", "video"],
  previewFrames: [36, 78],
  quality: {textSafeArea: "title-safe", motionSafety: "moderate", minimumContrast: "high", requiresMedia: false},
};

const limitText = (text: string, max: number) =>
  text.length > max ? `${text.slice(0, Math.max(0, max - 1)).trim()}...` : text;
