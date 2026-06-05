import {AbsoluteFill} from "remotion";
import {Behavior, Particles, Spawner} from "remotion-bits";
import {SceneMedia} from "../../../components/SceneMedia";
import type {SceneAsset, ResolvedScene, StylePack} from "../../../schema";
import {EditorialFrame} from "./shared";

export const AmbientParticles = ({
  assets,
  stylePack,
}: {
  scene: ResolvedScene;
  assets: SceneAsset[];
  stylePack: StylePack;
}) => (
  <EditorialFrame stylePack={stylePack}>
    <SceneMedia assets={assets} stylePack={stylePack} />
    <AbsoluteFill style={{backgroundColor: "rgba(23,25,28,0.34)"}} />
    <Particles style={{pointerEvents: "none"}} startFrame={90}>
      <Spawner
        rate={0.35}
        max={120}
        position={{x: 0, y: 0, z: 0}}
        area={{width: 1920, height: 1080}}
        velocity={{x: 0.05, y: -0.1, varianceX: 0.6, varianceY: 0.35}}
        lifespan={180}
        lifespanVariance={90}
      >
        <div
          style={{
            width: 3,
            height: 3,
            borderRadius: 999,
            backgroundColor: stylePack.colors.paper,
            boxShadow: `0 0 12px ${stylePack.colors.signal}`,
          }}
        />
      </Spawner>
      <Behavior drag={0.988} wiggle={{magnitude: 0.22, frequency: 0.06}} opacity={[0, 0.45, 0]} />
    </Particles>
  </EditorialFrame>
);
