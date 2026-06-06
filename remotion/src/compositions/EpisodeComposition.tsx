import {AbsoluteFill} from "remotion";
import {SceneSequence} from "../components/SceneSequence";
import type {EpisodeProps} from "../schema";

export const EpisodeComposition = (props: EpisodeProps) => {
  return (
    <AbsoluteFill style={{backgroundColor: props.stylePack.colors.ink}}>
      {props.timeline.scenes.map((scene) => (
        <SceneSequence
          key={scene.sceneId}
          props={props}
          sceneId={scene.sceneId}
          from={scene.from}
          durationInFrames={scene.durationInFrames}
        />
      ))}
    </AbsoluteFill>
  );
};
