import {Sequence, useVideoConfig} from "remotion";
import type {EpisodeProps} from "../schema";
import {PresentationPattern} from "../patterns";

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
      <PresentationPattern
        templateFamily={props.presentation.templateFamily}
        scene={scene}
        assets={props.assets[sceneId] ?? []}
        stylePack={props.stylePack}
      />
    </Sequence>
  );
};
