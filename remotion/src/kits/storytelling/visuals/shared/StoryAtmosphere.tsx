import {AbsoluteFill} from "remotion";
import type {StylePack} from "../../../../schema";

export const StoryAtmosphere = ({
  stylePack,
  glow,
  bottom = false,
}: {
  stylePack: StylePack;
  glow: number;
  bottom?: boolean;
}) => (
  <>
    <AbsoluteFill
      style={{
        background: bottom
          ? `linear-gradient(180deg, transparent 42%, rgba(0,0,0,${glow + 0.25}) 100%)`
          : `radial-gradient(circle at 30% 32%, ${stylePack.colors.accent}33, transparent 34%), radial-gradient(circle at 72% 58%, ${stylePack.colors.cool}36, transparent 38%), rgba(0,0,0,${glow})`,
      }}
    />
    <AbsoluteFill
      style={{
        opacity: 0.08,
        backgroundImage: `repeating-radial-gradient(circle at 16px 18px, ${stylePack.colors.paper} 0 1px, transparent 1px 8px)`,
        backgroundSize: "42px 42px",
        mixBlendMode: "screen",
      }}
    />
  </>
);
