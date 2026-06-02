import {Sequence, useVideoConfig} from "remotion";
import type {EpisodeProps} from "../schema";
import {PresentationPattern} from "../patterns";
import {PresentationEventLayer} from "./PresentationEventLayer";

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
  const assets = props.assets[sceneId] ?? [];
  return (
    <Sequence
      from={from}
      durationInFrames={durationInFrames}
      premountFor={fps}
    >
      <PresentationPattern
        templateFamily={props.presentation.templateFamily}
        scene={scene}
        assets={assets}
        stylePack={props.stylePack}
      />
      <PresentationEventLayer
        templateFamily={props.presentation.templateFamily}
        baseScene={scene}
        events={props.presentation.events[sceneId] ?? []}
        assets={assets}
        stylePack={props.stylePack}
      />
    </Sequence>
  );
};
