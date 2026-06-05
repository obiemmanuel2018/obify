import type {EpisodeProps} from "../schema";

const gallerySceneFrames = 120;

export const patternGalleryProps = {
  timeline: {
    width: 1920,
    height: 1080,
    fps: 30,
    durationInFrames: gallerySceneFrames * 10,
    scenes: [
      {sceneId: "full-frame", from: gallerySceneFrames * 0, durationInFrames: gallerySceneFrames},
      {sceneId: "chapter", from: gallerySceneFrames * 1, durationInFrames: gallerySceneFrames},
      {sceneId: "archive", from: gallerySceneFrames * 2, durationInFrames: gallerySceneFrames},
      {sceneId: "quote", from: gallerySceneFrames * 3, durationInFrames: gallerySceneFrames},
      {sceneId: "evidence", from: gallerySceneFrames * 4, durationInFrames: gallerySceneFrames},
      {sceneId: "map", from: gallerySceneFrames * 5, durationInFrames: gallerySceneFrames},
      {sceneId: "timeline", from: gallerySceneFrames * 6, durationInFrames: gallerySceneFrames},
      {sceneId: "data", from: gallerySceneFrames * 7, durationInFrames: gallerySceneFrames},
      {sceneId: "record", from: gallerySceneFrames * 8, durationInFrames: gallerySceneFrames},
      {sceneId: "board", from: gallerySceneFrames * 9, durationInFrames: gallerySceneFrames},
    ],
  },
  presentation: {
    version: 1,
    templateFamily: "documentary",
    stylePack: "documentary_gallery",
    seed: "pattern-gallery",
    scenes: [
      {
        sceneId: "full-frame",
        pattern: "full_frame_visual",
        variant: "slow_push",
        intensity: "medium",
        props: {},
        metadata: {purpose: "Establish the visual world"},
      },
      {
        sceneId: "chapter",
        pattern: "chapter_card",
        variant: "signal_line_reveal",
        intensity: "high",
        props: {
          title: "The File Opens",
          caption: "A new part of the record",
        },
        metadata: {purpose: "Open a new chapter with momentum"},
      },
      {
        sceneId: "archive",
        pattern: "archive_focus",
        variant: "document_hold",
        intensity: "medium",
        props: {
          caption: "EXHIBIT A / THE IMAGE THAT REFRAMED THE CASE",
        },
        metadata: {purpose: "Frame a source as evidence"},
      },
      {
        sceneId: "quote",
        pattern: "kinetic_quote",
        variant: "word_blur_reveal",
        intensity: "high",
        props: {
          quote: "The evidence was not hidden. It was waiting for someone to notice the pattern.",
          attribution: "OBIFY PATTERN GALLERY",
        },
        metadata: {purpose: "Land the central claim"},
      },
      {
        sceneId: "evidence",
        pattern: "evidence_split",
        variant: "case_notes",
        intensity: "high",
        props: {
          title: "THREE DETAILS SURVIVED THE FIRST ACCOUNT",
          items: [
            "The object appears in two separate records.",
            "The route places the witness near the archive.",
            "The final page changes the sequence of events.",
          ],
        },
        metadata: {purpose: "Turn source material into proof"},
      },
      {
        sceneId: "map",
        pattern: "map_focus",
        variant: "route_trace",
        intensity: "medium",
        props: {
          location: "ROUTE / VERIFIED MOVEMENT",
          caption: "Route context",
        },
        metadata: {purpose: "Make geography part of the argument"},
      },
      {
        sceneId: "timeline",
        pattern: "timeline_beat",
        variant: "turning_point",
        intensity: "medium",
        props: {
          date: "04:18 PM",
          title: "The account changes after the second document appears",
        },
        metadata: {purpose: "Clarify the chronology shift"},
      },
      {
        sceneId: "data",
        pattern: "data_moment",
        variant: "number_reveal",
        intensity: "medium",
        props: {
          value: 73,
          postfix: "%",
          label: "of the original statement depended on one unverified timeline",
        },
        metadata: {purpose: "Make the measured fact memorable"},
      },
      {
        sceneId: "record",
        pattern: "typewritten_record",
        variant: "typed_page",
        intensity: "medium",
        props: {
          title: "ARCHIVE NOTE / INTERNAL MEMO",
          body: "The record does not explain itself. It waits for context, timing, and one careful reader.",
        },
        metadata: {purpose: "Let the record speak"},
      },
      {
        sceneId: "board",
        pattern: "cinematic_3d_board",
        variant: "evidence_board",
        intensity: "high",
        props: {
          title: "What The Scene Needs To Prove",
          items: [
            "A visual anchor with texture",
            "A short argument on screen",
            "A motion pattern worth watching",
          ],
        },
        metadata: {purpose: "Stage the evidence in space"},
      },
    ],
    events: {
      "full-frame": [
        {
          id: "full-frame-lower-third",
          sceneId: "full-frame",
          component: "source_lower_third",
          from: 36,
          durationInFrames: 66,
          variant: "identity",
          placement: "lower_left",
          weight: "normal",
          props: {
            source: "Preview Gallery",
            context: "Full-frame visual with source overlay",
          },
          display: {},
          childTimings: [],
          metadata: {},
        },
      ],
      "quote": [
        {
          id: "quote-data-callout",
          sceneId: "quote",
          component: "data_moment",
          from: 58,
          durationInFrames: 54,
          variant: "detail",
          placement: "top_right",
          weight: "strong",
          props: {
            value: "01",
            label: "Critical line",
          },
          display: {},
          childTimings: [],
          metadata: {},
        },
      ],
      "timeline": [
        {
          id: "timeline-record-callout",
          sceneId: "timeline",
          component: "typewritten_record",
          from: 48,
          durationInFrames: 66,
          variant: "record",
          placement: "right_rail",
          weight: "normal",
          props: {
            title: "Context",
            body: "A compact overlay can carry evidence while the base scene keeps moving.",
          },
          display: {},
          childTimings: [],
          metadata: {},
        },
      ],
    },
  },
  stylePack: {
    id: "documentary_gallery",
    fonts: {
      display: "Georgia",
      body: "Arial",
      mono: "Courier New",
    },
    colors: {
      ink: "#15161a",
      paper: "#f3efe6",
      accent: "#b94a3d",
      signal: "#d7a84f",
      cool: "#557780",
    },
  },
  assets: {
    "full-frame": [
      {
        id: "archive-board",
        kind: "still",
        src: "public:preview-assets/archive-board.svg",
        shotType: "establishing",
        kenBurns: "push_pan_right",
        camera: {move: "slow_push", intensity: "normal", anchor: "center"},
        grade: {temperature: "cool", contrast: "strong", saturation: "restrained", vignette: "subtle", grain: "fine"},
      },
    ],
    archive: [
      {
        id: "document-detail",
        kind: "still",
        src: "public:preview-assets/document-detail.svg",
        shotType: "detail",
        kenBurns: "subtle_zoom_in",
        camera: {move: "slow_push", intensity: "subtle", anchor: "object_right"},
        grade: {temperature: "warm", contrast: "normal", saturation: "restrained", vignette: "subtle", grain: "visible"},
      },
    ],
    chapter: [
      {
        id: "archive-board",
        kind: "still",
        src: "public:preview-assets/archive-board.svg",
        shotType: "establishing",
        camera: {move: "pull_back", intensity: "normal", anchor: "center"},
        grade: {temperature: "cool", contrast: "strong", saturation: "restrained", vignette: "strong", grain: "fine"},
      },
    ],
    quote: [
      {
        id: "archive-board",
        kind: "still",
        src: "public:preview-assets/archive-board.svg",
        shotType: "medium",
        kenBurns: "drift",
        camera: {move: "drift", intensity: "normal", anchor: "center"},
        grade: {temperature: "cool", contrast: "strong", saturation: "restrained", vignette: "strong", grain: "fine"},
      },
    ],
    evidence: [
      {
        id: "evidence-table",
        kind: "still",
        src: "public:preview-assets/evidence-table.svg",
        shotType: "insert",
        kenBurns: "pan_left_settle",
        camera: {move: "pan", intensity: "normal", anchor: "object_right", settle_last_sec: 0.7},
        grade: {temperature: "neutral", contrast: "strong", saturation: "normal", vignette: "subtle", grain: "fine"},
      },
    ],
    map: [
      {
        id: "route-map",
        kind: "map",
        src: "public:preview-assets/route-map.svg",
        shotType: "insert",
        camera: {move: "pan", intensity: "subtle", anchor: "horizon", settle_last_sec: 0.8},
        grade: {temperature: "cool", contrast: "normal", saturation: "rich", vignette: "subtle", grain: "fine"},
      },
    ],
    timeline: [
      {
        id: "route-map",
        kind: "still",
        src: "public:preview-assets/route-map.svg",
        shotType: "insert",
        kenBurns: "pan_right_settle",
        camera: {move: "pan", intensity: "subtle", anchor: "horizon", settle_last_sec: 0.8},
        grade: {temperature: "cool", contrast: "normal", saturation: "rich", vignette: "subtle", grain: "fine"},
      },
      {id: "timeline-date", kind: "date", text: "04:18 PM"},
    ],
    data: [
      {
        id: "evidence-table",
        kind: "still",
        src: "public:preview-assets/evidence-table.svg",
        shotType: "detail",
        camera: {move: "pull_back", intensity: "subtle", anchor: "object_right"},
        grade: {temperature: "neutral", contrast: "soft", saturation: "restrained", vignette: "none", grain: "fine"},
      },
    ],
    record: [
      {
        id: "document-detail",
        kind: "still",
        src: "public:preview-assets/document-detail.svg",
        shotType: "closeup",
        camera: {move: "locked", intensity: "subtle", anchor: "center"},
        grade: {temperature: "warm", contrast: "soft", saturation: "restrained", vignette: "none", grain: "visible"},
      },
    ],
    board: [
      {
        id: "archive-board",
        kind: "still",
        src: "public:preview-assets/archive-board.svg",
        shotType: "establishing",
        camera: {move: "orbit", intensity: "dramatic", anchor: "center"},
        grade: {temperature: "cool", contrast: "strong", saturation: "restrained", vignette: "strong", grain: "fine"},
      },
    ],
  },
} satisfies EpisodeProps;
