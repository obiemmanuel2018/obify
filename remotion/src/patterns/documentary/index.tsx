import type {SceneAsset, ResolvedScene, StylePack} from "../../schema";
import {ArchiveFocus} from "./ArchiveFocus";
import {ChapterCard} from "./ChapterCard";
import {EvidenceSplit} from "./EvidenceSplit";
import {FullFrameVisual} from "./FullFrameVisual";
import {KineticQuote} from "./KineticQuote";
import {MapFocus} from "./MapFocus";
import {TimelineBeat} from "./TimelineBeat";

const patterns = {
  full_frame_visual: FullFrameVisual,
  archive_focus: ArchiveFocus,
  kinetic_quote: KineticQuote,
  map_focus: MapFocus,
  timeline_beat: TimelineBeat,
  evidence_split: EvidenceSplit,
  chapter_card: ChapterCard,
};

export const DocumentaryPattern = ({
  scene,
  assets,
  stylePack,
}: {
  scene: ResolvedScene;
  assets: SceneAsset[];
  stylePack: StylePack;
}) => {
  const Pattern = patterns[scene.pattern];
  return <Pattern scene={scene} assets={assets} stylePack={stylePack} />;
};
