import {Easing, interpolate, useCurrentFrame} from "remotion";
import type {StylePack} from "../../../../schema";

export const BreakingRail = ({stylePack, text}: {stylePack: StylePack; text: string}) => {
  const frame = useCurrentFrame();
  const y = interpolate(frame, [0, 30], [-18, 0], {
    easing: Easing.bezier(0.16, 1, 0.3, 1),
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  return (
    <div
      style={{
        position: "absolute",
        left: 90,
        top: 40,
        height: 30,
        backgroundColor: "rgba(10,13,17,0.46)",
        borderLeft: `4px solid ${stylePack.colors.accent}`,
        borderRight: "1px solid rgba(255,255,255,0.14)",
        color: stylePack.colors.paper,
        display: "flex",
        alignItems: "center",
        padding: "0 16px 0 14px",
        fontFamily: `${stylePack.fonts.body}, Aptos, "Segoe UI", Inter, Arial, sans-serif`,
        fontSize: 14,
        fontWeight: 800,
        letterSpacing: 0,
        textTransform: "uppercase",
        transform: `translateY(${y}px)`,
      }}
    >
      {limitText(text, 34)}
    </div>
  );
};

const limitText = (text: string, max: number) =>
  text.length > max ? `${text.slice(0, Math.max(0, max - 1)).trim()}...` : text;
