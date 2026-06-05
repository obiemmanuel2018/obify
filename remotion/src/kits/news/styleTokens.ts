import type {ResolvedScene, StylePack} from "../../schema";

export type NewsFormatTone = "general" | "finance" | "macro" | "tech" | "review";

export type NewsStyleTokens = {
  tone: NewsFormatTone;
  fonts: {
    display: string;
    body: string;
    label: string;
    mono: string;
  };
  labelPolicy: {
    showBaseHeadlineLabel: boolean;
    showTopRail: boolean;
    showDataEyebrow: boolean;
    sourceEyebrow: string;
  };
  overlays: {
    baseDim: string;
    headlinePanel: string;
    headlineAccentOpacity: number;
    dataPanel: string;
    sourcePanel: string;
    panelBlur: number;
    panelShadow: string;
  };
  typeScale: {
    headline: number;
    caption: number;
    fact: number;
    label: number;
  };
  weights: {
    headline: number;
    fact: number;
    label: number;
  };
};

export const resolveNewsStyleTokens = ({
  stylePack,
  scene,
}: {
  stylePack: StylePack;
  scene?: ResolvedScene;
}): NewsStyleTokens => {
  const tone = inferTone(stylePack, scene);
  const common = baseTokens(stylePack, tone);

  if (tone === "finance" || tone === "macro") {
    return {
      ...common,
      labelPolicy: {
        ...common.labelPolicy,
        showDataEyebrow: true,
        sourceEyebrow: "Source",
      },
      overlays: {
        ...common.overlays,
        dataPanel: "linear-gradient(180deg, rgba(8,13,18,0.66), rgba(8,13,18,0.48))",
      },
      typeScale: {
        ...common.typeScale,
        fact: 44,
      },
    };
  }

  if (tone === "tech" || tone === "review") {
    return {
      ...common,
      overlays: {
        ...common.overlays,
        headlinePanel: "linear-gradient(90deg, rgba(9,13,18,0.62), rgba(9,13,18,0.34), transparent)",
        dataPanel: "linear-gradient(180deg, rgba(9,13,18,0.58), rgba(9,13,18,0.42))",
      },
      typeScale: {
        ...common.typeScale,
        headline: 41,
        fact: 42,
      },
    };
  }

  return common;
};

const baseTokens = (stylePack: StylePack, tone: NewsFormatTone): NewsStyleTokens => {
  const body = `${stylePack.fonts.body}, "Segoe UI", Aptos, Inter, Arial, sans-serif`;
  const display = `${stylePack.fonts.body}, "Segoe UI Semibold", "Segoe UI", Aptos, Inter, Arial, sans-serif`;

  return {
    tone,
    fonts: {
      display,
      body,
      label: body,
      mono: `${stylePack.fonts.mono}, "Cascadia Mono", Consolas, monospace`,
    },
    labelPolicy: {
      showBaseHeadlineLabel: false,
      showTopRail: false,
      showDataEyebrow: false,
      sourceEyebrow: "Source",
    },
    overlays: {
      baseDim: "linear-gradient(90deg, rgba(0,0,0,0.10), transparent 48%, rgba(0,0,0,0.18)), linear-gradient(0deg, rgba(0,0,0,0.34), transparent 48%, rgba(0,0,0,0.10))",
      headlinePanel: "linear-gradient(90deg, rgba(12,15,19,0.58), rgba(12,15,19,0.32), transparent)",
      headlineAccentOpacity: 0.32,
      dataPanel: "linear-gradient(180deg, rgba(13,16,20,0.56), rgba(13,16,20,0.38))",
      sourcePanel: "linear-gradient(90deg, rgba(13,16,20,0.58), rgba(13,16,20,0.36))",
      panelBlur: 7,
      panelShadow: "0 18px 54px rgba(0,0,0,0.22)",
    },
    typeScale: {
      headline: 39,
      caption: 19,
      fact: 46,
      label: 13,
    },
    weights: {
      headline: 820,
      fact: 800,
      label: 850,
    },
  };
};

const inferTone = (stylePack: StylePack, scene?: ResolvedScene): NewsFormatTone => {
  const text = [
    stylePack.id,
    scene?.variant,
    stringMeta(scene, "format_profile"),
    stringMeta(scene, "content_profile"),
    stringMeta(scene, "channel_kind"),
    stringMeta(scene, "requested_pattern"),
  ]
    .filter(Boolean)
    .join(" ")
    .toLowerCase();

  if (text.includes("finance") || text.includes("market") || text.includes("earnings")) {
    return "finance";
  }
  if (text.includes("macro") || text.includes("econom")) {
    return "macro";
  }
  if (text.includes("tech") || text.includes("product")) {
    return "tech";
  }
  if (text.includes("review")) {
    return "review";
  }
  return "general";
};

const stringMeta = (scene: ResolvedScene | undefined, key: string) => {
  const value = scene?.metadata[key];
  return typeof value === "string" ? value : "";
};
