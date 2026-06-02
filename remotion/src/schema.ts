import {z} from "zod";

export const templateFamilySchema = z.enum(["documentary", "news"]);

export const presentationIntensitySchema = z.enum([
  "restrained",
  "low",
  "medium",
  "high",
]);

export const presentationEventVariantSchema = z.enum([
  "whisper",
  "revelation",
  "scripture",
  "interrogation",
  "mourning",
  "evidence",
  "record",
  "identity",
  "detail",
  "chapter",
]);

export const presentationEventPlacementSchema = z.enum([
  "lower_left",
  "lower_right",
  "center_low",
  "right_rail",
  "top_right",
  "bottom_strip",
]);

export const presentationEventWeightSchema = z.enum([
  "subtle",
  "normal",
  "strong",
  "climax",
]);

export const presentationComponentSchema = z.enum([
  "full_frame_visual",
  "archive_focus",
  "kinetic_quote",
  "map_focus",
  "timeline_beat",
  "evidence_split",
  "chapter_card",
  "montage_grid",
  "source_lower_third",
  "data_moment",
  "transition_bridge",
  "ambient_particles",
  "typewritten_record",
  "cinematic_3d_board",
  "headline_card",
  "fact_card",
  "comparison_card",
  "simple_chart",
]);

export const sceneAssetSchema = z.object({
  id: z.string().min(1),
  kind: z.enum(["still", "motion", "video", "map", "quote", "date", "title"]),
  from: z.number().int().nonnegative().optional(),
  durationInFrames: z.number().int().positive().optional(),
  src: z.string().min(1).optional(),
  text: z.string().min(1).optional(),
  attribution: z.string().min(1).optional(),
  caption: z.string().min(1).optional(),
});

export const presentationChildTimingSchema = z.object({
  key: z.string().min(1),
  index: z.number().int().nonnegative().optional(),
  text: z.string().min(1).optional(),
  anchor: z.string().min(1).optional(),
  from_frame: z.number().int().nonnegative(),
  start_sec: z.number().nonnegative().optional(),
  local_start_sec: z.number().nonnegative().optional(),
  resolution: z.string().min(1).optional(),
});

export const presentationEventSchema = z.object({
  id: z.string().min(1),
  sceneId: z.string().min(1),
  component: presentationComponentSchema,
  from: z.number().int().nonnegative(),
  durationInFrames: z.number().int().positive(),
  variant: presentationEventVariantSchema.optional(),
  placement: presentationEventPlacementSchema.optional(),
  weight: presentationEventWeightSchema.optional(),
  props: z.record(z.string(), z.unknown()).default({}),
  display: z.record(z.string(), z.unknown()).default({}),
  childTimings: z.array(presentationChildTimingSchema).default([]),
  metadata: z.record(z.string(), z.unknown()).default({}),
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
  presentation: z.object({
    version: z.number().int().positive(),
    templateFamily: templateFamilySchema,
    stylePack: z.string().min(1),
    seed: z.string().min(1),
    scenes: z.array(
      z.object({
        sceneId: z.string().min(1),
        pattern: presentationComponentSchema,
        variant: z.string().min(1),
        intensity: presentationIntensitySchema,
        props: z.record(z.string(), z.unknown()).default({}),
      }),
    ),
    events: z.record(z.string(), z.array(presentationEventSchema)).default({}),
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
});

export type EpisodeProps = z.infer<typeof episodePropsSchema>;
export type TemplateFamily = z.infer<typeof templateFamilySchema>;
export type SceneAsset = z.infer<typeof sceneAssetSchema>;
export type PresentationEvent = z.infer<typeof presentationEventSchema>;
export type ResolvedScene = EpisodeProps["presentation"]["scenes"][number];
export type StylePack = EpisodeProps["stylePack"];
