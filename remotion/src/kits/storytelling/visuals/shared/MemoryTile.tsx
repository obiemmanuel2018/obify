import {AbsoluteFill, Easing, Img, interpolate, staticFile, useCurrentFrame} from "remotion";
import type {StylePack} from "../../../../schema";

export const MemoryTile = ({src, index, stylePack}: {src: string; index: number; stylePack: StylePack}) => {
  const frame = useCurrentFrame();
  const reveal = interpolate(frame, [index * 8, index * 8 + 28], [0, 1], {
    easing: Easing.bezier(0.16, 1, 0.3, 1),
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  return (
    <div
      style={{
        position: "relative",
        overflow: "hidden",
        backgroundColor: stylePack.colors.ink,
        opacity: reveal,
        transform: `translateY(${28 - reveal * 28}px) rotate(${(index % 2 === 0 ? -1 : 1) * 1.2}deg)`,
        boxShadow: "0 18px 58px rgba(0,0,0,0.34)",
      }}
    >
      <Img src={src.startsWith("public:") ? staticFile(src.slice("public:".length)) : src} style={{width: "100%", height: "100%", objectFit: "cover"}} />
      <AbsoluteFill style={{boxShadow: "inset 0 0 90px rgba(0,0,0,0.28)"}} />
    </div>
  );
};
