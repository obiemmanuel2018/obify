import type {ReactElement} from "react";
import type {SceneAsset, ResolvedScene, StylePack} from "../../schema";
import {FullFrameVisual} from "../documentary/FullFrameVisual";
import {ComparisonCard, FactCard, HeadlineCard, SimpleChart, SourceLowerThird} from "./visuals";

type PatternComponent = (props: {
  scene: ResolvedScene;
  assets: SceneAsset[];
  stylePack: StylePack;
}) => ReactElement;

const patterns: Partial<Record<ResolvedScene["pattern"], PatternComponent>> = {
  headline_card: HeadlineCard,
  chapter_card: HeadlineCard,
  source_lower_third: SourceLowerThird,
  fact_card: FactCard,
  data_moment: FactCard,
  comparison_card: ComparisonCard,
  simple_chart: SimpleChart,
};

export const NewsPattern = ({
  scene,
  assets,
  stylePack,
}: {
  scene: ResolvedScene;
  assets: SceneAsset[];
  stylePack: StylePack;
}) => {
  const Pattern = patterns[scene.pattern] ?? FullFrameVisual;
  return <Pattern scene={scene} assets={assets} stylePack={stylePack} />;
};
