import {AbsoluteFill} from "remotion";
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
  const video = assets.find(
    (asset) => (asset.kind === "motion" || asset.kind === "video") && asset.src,
  );
  const image = assets.find((asset) => asset.src);

  if (video?.src) {
    return <AssetVideo src={video.src} />;
  }
  if (image?.src) {
    return <AssetImage src={image.src} fit={fit} />;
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
