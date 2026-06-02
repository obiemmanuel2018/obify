import {AbsoluteFill, Sequence, useCurrentFrame} from "remotion";
import type {SceneAsset, StylePack} from "../schema";
import {AssetImage} from "./AssetImage";
import {AssetVideo} from "./AssetVideo";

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

  if (
    activeAsset?.src &&
    (activeAsset.kind === "motion" || activeAsset.kind === "video")
  ) {
    return (
      <Sequence
        from={activeAsset.from ?? 0}
        durationInFrames={activeAsset.durationInFrames}
      >
        <AssetVideo src={activeAsset.src} />
      </Sequence>
    );
  }
  if (activeAsset?.src) {
    return (
      <Sequence
        from={activeAsset.from ?? 0}
        durationInFrames={activeAsset.durationInFrames}
      >
        <AssetImage src={activeAsset.src} fit={fit} />
      </Sequence>
    );
  }
  return (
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
};
