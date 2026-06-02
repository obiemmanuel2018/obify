import type {ReactElement} from "react";
import type {SceneAsset, ResolvedScene, StylePack} from "../../schema";
import {AmbientParticles} from "./AmbientParticles";
import {ArchiveFocus} from "./ArchiveFocus";
import {ChapterCard} from "./ChapterCard";
import {Cinematic3DBoard} from "./Cinematic3DBoard";
import {DataMoment} from "./DataMoment";
import {EvidenceSplit} from "./EvidenceSplit";
import {FullFrameVisual} from "./FullFrameVisual";
import {KineticQuote} from "./KineticQuote";
import {MapFocus} from "./MapFocus";
import {MontageGrid} from "./MontageGrid";
import {SourceLowerThird} from "./SourceLowerThird";
import {TimelineBeat} from "./TimelineBeat";
import {TransitionBridge} from "./TransitionBridge";
import {TypewrittenRecord} from "./TypewrittenRecord";

type PatternComponent = (props: {
  scene: ResolvedScene;
  assets: SceneAsset[];
  stylePack: StylePack;
}) => ReactElement;

const patterns: Partial<Record<ResolvedScene["pattern"], PatternComponent>> = {
  full_frame_visual: FullFrameVisual,
  archive_focus: ArchiveFocus,
  kinetic_quote: KineticQuote,
  map_focus: MapFocus,
  timeline_beat: TimelineBeat,
  evidence_split: EvidenceSplit,
  chapter_card: ChapterCard,
  montage_grid: MontageGrid,
  source_lower_third: SourceLowerThird,
  data_moment: DataMoment,
  transition_bridge: TransitionBridge,
  ambient_particles: AmbientParticles,
  typewritten_record: TypewrittenRecord,
  cinematic_3d_board: Cinematic3DBoard,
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
  const Pattern = patterns[scene.pattern] ?? FullFrameVisual;
  return <Pattern scene={scene} assets={assets} stylePack={stylePack} />;
};
