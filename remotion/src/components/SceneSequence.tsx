import {Sequence, useVideoConfig} from "remotion";
import type {EpisodeProps} from "../schema";
import {resolvePatternComponent} from "../registry/visualRegistry";
import {PresentationEventLayer} from "./PresentationEventLayer";
import {PresentationLayoutLayer} from "./PresentationLayoutLayer";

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
  const sceneLayout = props.presentationOperatingContract?.layout.scenes.find(
    (item) => item.scene_id === sceneId,
  );
  const PatternComponent = resolvePatternComponent({
    family: props.presentation.templateFamily,
    pattern: scene.pattern,
  });
  return (
    <Sequence
      from={from}
      durationInFrames={durationInFrames}
      premountFor={fps}
    >
      <PatternComponent
        scene={scene}
        assets={assets}
        stylePack={props.stylePack}
      />
      <PresentationLayoutLayer
        scene={scene}
        layout={sceneLayout}
        stylePack={props.stylePack}
      />
      <PresentationEventLayer
        templateFamily={props.presentation.templateFamily}
        baseScene={scene}
        events={sceneLayout ? [] : props.presentation.events[sceneId] ?? []}
        assets={assets}
        stylePack={props.stylePack}
      />
    </Sequence>
  );
};
