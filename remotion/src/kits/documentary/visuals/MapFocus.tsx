import {AbsoluteFill, Easing, interpolate, useCurrentFrame} from "remotion";
import {SceneMedia} from "../../../components/SceneMedia";
import type {SceneAsset, ResolvedScene, StylePack} from "../../../schema";
import {EditorialFrame, firstText, useEditorialEntrance} from "./shared";

export const MapFocus = ({
  scene,
  assets,
  stylePack,
}: {
  scene: ResolvedScene;
  assets: SceneAsset[];
  stylePack: StylePack;
}) => {
  const frame = useCurrentFrame();
  const enter = useEditorialEntrance();
  const location = firstText(scene.props, ["location", "caption"], "LOCATION CONTEXT");
  const trace = interpolate(frame, [18, 92], [0, 1], {
    easing: Easing.bezier(0.16, 1, 0.3, 1),
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const pulse = interpolate(frame % 54, [0, 18, 54], [0.45, 1, 0.45], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  return (
    <EditorialFrame stylePack={stylePack}>
      <SceneMedia assets={assets} stylePack={stylePack} fit="contain" />
      <AbsoluteFill style={{backgroundColor: "rgba(23,25,28,0.24)"}} />
      <AbsoluteFill
        style={{
          opacity: 0.24,
          backgroundImage: `linear-gradient(${stylePack.colors.paper} 1px, transparent 1px), linear-gradient(90deg, ${stylePack.colors.paper} 1px, transparent 1px)`,
          backgroundSize: "96px 96px",
        }}
      />
      <svg
        viewBox="0 0 1920 1080"
        style={{position: "absolute", inset: 0, width: "100%", height: "100%"}}
      >
        <path
          d="M250 720 C 430 590, 520 410, 720 455 S 1020 740, 1210 620 S 1430 355, 1675 410"
          fill="none"
          stroke={stylePack.colors.signal}
          strokeWidth="9"
          strokeLinecap="round"
          strokeDasharray="1280"
          strokeDashoffset={1280 - 1280 * trace}
          opacity="0.86"
        />
        <path
          d="M250 720 C 430 590, 520 410, 720 455 S 1020 740, 1210 620 S 1430 355, 1675 410"
          fill="none"
          stroke={stylePack.colors.accent}
          strokeWidth="3"
          strokeLinecap="round"
          strokeDasharray="18 20"
          strokeDashoffset={-frame * 1.6}
          opacity={trace}
        />
        {[
          [720, 455],
          [1210, 620],
          [1675, 410],
        ].map(([cx, cy], index) => (
          <g key={`${cx}-${cy}`} opacity={trace}>
            <circle cx={cx} cy={cy} r={22 + pulse * 10} fill="none" stroke={stylePack.colors.accent} strokeWidth="5" opacity={0.38} />
            <circle cx={cx} cy={cy} r={12} fill={index === 2 ? stylePack.colors.signal : stylePack.colors.accent} />
          </g>
        ))}
      </svg>
      <div
        style={{
          position: "absolute",
          left: 86,
          bottom: 76,
          padding: "18px 24px",
          borderLeft: `5px solid ${stylePack.colors.signal}`,
          backgroundColor: stylePack.colors.ink,
          color: stylePack.colors.paper,
          fontFamily: stylePack.fonts.mono,
          fontSize: 28,
          opacity: enter,
          boxShadow: "0 18px 48px rgba(0,0,0,0.35)",
          transform: `translateY(${20 - enter * 20}px)`,
        }}
      >
        {location}
      </div>
    </EditorialFrame>
  );
};
