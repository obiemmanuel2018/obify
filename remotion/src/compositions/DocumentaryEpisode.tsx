import {AbsoluteFill} from "remotion";
import {SceneSequence} from "../components/SceneSequence";
import type {EpisodeProps} from "../schema";

export const defaultDocumentaryProps = {
  timeline: {
    width: 1920,
    height: 1080,
    fps: 30,
    durationInFrames: 450,
    scenes: [
      {sceneId: "scene-01", from: 0, durationInFrames: 450},
    ],
  },
  presentation: {
    version: 1,
    templateFamily: "documentary",
    stylePack: "documentary_editorial",
    seed: "documentary-preview",
    scenes: [
      {
        sceneId: "scene-01",
        pattern: "kinetic_quote",
        variant: "word_blur_reveal",
        intensity: "medium",
        props: {
          quote: "Every archive begins with a question.",
          attribution: "OBIFY DOCUMENTARY",
        },
      },
    ],
    events: {},
  },
  stylePack: {
    id: "documentary_editorial",
    fonts: {
      display: "Georgia",
      body: "Arial",
      mono: "Courier New",
    },
    colors: {
      ink: "#17191c",
      paper: "#f1eee7",
      accent: "#b4493d",
      signal: "#d8a94a",
      cool: "#54717a",
    },
  },
  assets: {},
} satisfies EpisodeProps;

export const DocumentaryEpisode = (props: EpisodeProps) => (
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
