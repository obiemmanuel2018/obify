import {z} from "zod";

export const cameraMoveSchema = z.enum([
  "slow_push",
  "pull_back",
  "pan",
  "drift",
  "locked",
  "settle",
  "orbit",
  "dolly_zoom",
  "rack_focus",
]);

export const cameraIntensitySchema = z.enum([
  "subtle",
  "normal",
  "dramatic",
]);

export const cameraAnchorSchema = z.enum([
  "center",
  "face_left_third",
  "object_right",
  "horizon",
]);

export const gradeSchema = z.object({
  temperature: z.enum(["neutral", "warm", "cool"]).optional(),
  contrast: z.enum(["soft", "normal", "strong"]).optional(),
  saturation: z.enum(["restrained", "normal", "rich"]).optional(),
  vignette: z.enum(["none", "subtle", "strong"]).optional(),
  grain: z.enum(["none", "fine", "visible"]).optional(),
});

export const cameraSchema = z.object({
  move: cameraMoveSchema.optional(),
  intensity: cameraIntensitySchema.optional(),
  anchor: cameraAnchorSchema.optional(),
  settle_last_sec: z.number().nonnegative().optional(),
});

export const editSchema = z.object({
  emphasis: z.enum(["low", "medium", "high"]).optional(),
  hold_after_sec: z.number().nonnegative().optional(),
  silence_after_sec: z.number().nonnegative().optional(),
  cut_style: z.enum(["normal", "hard", "soft", "delayed", "audio_first", "picture_first"]).optional(),
});

export const sceneAssetSchema = z.object({
  id: z.string().min(1),
  kind: z.enum(["still", "motion", "video", "map", "quote", "date", "title"]),
  from: z.number().int().nonnegative().optional(),
  durationInFrames: z.number().int().positive().optional(),
  src: z.string().min(1).optional(),
  text: z.string().min(1).optional(),
  attribution: z.string().min(1).optional(),
  caption: z.string().min(1).optional(),
  shotType: z.enum(["establishing", "medium", "closeup", "insert", "reaction", "detail", "final_hold"]).nullable().optional(),
  kenBurns: z.string().nullable().optional(),
  fit: z.string().nullable().optional(),
  camera: cameraSchema.nullable().optional(),
  grade: gradeSchema.nullable().optional(),
  edit: editSchema.nullable().optional(),
});

export const presentationProfileSchema = z.enum([
  "news",
  "documentary",
  "storytelling",
  "finance",
  "tech_review",
  "education",
  "sports",
]);

export const presentationVisualSchema = z.object({
  kind: z.enum(["image", "motion", "video"]),
  src: z.string().min(1),
  role: z.enum([
    "hero",
    "evidence",
    "background_context",
    "comparison",
    "portrait",
    "timeline",
  ]),
  focus: z.enum(["center", "left", "right", "top", "bottom", "face", "object"]),
  fit: z.string().min(1),
  asset_id: z.string().min(1).optional(),
});

export const presentationMessageSchema = z.object({
  headline: z.string().min(1),
  supporting_line: z.string().min(1).optional(),
});

export const presentationHighlightSchema = z.object({
  kind: z.enum(["callout", "quote", "number", "location", "fact"]),
  text: z.string().min(1),
  anchor: z.string().min(1),
});

export const presentationTimingSchema = z.object({
  duration_in_frames: z.number().int().positive(),
  headline_in_frame: z.number().int().nonnegative(),
  highlight_in_frame: z.number().int().nonnegative().optional(),
});

export const presentationMotionSchema = z.object({
  mood: z.enum(["calm", "broadcast", "cinematic", "emotional", "data"]),
  visual_move: z.string().min(1),
  text_reveal: z.string().min(1),
});

export const presentationSafeAreaSchema = z.object({
  top: z.number().int().nonnegative(),
  right: z.number().int().nonnegative(),
  bottom: z.number().int().nonnegative(),
  left: z.number().int().nonnegative(),
});

export const presentationBrandSchema = z.object({
  fonts: z.record(z.string(), z.string().min(1)),
  colors: z.record(z.string(), z.string().min(1)),
  logo: z.string().min(1).optional(),
});

export const presentationSceneSchema = z.object({
  scene_id: z.string().min(1),
  profile: presentationProfileSchema,
  visual: presentationVisualSchema.nullable().optional(),
  message: presentationMessageSchema,
  supporting_line: z.string().min(1).optional(),
  highlight: presentationHighlightSchema.nullable().optional(),
  data_blocks: z.array(z.record(z.string(), z.unknown())),
  timing: presentationTimingSchema.nullable().optional(),
  motion: presentationMotionSchema,
  safe_area: presentationSafeAreaSchema,
  layout_variant: z.string().min(1).optional(),
});

export const presentationContractSchema = z.object({
  version: z.literal(1),
  default_profile: presentationProfileSchema,
  brand: presentationBrandSchema,
  scenes: z.array(presentationSceneSchema),
});

export const episodePropsSchema = z.object({
  timeline: z.object({
    width: z.number().int().positive(),
    height: z.number().int().positive(),
    fps: z.number().int().positive(),
    durationInFrames: z.number().int().positive(),
    scenes: z.array(
      z.object({
        sceneId: z.string().min(1),
        from: z.number().int().nonnegative(),
        durationInFrames: z.number().int().positive(),
      }),
    ),
  }),
  stylePack: z.object({
    id: z.string().min(1),
    fonts: z.object({
      display: z.string().min(1),
      body: z.string().min(1),
      mono: z.string().min(1),
    }),
    colors: z.object({
      ink: z.string().min(1),
      paper: z.string().min(1),
      accent: z.string().min(1),
      signal: z.string().min(1),
      cool: z.string().min(1),
      primary: z.string().min(1).optional(),
      secondary: z.string().min(1).optional(),
      tertiary: z.string().min(1).optional(),
      background: z.string().min(1).optional(),
      foreground: z.string().min(1).optional(),
    }),
  }),
  assets: z.record(z.string(), z.array(sceneAssetSchema)),
  presentation: presentationContractSchema.optional(),
  render: z.object({
    publicDir: z.string().min(1),
  }).optional(),
});

export type EpisodeProps = z.infer<typeof episodePropsSchema>;
export type SceneAsset = z.infer<typeof sceneAssetSchema>;
export type StylePack = EpisodeProps["stylePack"];
export type PresentationContract = z.infer<typeof presentationContractSchema>;
export type PresentationScene = z.infer<typeof presentationSceneSchema>;
