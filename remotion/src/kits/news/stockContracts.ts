import type {VisualComponentContract} from "../../registry/types";
import {newsExplainerBoardContract} from "./visuals/NewsExplainerBoard";

export const visualFirstReportContract: VisualComponentContract = {
  id: "full_frame_visual",
  label: "Visual-First News Report",
  purpose: "Let a strong generated still, motion, or video carry the report while components stay out of the way.",
  variants: ["full_visual_report", "motion_led_report", "minimal_caption_rail", "visual_hold"],
  requiredProps: [],
  optionalProps: ["caption", "source", "title"],
  supportedAssetKinds: ["still", "motion", "video"],
  previewFrames: [36, 72, 126],
  quality: {textSafeArea: "full-frame", motionSafety: "subtle", minimumContrast: "normal", requiresMedia: true},
  stock: {
    approvalStage: "draft",
    componentFamily: "full_visual_report",
    genreFit: ["general_news", "finance", "macroeconomic", "tech_review", "policy_explainer"],
    assetPriority: "primary",
    overlayCoverage: {
      maxPercent: 12,
      preferredZones: ["top_rail", "bottom_caption_rail", "side_rail"],
      avoidZones: ["subject_center", "faces", "product_detail", "chart_axis", "map_labels"],
    },
    textLimits: {titleMaxChars: 58, bodyMaxChars: 120, maxLines: 2, maxCallouts: 1},
    motion: {
      entrance: "subtle card reveal with slow visual push",
      emphasis: "progress rail, soft scan, or single caption pulse",
      exit: "quiet opacity fade or picture-first cut",
      remotionBits: ["StaggeredMotion"],
    },
    notes: [
      "Default choice when the generated visual is strong.",
      "Do not add generic headline blocks over the asset.",
      "Captions are optional and must remain secondary to the visual.",
    ],
  },
};

export const annotatedEvidenceContract: VisualComponentContract = {
  ...newsExplainerBoardContract,
  label: "Annotated Evidence",
  purpose: "Explain two or three visual anchors over real generated media without burying the image.",
  variants: [
    "annotated_evidence",
    "relationship_callouts",
    "visual_anchor_explainer",
    "policy_mechanics_overlay",
  ],
  requiredProps: ["items"],
  optionalProps: ["title", "source", "caption"],
  supportedAssetKinds: ["still", "motion", "video", "map"],
  previewFrames: [36, 72, 126],
  quality: {textSafeArea: "title-safe", motionSafety: "moderate", minimumContrast: "high", requiresMedia: true},
  stock: {
    approvalStage: "draft",
    componentFamily: "annotated_evidence",
    genreFit: ["general_news", "macroeconomic", "policy_explainer", "tech_review"],
    assetPriority: "primary",
    overlayCoverage: {
      maxPercent: 24,
      preferredZones: ["side_rail", "corner_callout", "edge_callout"],
      avoidZones: ["subject_center", "primary_product", "critical_map_region"],
    },
    textLimits: {titleMaxChars: 64, bodyMaxChars: 140, maxLines: 3, maxCallouts: 3},
    motion: {
      entrance: "callouts stagger from visual anchor points",
      emphasis: "anchor pins pulse once, then settle",
      exit: "callouts retract before visual cut",
      remotionBits: ["StaggeredMotion"],
    },
    notes: [
      "Use only when the overlay explains visible evidence.",
      "Avoid labels that restate narration without pointing to the visual.",
      "Keep callout count low enough that the viewer can still inspect the asset.",
    ],
  },
};

export const sourceProofFrameContract: VisualComponentContract = {
  id: "source_lower_third",
  label: "Source Proof Frame",
  purpose: "Hold attribution, confidence, and claim status in a restrained rail instead of a large lower-third.",
  variants: ["source_proof_frame", "caption_rail", "claim_status_rail", "attribution_strip"],
  requiredProps: ["source"],
  optionalProps: ["context", "date", "title", "caption"],
  supportedAssetKinds: ["still", "motion", "video", "title"],
  previewFrames: [24, 58, 96],
  quality: {textSafeArea: "title-safe", motionSafety: "subtle", minimumContrast: "high", requiresMedia: false},
  stock: {
    approvalStage: "draft",
    componentFamily: "source_proof_frame",
    genreFit: ["general_news", "finance", "macroeconomic", "policy_explainer"],
    assetPriority: "supporting",
    overlayCoverage: {
      maxPercent: 16,
      preferredZones: ["bottom_strip", "right_rail", "top_rail"],
      avoidZones: ["subject_center", "large_headline_block", "full_width_lower_third"],
    },
    textLimits: {titleMaxChars: 48, bodyMaxChars: 150, maxLines: 3, maxItems: 4},
    motion: {
      entrance: "thin rail slides or fades in after visual has established",
      emphasis: "source confidence tick or single row highlight",
      exit: "fade with source retained until scene cut",
      remotionBits: ["StaggeredMotion"],
    },
    notes: [
      "This replaces heavy generic news-brief lower thirds.",
      "Best for source-sensitive claims and verified updates.",
      "The source rail must never compete with the primary visual.",
    ],
  },
};

export const marketTechReadContract: VisualComponentContract = {
  id: "simple_chart",
  label: "Market / Tech Read",
  purpose: "Summarize compact finance, macro, product, or tech-review metrics over real visuals.",
  variants: ["market_tech_read", "impact_score", "spec_metric_panel", "risk_bar_read"],
  requiredProps: ["items"],
  optionalProps: ["title", "source", "value", "label"],
  supportedAssetKinds: ["still", "motion", "video"],
  previewFrames: [42, 72, 126],
  quality: {textSafeArea: "title-safe", motionSafety: "moderate", minimumContrast: "high", requiresMedia: false},
  stock: {
    approvalStage: "draft",
    componentFamily: "market_tech_read",
    genreFit: ["finance", "macroeconomic", "tech_review", "business_news"],
    assetPriority: "supporting",
    overlayCoverage: {
      maxPercent: 22,
      preferredZones: ["right_rail", "corner_panel", "bottom_strip"],
      avoidZones: ["subject_center", "product_detail", "face_area"],
    },
    textLimits: {titleMaxChars: 42, bodyMaxChars: 120, maxLines: 3, maxItems: 5},
    motion: {
      entrance: "metric panel slides in after asset movement begins",
      emphasis: "counter and bars animate once, no looping",
      exit: "panel clears before the next visual beat",
      remotionBits: ["AnimatedCounter", "StaggeredMotion"],
    },
    notes: [
      "Use for numeric interpretation, not decorative dashboards.",
      "Prefer one hero metric plus three to five supporting bars/items.",
      "Finance and tech-review variants should expose units, source, and uncertainty where available.",
    ],
  },
};
