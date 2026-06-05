import {AbsoluteFill} from "remotion";
import {SceneMedia} from "../../../components/SceneMedia";
import type {SceneAsset, ResolvedScene, StylePack} from "../../../schema";
import {EditorialFrame, firstText, useEditorialEntrance} from "./shared";

export const TimelineBeat = ({
  scene,
  assets,
  stylePack,
}: {
  scene: ResolvedScene;
  assets: SceneAsset[];
  stylePack: StylePack;
}) => {
  const enter = useEditorialEntrance();
  const dateAsset = assets.find((asset) => asset.kind === "date");
  const hasMedia = assets.some((asset) => asset.src);
  const date = dateAsset?.text ?? firstText(scene.props, ["date"], "DATE");
  const title = firstText(scene.props, ["title", "caption"], "A turning point");
  return (
    <EditorialFrame stylePack={stylePack}>
      {hasMedia ? (
        <AbsoluteFill style={{opacity: 0.3}}>
          <SceneMedia assets={assets} stylePack={stylePack} />
        </AbsoluteFill>
      ) : null}
      <AbsoluteFill style={{justifyContent: "center", padding: 160}}>
        <div
          style={{
            height: 3,
            width: `${enter * 100}%`,
            backgroundColor: stylePack.colors.signal,
          }}
        />
        <div
          style={{
            marginTop: 38,
            color: stylePack.colors.signal,
            fontFamily: stylePack.fonts.mono,
            fontSize: 32,
            opacity: enter,
          }}
        >
          {date}
        </div>
        <div
          style={{
            marginTop: 18,
            color: stylePack.colors.paper,
            fontFamily: stylePack.fonts.display,
            fontSize: 86,
            opacity: enter,
          }}
        >
          {title}
        </div>
      </AbsoluteFill>
    </EditorialFrame>
  );
};
