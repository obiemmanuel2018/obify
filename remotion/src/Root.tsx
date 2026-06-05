import type {CalculateMetadataFunction} from "remotion";
import {Composition, Folder} from "remotion";
import {EpisodeComposition} from "./compositions/EpisodeComposition";
import {NewsComponentLab} from "./compositions/NewsComponentLab";
import {NewsComponentVariantGallery} from "./compositions/NewsComponentVariantGallery";
import {NewsFormatToneGallery} from "./compositions/NewsFormatToneGallery";
import {PropDrivenOverlayGallery} from "./compositions/PropDrivenOverlayGallery";
import {defaultEpisodeProps} from "./previewData/defaultEpisode";
import {
  VisualReviewBoard,
  visualReviewBoardPropsSchema,
} from "./compositions/VisualReviewBoard";
import {
  documentaryReviewBoardProps,
  eventReviewBoardProps,
  newsReviewBoardProps,
  storytellingReviewBoardProps,
  visualReviewBoardProps,
} from "./previewData/visualReviewBoard";
import {patternGalleryProps} from "./previewData/patternGallery";
import {episodePropsSchema, type EpisodeProps} from "./schema";
import type {VisualReviewBoardProps} from "./compositions/VisualReviewBoard";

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

const calculateReviewBoardMetadata: CalculateMetadataFunction<VisualReviewBoardProps> = ({props}) => {
  const parsed = visualReviewBoardPropsSchema.parse(props);
  return {
    durationInFrames: parsed.timeline.durationInFrames,
    width: parsed.timeline.width,
    height: parsed.timeline.height,
    fps: parsed.timeline.fps,
    props: parsed,
    defaultOutName: "visual-review-board.png",
  };
};

export const RemotionRoot = () => {
  const reviewBoards = [
    {id: "VisualReviewBoard", props: visualReviewBoardProps},
    {id: "DocumentaryReviewBoard", props: documentaryReviewBoardProps},
    {id: "NewsReviewBoard", props: newsReviewBoardProps},
    {id: "StorytellingReviewBoard", props: storytellingReviewBoardProps},
    {id: "EventReviewBoard", props: eventReviewBoardProps},
  ];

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
      <Composition
        id="PatternGallery"
        component={EpisodeComposition}
        schema={episodePropsSchema}
        defaultProps={patternGalleryProps}
        calculateMetadata={calculateMetadata}
        durationInFrames={patternGalleryProps.timeline.durationInFrames}
        width={patternGalleryProps.timeline.width}
        height={patternGalleryProps.timeline.height}
        fps={patternGalleryProps.timeline.fps}
      />
      <Folder name="Component-Lab">
        <Composition
          id="NewsComponentLab"
          component={NewsComponentLab}
          durationInFrames={180}
          width={1920}
          height={1080}
          fps={30}
        />
        <Composition
          id="NewsComponentVariantGallery"
          component={NewsComponentVariantGallery}
          durationInFrames={180}
          width={1920}
          height={1080}
          fps={30}
        />
        <Composition
          id="PropDrivenOverlayGallery"
          component={PropDrivenOverlayGallery}
          durationInFrames={150}
          width={1920}
          height={1080}
          fps={30}
        />
        <Composition
          id="NewsFormatToneGallery"
          component={NewsFormatToneGallery}
          durationInFrames={150}
          width={1920}
          height={1080}
          fps={30}
        />
      </Folder>
      <Folder name="Review-Lab">
        {reviewBoards.map((sheet) => (
          <Composition
            key={sheet.id}
            id={sheet.id}
            component={VisualReviewBoard}
            schema={visualReviewBoardPropsSchema}
            defaultProps={sheet.props}
            calculateMetadata={calculateReviewBoardMetadata}
            durationInFrames={sheet.props.timeline.durationInFrames}
            width={sheet.props.timeline.width}
            height={sheet.props.timeline.height}
            fps={sheet.props.timeline.fps}
          />
        ))}
      </Folder>
    </Folder>
  );
};
