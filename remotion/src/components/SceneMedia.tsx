import type {CSSProperties} from "react";
import {Video} from "@remotion/media";
import {
  AbsoluteFill,
  Img,
  Sequence,
  interpolate,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import type {SceneAsset, StylePack} from "../schema";

const assetSource = (src: string) =>
  src.startsWith("public:") ? staticFile(src.slice("public:".length)) : src;
type MediaFit = "cover" | "contain";

export const SceneMedia = ({
  assets,
  stylePack,
  fit = "cover",
}: {
  assets: SceneAsset[];
  stylePack: StylePack;
  fit?: "cover" | "contain";
}) => {
  const frame = useCurrentFrame();
  const mediaAssets = assets.filter((asset) => asset.src);
  const activeAsset =
    mediaAssets.find((asset) => {
      const from = asset.from ?? 0;
      const duration = asset.durationInFrames ?? Number.POSITIVE_INFINITY;
      return frame >= from && frame < from + duration;
    }) ?? mediaAssets[0];

  if (!activeAsset?.src) {
    return <MissingMedia stylePack={stylePack} />;
  }

  return (
    <Sequence
      from={activeAsset.from ?? 0}
      durationInFrames={activeAsset.durationInFrames}
    >
      <DirectedMediaAsset asset={activeAsset} fit={fit} stylePack={stylePack} />
    </Sequence>
  );
};

const DirectedMediaAsset = ({
  asset,
  fit,
  stylePack,
}: {
  asset: SceneAsset;
  fit: "cover" | "contain";
  stylePack: StylePack;
}) => {
  const frame = useCurrentFrame();
  const {durationInFrames, fps} = useVideoConfig();
  const duration = asset.durationInFrames ?? durationInFrames;
  const objectFit = mediaFit(asset, fit);
  const direction = directedStyle(asset, frame, duration, fps);
  const filter = gradeFilter(asset);
  const isVideo = asset.kind === "motion" || asset.kind === "video";

  return (
    <AbsoluteFill style={{backgroundColor: stylePack.colors.ink, overflow: "hidden"}}>
      <AbsoluteFill
        style={{
          transform: direction.transform,
          transformOrigin: direction.transformOrigin,
          filter,
          willChange: "transform, filter",
        }}
      >
        {isVideo ? (
          <Video
            src={assetSource(asset.src as string)}
            muted
            loop
            objectFit={objectFit}
            style={mediaVideoStyle(direction.objectPosition)}
          />
        ) : (
          <Img
            src={assetSource(asset.src as string)}
            style={mediaStyle(objectFit, direction.objectPosition)}
          />
        )}
      </AbsoluteFill>
      <GradeOverlays asset={asset} stylePack={stylePack} />
    </AbsoluteFill>
  );
};

const MissingMedia = ({stylePack}: {stylePack: StylePack}) => (
  <AbsoluteFill
    style={{
      backgroundColor: stylePack.colors.ink,
      justifyContent: "center",
      alignItems: "center",
      color: stylePack.colors.paper,
      fontFamily: stylePack.fonts.mono,
      fontSize: 28,
    }}
  >
    Awaiting scene media
  </AbsoluteFill>
);

const mediaStyle = (
  objectFit: MediaFit,
  objectPosition: CSSProperties["objectPosition"],
): CSSProperties => ({
  width: "100%",
  height: "100%",
  objectFit,
  objectPosition,
});

const mediaDimensions: CSSProperties = {
  width: "100%",
  height: "100%",
};

const mediaVideoStyle = (
  objectPosition: CSSProperties["objectPosition"],
): CSSProperties => ({
  ...mediaDimensions,
  objectPosition,
});

const mediaFit = (
  asset: SceneAsset,
  fallback: "cover" | "contain",
): MediaFit => {
  if (asset.fit === "contain") {
    return "contain";
  }
  return fallback;
};

const directedStyle = (
  asset: SceneAsset,
  frame: number,
  durationInFrames: number,
  fps: number,
) => {
  const progress = interpolate(
    frame,
    [0, Math.max(1, durationInFrames - 1)],
    [0, 1],
    {extrapolateLeft: "clamp", extrapolateRight: "clamp"},
  );
  const intensity = intensityScale(asset.camera?.intensity, asset.shotType);
  const move = asset.camera?.move ?? moveFromKenBurns(asset.kenBurns);
  const anchor = asset.camera?.anchor ?? anchorFromShot(asset.shotType);
  const settleFrames = Math.max(0, (asset.camera?.settle_last_sec ?? 0) * fps);
  const settle =
    settleFrames > 0
      ? interpolate(
          frame,
          [Math.max(0, durationInFrames - settleFrames), durationInFrames],
          [1, 0],
          {extrapolateLeft: "clamp", extrapolateRight: "clamp"},
        )
      : 1;
  const motion = motionProfile(move, progress, intensity * settle);

  return {
    transform: [
      `translate3d(${motion.x}px, ${motion.y}px, 0)`,
      `scale(${motion.scale})`,
      `rotate(${motion.rotate}deg)`,
    ].join(" "),
    transformOrigin: transformOrigin(anchor),
    objectPosition: objectPosition(anchor),
  };
};

const motionProfile = (
  move: string,
  progress: number,
  intensity: number,
) => {
  const drift = 34 * intensity;
  const push = 0.045 * intensity;
  if (move === "pull_back" || move.includes("zoom_out")) {
    return {x: 0, y: 0, scale: 1.04 + push - progress * push, rotate: 0};
  }
  if (move === "pan" || move.includes("pan_left")) {
    return {x: drift - progress * drift * 2, y: 0, scale: 1.045, rotate: 0};
  }
  if (move.includes("pan_right")) {
    return {x: -drift + progress * drift * 2, y: 0, scale: 1.045, rotate: 0};
  }
  if (move.includes("pan_up")) {
    return {x: 0, y: drift - progress * drift * 2, scale: 1.045, rotate: 0};
  }
  if (move.includes("pan_down")) {
    return {x: 0, y: -drift + progress * drift * 2, scale: 1.045, rotate: 0};
  }
  if (move === "drift") {
    return {
      x: Math.sin(progress * Math.PI * 2) * drift * 0.22,
      y: Math.cos(progress * Math.PI * 2) * drift * 0.16,
      scale: 1.035,
      rotate: (progress - 0.5) * intensity * 0.5,
    };
  }
  if (move === "orbit") {
    return {
      x: Math.sin(progress * Math.PI) * drift * 0.5,
      y: Math.cos(progress * Math.PI) * drift * 0.18,
      scale: 1.045 + progress * push,
      rotate: (progress - 0.5) * intensity * 1.4,
    };
  }
  if (move === "dolly_zoom") {
    return {x: 0, y: 0, scale: 1.015 + progress * push * 1.8, rotate: 0};
  }
  if (move === "locked" || move === "hold") {
    return {x: 0, y: 0, scale: 1.01, rotate: 0};
  }
  return {x: 0, y: 0, scale: 1.02 + progress * push, rotate: 0};
};

const moveFromKenBurns = (kenBurns?: string | null) => {
  if (!kenBurns) {
    return "slow_push";
  }
  if (kenBurns.includes("hold")) {
    return "hold";
  }
  return kenBurns;
};

const intensityScale = (
  intensity?: string,
  shotType?: string | null,
) => {
  const cameraScale =
    intensity === "dramatic" ? 1.45 : intensity === "normal" ? 1.0 : 0.68;
  if (shotType === "detail" || shotType === "insert" || shotType === "closeup") {
    return cameraScale * 1.12;
  }
  if (shotType === "final_hold") {
    return cameraScale * 0.72;
  }
  return cameraScale;
};

const anchorFromShot = (shotType?: string | null) => {
  if (shotType === "detail" || shotType === "insert") {
    return "object_right";
  }
  return "center";
};

const transformOrigin = (anchor: string) => {
  if (anchor === "face_left_third") {
    return "34% 46%";
  }
  if (anchor === "object_right") {
    return "68% 52%";
  }
  if (anchor === "horizon") {
    return "50% 36%";
  }
  return "50% 50%";
};

const objectPosition = (anchor: string): CSSProperties["objectPosition"] => {
  if (anchor === "face_left_third") {
    return "34% 50%";
  }
  if (anchor === "object_right") {
    return "68% 50%";
  }
  if (anchor === "horizon") {
    return "50% 36%";
  }
  return "50% 50%";
};

const gradeFilter = (asset: SceneAsset) => {
  const grade = asset.grade;
  const contrast =
    grade?.contrast === "strong" ? 1.14 : grade?.contrast === "soft" ? 0.94 : 1;
  const saturation =
    grade?.saturation === "rich"
      ? 1.12
      : grade?.saturation === "restrained"
        ? 0.78
        : 1;
  const warmth =
    grade?.temperature === "warm"
      ? "sepia(0.16) hue-rotate(-5deg)"
      : grade?.temperature === "cool"
        ? "saturate(0.92) hue-rotate(8deg)"
        : "";
  const focus = asset.camera?.move === "rack_focus" ? "blur(0.5px)" : "";
  return [`contrast(${contrast})`, `saturate(${saturation})`, warmth, focus]
    .filter(Boolean)
    .join(" ");
};

const GradeOverlays = ({
  asset,
  stylePack,
}: {
  asset: SceneAsset;
  stylePack: StylePack;
}) => {
  const vignette = asset.grade?.vignette;
  const grain = asset.grade?.grain;
  return (
    <>
      {vignette && vignette !== "none" ? (
        <AbsoluteFill
          style={{
            background: `radial-gradient(circle at 50% 46%, transparent 48%, rgba(0,0,0,${
              vignette === "strong" ? 0.14 : 0.08
            }) 100%)`,
          }}
        />
      ) : null}
      {grain && grain !== "none" ? (
        <AbsoluteFill
          style={{
            opacity: grain === "visible" ? 0.2 : 0.1,
            mixBlendMode: "overlay",
            backgroundImage: `repeating-radial-gradient(circle at 12px 18px, ${stylePack.colors.paper} 0 1px, transparent 1px 7px)`,
            backgroundSize: "36px 36px",
          }}
        />
      ) : null}
    </>
  );
};
