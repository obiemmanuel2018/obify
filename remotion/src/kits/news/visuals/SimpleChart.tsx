import {AbsoluteFill, Easing, interpolate, useCurrentFrame} from "remotion";
import {AnimatedCounter} from "remotion-bits";
import {SceneMedia} from "../../../components/SceneMedia";
import type {PatternComponent} from "../../../registry/types";
import {firstText, numericItems} from "./shared";
import {resolveNewsStyleTokens} from "../styleTokens";

export const SimpleChart: PatternComponent = ({scene, assets, stylePack}) => {
  const frame = useCurrentFrame();
  const tokens = resolveNewsStyleTokens({stylePack, scene});
  const values = numericItems(scene.props).slice(0, 5);
  const max = Math.max(...values.map((item) => item.value), 1);
  const title = firstText(scene.props, ["title", "caption"], "Market / tech read");
  const heroRaw = values[0]?.value ?? Number(firstText(scene.props, ["value"], "72"));
  const hero = Number.isFinite(heroRaw) ? heroRaw : 72;
  const label = values[0]?.label ?? firstText(scene.props, ["label", "source"], "impact score");
  const reveal = interpolate(frame, [8, 34], [0, 1], {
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
          right: 78,
          bottom: 86,
          width: 440,
          padding: "20px 22px 22px",
          background: tokens.overlays.dataPanel,
          border: "1px solid rgba(255,255,255,0.16)",
          borderTop: `4px solid ${stylePack.colors.accent}`,
          boxShadow: tokens.overlays.panelShadow,
          backdropFilter: `blur(${tokens.overlays.panelBlur}px)`,
          opacity: reveal,
          transform: `translateX(${(1 - reveal) * 28}px)`,
        }}
      >
        <div style={{color: stylePack.colors.accent, fontFamily: tokens.fonts.label, fontSize: 14, fontWeight: tokens.weights.label, textTransform: "uppercase", marginBottom: 13}}>
          {limitText(title, 48)}
        </div>
        <div style={{display: "grid", gridTemplateColumns: "118px 1fr", gap: 16, alignItems: "center"}}>
          <AnimatedCounter
            transition={{values: [0, hero], duration: 44}}
            style={{color: stylePack.colors.signal, fontFamily: tokens.fonts.display, fontSize: 70, lineHeight: 0.92, fontWeight: 860}}
          />
          <div style={{fontFamily: tokens.fonts.body, fontSize: 22, fontWeight: 760, lineHeight: 1.12}}>
            {limitText(label, 32)}
            <div style={{fontSize: 15, color: stylePack.colors.paper, opacity: 0.7, marginTop: 7, fontWeight: 500}}>
              {values.length > 1 ? `${values.length} reported measures` : "reported measure"}
            </div>
          </div>
        </div>
        <div style={{height: 94, marginTop: 22, display: "flex", alignItems: "flex-end", gap: 12}}>
          {(values.length ? values : [{label: "policy", value: 54}, {label: "supply", value: 70}, {label: "risk", value: 42}, {label: "review", value: 82}]).map((item, index) => {
            const barReveal = interpolate(frame, [24 + index * 5, 52 + index * 5], [0, 1], {
              easing: Easing.bezier(0.16, 1, 0.3, 1),
              extrapolateLeft: "clamp",
              extrapolateRight: "clamp",
            });
            return (
              <div key={`${item.label}-${index}`} style={{display: "grid", gap: 8, justifyItems: "center", flex: 1}}>
                <span
                  style={{
                    display: "block",
                    width: 20,
                    height: Math.max(10, (item.value / max) * 78) * barReveal,
                    background: index === 0 ? stylePack.colors.signal : "rgba(255,255,255,0.28)",
                  }}
                />
                <span style={{fontFamily: tokens.fonts.label, fontSize: 12, color: stylePack.colors.paper, opacity: 0.72}}>
                  {limitText(item.label, 10)}
                </span>
              </div>
            );
          })}
        </div>
      </div>
    </AbsoluteFill>
  );
};

const limitText = (text: string, max: number) =>
  text.length > max ? `${text.slice(0, Math.max(0, max - 1)).trim()}...` : text;
