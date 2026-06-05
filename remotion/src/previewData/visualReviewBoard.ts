import newsPreviewJson from "./news-props.json";
import storytellingPreviewJson from "./storytelling-props.json";
import {visualReviewBoardPropsSchema, type VisualReviewBoardProps} from "../compositions/VisualReviewBoard";
import {episodePropsSchema} from "../schema";
import {patternGalleryProps} from "./patternGallery";

const newsPreviewProps = episodePropsSchema.parse(newsPreviewJson);
const storytellingPreviewProps = episodePropsSchema.parse(storytellingPreviewJson);

const baseTimeline = {
  width: 1920,
  height: 1080,
  fps: 30,
  durationInFrames: 1,
};

const episodes = {
  documentary: patternGalleryProps,
  news: newsPreviewProps,
  storytelling: storytellingPreviewProps,
};

const tiles = [
  {
    id: "doc-chapter",
    episodeKey: "documentary",
    label: "Documentary Chapter",
    note: "chapter card / editorial reveal",
    frame: 150,
    badge: "documentary",
  },
  {
    id: "doc-evidence",
    episodeKey: "documentary",
    label: "Evidence Split",
    note: "source material into argument",
    frame: 520,
    badge: "evidence",
  },
  {
    id: "doc-map",
    episodeKey: "documentary",
    label: "Map Context",
    note: "route trace / geography beat",
    frame: 660,
    badge: "map",
  },
  {
    id: "doc-record",
    episodeKey: "documentary",
    label: "Typewritten Record",
    note: "archive note / paper texture",
    frame: 1010,
    badge: "record",
  },
  {
    id: "doc-data",
    episodeKey: "documentary",
    label: "Data Moment",
    note: "measured fact / visual proof",
    frame: 910,
    badge: "data",
  },
  {
    id: "doc-board",
    episodeKey: "documentary",
    label: "Evidence Wall",
    note: "pinned proof / connected clues",
    frame: 1130,
    badge: "board",
  },
  {
    id: "news-headline",
    episodeKey: "news",
    label: "News Headline",
    note: "latest / breaking information",
    frame: 90,
    badge: "news",
  },
  {
    id: "news-fact",
    episodeKey: "news",
    label: "News Fact Card",
    note: "single number with source",
    frame: 170,
    badge: "fact",
  },
  {
    id: "news-comparison-event",
    episodeKey: "news",
    label: "Timed Comparison",
    note: "voiceover-synced event rail",
    frame: 285,
    badge: "event",
  },
  {
    id: "news-map",
    episodeKey: "news",
    label: "News Map Focus",
    note: "reported location / context",
    frame: 405,
    badge: "map",
  },
  {
    id: "news-timeline",
    episodeKey: "news",
    label: "News Timeline",
    note: "chronology beat / timestamp",
    frame: 525,
    badge: "time",
  },
  {
    id: "story-opening",
    episodeKey: "storytelling",
    label: "Story Opening",
    note: "narrative chapter atmosphere",
    frame: 90,
    badge: "story",
  },
  {
    id: "story-line-event",
    episodeKey: "storytelling",
    label: "Character Cue",
    note: "line with lower-third event",
    frame: 150,
    badge: "event",
  },
  {
    id: "story-character",
    episodeKey: "storytelling",
    label: "Character Card",
    note: "identity / emotional context",
    frame: 285,
    badge: "story",
  },
  {
    id: "story-memory-event",
    episodeKey: "storytelling",
    label: "Memory Fragments",
    note: "timed emotional evidence rail",
    frame: 405,
    badge: "event",
  },
  {
    id: "story-turn",
    episodeKey: "storytelling",
    label: "Transition Bridge",
    note: "turning point / mood shift",
    frame: 535,
    badge: "turn",
  },
] satisfies VisualReviewBoardProps["tiles"];

const createReviewBoard = ({
  title,
  subtitle,
  tileIds,
}: {
  title: string;
  subtitle: string;
  tileIds: string[];
}) =>
  visualReviewBoardPropsSchema.parse({
    title,
    subtitle,
    timeline: baseTimeline,
    episodes,
    tiles: tileIds.map((id) => {
      const tile = tiles.find((candidate) => candidate.id === id);
      if (!tile) {
        throw new Error(`Unknown preview tile: ${id}`);
      }
      return tile;
    }),
  } satisfies VisualReviewBoardProps);

export const visualReviewBoardProps = createReviewBoard({
  title: "Visual Review Board",
  subtitle: "Real frozen Remotion frames for documentary, news, storytelling, map, and event review",
  tileIds: [
    "doc-chapter",
    "doc-evidence",
    "doc-map",
    "news-headline",
    "news-comparison-event",
    "news-map",
    "story-opening",
    "story-line-event",
    "story-memory-event",
  ],
});

export const documentaryReviewBoardProps = createReviewBoard({
  title: "Documentary Review",
  subtitle: "Editorial chapters, evidence, maps, data, and record treatments",
  tileIds: [
    "doc-chapter",
    "doc-evidence",
    "doc-map",
    "doc-record",
    "doc-data",
    "doc-board",
  ],
});

export const newsReviewBoardProps = createReviewBoard({
  title: "News Review",
  subtitle: "Breaking headlines, facts, comparisons, maps, and chronology",
  tileIds: [
    "news-headline",
    "news-fact",
    "news-comparison-event",
    "news-map",
    "news-timeline",
  ],
});

export const storytellingReviewBoardProps = createReviewBoard({
  title: "Storytelling Review",
  subtitle: "Narrative openings, character cues, memories, and turning points",
  tileIds: [
    "story-opening",
    "story-line-event",
    "story-character",
    "story-memory-event",
    "story-turn",
  ],
});

export const eventReviewBoardProps = createReviewBoard({
  title: "Event Sync Review",
  subtitle: "Voiceover-timed overlays and cue rails across news and storytelling",
  tileIds: [
    "news-comparison-event",
    "story-line-event",
    "story-memory-event",
  ],
});
