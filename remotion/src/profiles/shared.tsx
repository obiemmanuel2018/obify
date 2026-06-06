import type {CSSProperties, ReactNode} from "react";
import {Video} from "@remotion/media";
import {
  AbsoluteFill,
  Img,
  interpolate,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import {SceneMedia} from "../components/SceneMedia";
import type {PresentationScene, SceneAsset, StylePack} from "../schema";

export const assetSource = (src: string) =>
  src.startsWith("public:") ? staticFile(src.slice("public:".length)) : src;

export const PresentationMedia = ({
  assets = [],
  scene,
  stylePack,
  children,
}: {
  assets?: SceneAsset[];
  scene: PresentationScene;
  stylePack: StylePack;
  children: ReactNode;
}) => {
  const visual = scene.visual;
  const mediaAssets = assets.filter((asset) => asset.src);
  return (
    <AbsoluteFill style={{backgroundColor: stylePack.colors.ink, overflow: "hidden"}}>
      {mediaAssets.length > 0 ? (
        <SceneMedia assets={mediaAssets} stylePack={stylePack} />
      ) : visual ? (
        <VisualLayer scene={scene} />
      ) : (
        <MissingVisual stylePack={stylePack} />
      )}
      {children}
    </AbsoluteFill>
  );
};

const VisualLayer = ({scene}: {scene: PresentationScene}) => {
  const frame = useCurrentFrame();
  const {durationInFrames} = useVideoConfig();
  const visual = scene.visual;
  if (!visual) {
    return null;
  }
  const progress = interpolate(
    frame,
    [0, Math.max(1, durationInFrames - 1)],
    [0, 1],
    {extrapolateLeft: "clamp", extrapolateRight: "clamp"},
  );
  const isVideo = visual.kind === "motion" || visual.kind === "video";
  const objectFit = visual.fit === "contain" ? "contain" : "cover";
  const objectPosition = focusPosition(visual.focus);
  const motion = visualMotion(scene.motion.mood, progress);

  return (
    <AbsoluteFill
      style={{
        transform: `scale(${motion.scale}) translate3d(${motion.x}px, ${motion.y}px, 0)`,
        transformOrigin: objectPosition,
        willChange: "transform",
      }}
    >
      {isVideo ? (
        <Video
          src={assetSource(visual.src)}
          muted
          loop
          objectFit={objectFit}
          style={{width: "100%", height: "100%", objectPosition}}
        />
      ) : (
        <Img
          src={assetSource(visual.src)}
          style={{
            width: "100%",
            height: "100%",
            objectFit,
            objectPosition,
          }}
        />
      )}
    </AbsoluteFill>
  );
};

const MissingVisual = ({stylePack}: {stylePack: StylePack}) => (
  <AbsoluteFill
    style={{
      background: `linear-gradient(135deg, ${stylePack.colors.ink}, #24272b)`,
      color: stylePack.colors.paper,
      fontFamily: stylePack.fonts.body,
      alignItems: "center",
      justifyContent: "center",
      fontSize: 28,
    }}
  >
    Awaiting scene media
  </AbsoluteFill>
);

const focusPosition = (focus: string): CSSProperties["objectPosition"] => {
  if (focus === "left" || focus === "face") {
    return "35% 50%";
  }
  if (focus === "right" || focus === "object") {
    return "65% 50%";
  }
  if (focus === "top") {
    return "50% 34%";
  }
  if (focus === "bottom") {
    return "50% 68%";
  }
  return "50% 50%";
};

const visualMotion = (mood: string, progress: number) => {
  if (mood === "broadcast") {
    return {scale: 1.018 + progress * 0.018, x: 0, y: 0};
  }
  if (mood === "cinematic") {
    return {scale: 1.025 + progress * 0.03, x: -10 + progress * 20, y: 0};
  }
  if (mood === "emotional") {
    return {scale: 1.02 + progress * 0.024, x: 0, y: 8 - progress * 16};
  }
  if (mood === "data") {
    return {scale: 1.012, x: 0, y: 0};
  }
  return {scale: 1.018 + progress * 0.016, x: 0, y: 0};
};

export const fadeUp = (
  frame: number,
  startFrame: number,
  distance = 18,
): CSSProperties => {
  const opacity = interpolate(
    frame,
    [startFrame, startFrame + 18],
    [0, 1],
    {extrapolateLeft: "clamp", extrapolateRight: "clamp"},
  );
  const y = interpolate(
    frame,
    [startFrame, startFrame + 22],
    [distance, 0],
    {extrapolateLeft: "clamp", extrapolateRight: "clamp"},
  );
  return {
    opacity,
    transform: `translate3d(0, ${y}px, 0)`,
  };
};

export const sceneText = (value?: string | null) => value?.trim() || undefined;

export const clampText = (value: string, maxChars: number) => {
  if (value.length <= maxChars) {
    return value;
  }
  const clipped = value.slice(0, Math.max(0, maxChars - 1)).trimEnd();
  return `${clipped}...`;
};

export const readablePanel = (
  colors: StylePack["colors"],
  opacity = 0.9,
): CSSProperties => ({
  backgroundColor: `rgba(247, 247, 244, ${opacity})`,
  color: colors.ink,
  boxShadow: "0 8px 18px rgba(0, 0, 0, 0.16)",
});
