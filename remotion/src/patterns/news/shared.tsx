import type {CSSProperties, ReactNode} from "react";
import {AbsoluteFill, Easing, interpolate, useCurrentFrame} from "remotion";
import type {StylePack} from "../../schema";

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
        borderTop: `9px solid ${stylePack.colors.accent}`,
        boxShadow: "inset 0 0 0 1px rgba(255,255,255,0.08)",
      }}
    />
  </AbsoluteFill>
);

export const NewsPanel = ({
  children,
  style,
}: {
  children: ReactNode;
  style?: CSSProperties;
}) => {
  const frame = useCurrentFrame();
  const opacity = interpolate(frame, [0, 14], [0, 1], {
    easing: Easing.bezier(0.16, 1, 0.3, 1),
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const y = interpolate(frame, [0, 14], [18, 0], {
    easing: Easing.bezier(0.16, 1, 0.3, 1),
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  return (
    <div style={{opacity, transform: `translateY(${y}px)`, ...style}}>
      {children}
    </div>
  );
};

export const firstText = (
  props: Record<string, unknown>,
  keys: string[],
  fallback = "",
) => {
  for (const key of keys) {
    const value = props[key];
    if (typeof value === "string" && value.trim()) {
      return value;
    }
    if (typeof value === "number" && Number.isFinite(value)) {
      return String(value);
    }
  }
  return fallback;
};

export const textItems = (props: Record<string, unknown>) => {
  const items = props.items;
  if (!Array.isArray(items)) {
    return [];
  }
  return items.flatMap((item): string[] => {
    if (typeof item === "string" && item.trim()) {
      return [item.trim()];
    }
    if (!item || typeof item !== "object" || Array.isArray(item)) {
      return [];
    }
    const text = (item as Record<string, unknown>).text;
    return typeof text === "string" && text.trim() ? [text.trim()] : [];
  });
};

export const sourceLine = (props: Record<string, unknown>) =>
  firstText(props, ["source", "attribution", "context"], "");
