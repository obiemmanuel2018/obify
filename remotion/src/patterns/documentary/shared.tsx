import type {ReactNode} from "react";
import {AbsoluteFill, Easing, interpolate, useCurrentFrame} from "remotion";
import type {StylePack} from "../../schema";

export const EditorialFrame = ({
  stylePack,
  children,
}: {
  stylePack: StylePack;
  children: ReactNode;
}) => (
  <AbsoluteFill
    style={{
      backgroundColor: stylePack.colors.ink,
      color: stylePack.colors.paper,
      fontFamily: stylePack.fonts.body,
      overflow: "hidden",
    }}
  >
    {children}
  </AbsoluteFill>
);

export const useEditorialEntrance = () => {
  const frame = useCurrentFrame();
  return interpolate(frame, [0, 36], [0, 1], {
    easing: Easing.bezier(0.16, 1, 0.3, 1),
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
};

export const firstText = (
  props: Record<string, unknown>,
  keys: string[],
  fallback: string,
) => {
  for (const key of keys) {
    const value = props[key];
    if (typeof value === "string" && value.trim()) {
      return value;
    }
  }
  return fallback;
};
