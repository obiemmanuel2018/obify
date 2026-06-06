import {Sequence, useVideoConfig} from "remotion";
import type {EpisodeProps} from "../schema";
import {SceneMedia} from "./SceneMedia";
import {PresentationSceneRenderer} from "../profiles/PresentationSceneRenderer";

export const SceneSequence = ({
  props,
  sceneId,
  from,
  durationInFrames,
}: {
  props: EpisodeProps;
  sceneId: string;
  from: number;
  durationInFrames: number;
}) => {
  const {fps} = useVideoConfig();
  const assets = props.assets[sceneId] ?? [];
  const presentationScene = props.presentation?.scenes.find(
    (scene) => scene.scene_id === sceneId,
  );
  return (
    <Sequence
      from={from}
      durationInFrames={durationInFrames}
      premountFor={fps}
    >
      {presentationScene ? (
        <PresentationSceneRenderer
          assets={assets}
          scene={presentationScene}
          stylePack={props.stylePack}
        />
      ) : (
        <SceneMedia assets={assets} stylePack={props.stylePack} />
      )}
    </Sequence>
  );
};
