import {AbsoluteFill} from "remotion";
import {SceneSequence} from "../components/SceneSequence";
import {evaluateEpisodeAgainstRegistry} from "../registry/quality";
import type {EpisodeProps} from "../schema";

export const EpisodeComposition = (props: EpisodeProps) => {
  const findings = evaluateEpisodeAgainstRegistry(props);
  if (findings.length > 0) {
    console.warn(
      "Obify Remotion registry quality findings:\n"
      + findings.map((finding) => `${finding.sceneId}: ${finding.message}`).join("\n"),
    );
  }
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
