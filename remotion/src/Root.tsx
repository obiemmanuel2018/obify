import type {CalculateMetadataFunction} from "remotion";
import {Composition, Folder} from "remotion";
import {
  DocumentaryEpisode,
  defaultDocumentaryProps,
} from "./compositions/DocumentaryEpisode";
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
    <Folder name="Documentary">
      <Composition
        id="DocumentaryEpisode"
        component={DocumentaryEpisode}
        schema={episodePropsSchema}
        defaultProps={defaultDocumentaryProps}
        calculateMetadata={calculateMetadata}
        durationInFrames={defaultDocumentaryProps.timeline.durationInFrames}
        width={defaultDocumentaryProps.timeline.width}
        height={defaultDocumentaryProps.timeline.height}
        fps={defaultDocumentaryProps.timeline.fps}
      />
    </Folder>
  );
};
