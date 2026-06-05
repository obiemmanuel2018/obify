import type {ReactElement} from "react";
import type {
  PresentationEvent,
  ResolvedScene,
  SceneAsset,
  StylePack,
  TemplateFamily,
} from "../schema";

export type PatternComponent = (props: {
  scene: ResolvedScene;
  assets: SceneAsset[];
  stylePack: StylePack;
}) => ReactElement;

export type EventComponent = (props: {
  event: PresentationEvent;
  stylePack: StylePack;
}) => ReactElement | null;

export type VisualQualityContract = {
  textSafeArea: "title-safe" | "full-frame";
  motionSafety: "subtle" | "moderate" | "intense";
  minimumContrast: "normal" | "high";
  requiresMedia: boolean;
};

export type VisualStockContract = {
  approvalStage: "draft" | "approved";
  componentFamily: string;
  genreFit: string[];
  assetPriority: "primary" | "supporting";
  overlayCoverage: {
    maxPercent: number;
    preferredZones: string[];
    avoidZones: string[];
  };
  textLimits: {
    titleMaxChars?: number;
    bodyMaxChars?: number;
    maxLines?: number;
    maxCallouts?: number;
    maxItems?: number;
  };
  motion: {
    entrance: string;
    emphasis: string;
    exit: string;
    remotionBits: string[];
  };
  notes: string[];
};

export type VisualComponentContract = {
  id: ResolvedScene["pattern"];
  label: string;
  purpose: string;
  variants: string[];
  requiredProps: string[];
  optionalProps: string[];
  supportedAssetKinds: SceneAsset["kind"][];
  previewFrames: number[];
  quality: VisualQualityContract;
  stock?: VisualStockContract;
  obify?: {
    pattern?: {
      enabled?: boolean;
      variants?: string[];
      supportedAssetKinds?: string[];
      requiredAssetKinds?: string[];
      fallbackPattern?: string;
      props?: {
        additionalProperties?: boolean;
        fields?: Record<
          string,
          {
            type: "string" | "number_or_string" | "string_list";
            required?: boolean;
            description?: string;
          }
        >;
      };
      metadata?: Record<string, string | number | boolean>;
    };
    profiles?: Array<{
      catalog?: string;
      profile: string;
      jobTypes: string[];
    }>;
  };
};

export type VisualFamilyManifest = {
  family: TemplateFamily;
  patterns: Partial<Record<ResolvedScene["pattern"], PatternComponent>>;
  contracts: Partial<Record<ResolvedScene["pattern"], VisualComponentContract>>;
  fallback: PatternComponent;
};
