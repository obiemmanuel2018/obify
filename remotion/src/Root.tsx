import type {CalculateMetadataFunction} from "remotion";
import {Composition, Folder} from "remotion";
import {EpisodeComposition} from "./compositions/EpisodeComposition";
import {defaultEpisodeProps} from "./previewData/defaultEpisode";
import {episodePropsSchema, type EpisodeProps} from "./schema";

const calculateMetadata: CalculateMetadataFunction<EpisodeProps> = ({props}) => {
  const parsed = episodePropsSchema.parse(props);
  return {
    durationInFrames: parsed.timeline.durationInFrames,
    width: parsed.timeline.width,
    height: parsed.timeline.height,
    fps: parsed.timeline.fps,
    props: parsed,
    defaultOutName: "documentary-visual-master.mp4",
  };
};

export const RemotionRoot = () => {
  return (
    <Folder name="Renderer">
      <Composition
        id="Episode"
        component={EpisodeComposition}
        schema={episodePropsSchema}
        defaultProps={defaultEpisodeProps}
        calculateMetadata={calculateMetadata}
        durationInFrames={defaultEpisodeProps.timeline.durationInFrames}
        width={defaultEpisodeProps.timeline.width}
        height={defaultEpisodeProps.timeline.height}
        fps={defaultEpisodeProps.timeline.fps}
      />
    </Folder>
  );
};
