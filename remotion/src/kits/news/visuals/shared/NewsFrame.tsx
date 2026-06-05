import type {CSSProperties, ReactNode} from "react";
import {AbsoluteFill} from "remotion";
import type {StylePack} from "../../../../schema";

export const NewsFrame = ({
  children,
  stylePack,
  style,
}: {
  children: ReactNode;
  stylePack: StylePack;
  style?: CSSProperties;
}) => (
  <AbsoluteFill
    style={{
      overflow: "hidden",
      backgroundColor: stylePack.colors.ink,
      color: stylePack.colors.paper,
      ...style,
    }}
  >
    {children}
    <AbsoluteFill
      style={{
        pointerEvents: "none",
        borderTop: `4px solid ${stylePack.colors.accent}`,
        boxShadow: "inset 0 0 0 1px rgba(255,255,255,0.06)",
      }}
    />
  </AbsoluteFill>
);
