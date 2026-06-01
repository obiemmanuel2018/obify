import {Sequence, useVideoConfig} from "remotion";
import type {EpisodeProps} from "../schema";
import {DocumentaryPattern} from "../patterns/documentary";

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
  const scene = props.presentation.scenes.find((item) => item.sceneId === sceneId);
  if (!scene) {
    throw new Error(`Missing presentation assignment for scene ${sceneId}`);
  }
  return (
    <Sequence
      from={from}
      durationInFrames={durationInFrames}
      premountFor={fps}
    >
      <DocumentaryPattern
        scene={scene}
        assets={props.assets[sceneId] ?? []}
        stylePack={props.stylePack}
      />
    </Sequence>
  );
};
