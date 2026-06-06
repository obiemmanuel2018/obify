import type {EpisodeProps} from "../schema";

export const defaultEpisodeProps = {
  timeline: {
    width: 1920,
    height: 1080,
    fps: 30,
    durationInFrames: 450,
    scenes: [
      {sceneId: "scene-01", from: 0, durationInFrames: 450},
    ],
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
  presentation: {
    version: 1,
    default_profile: "news",
    brand: {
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
    scenes: [
      {
        scene_id: "scene-01",
        profile: "news",
        message: {
          headline: "Policy Shift Announced",
          supporting_line: "Source: agency briefing",
        },
        supporting_line: "Source: agency briefing",
        data_blocks: [],
        timing: {
          duration_in_frames: 450,
          headline_in_frame: 8,
          highlight_in_frame: 171,
        },
        motion: {
          mood: "broadcast",
          visual_move: "slow_push",
          text_reveal: "fade_up",
        },
        safe_area: {
          top: 80,
          right: 96,
          bottom: 92,
          left: 96,
        },
      },
    ],
  },
} satisfies EpisodeProps;
