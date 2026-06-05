import {AbsoluteFill} from "remotion";
import {Element3D, Scene3D, Step, StaggeredMotion} from "remotion-bits";
import {SceneMedia} from "../../../components/SceneMedia";
import type {SceneAsset, ResolvedScene, StylePack} from "../../../schema";
import {EditorialFrame, firstText, textItems} from "./shared";

export const Cinematic3DBoard = ({
  scene,
  assets,
  stylePack,
}: {
  scene: ResolvedScene;
  assets: SceneAsset[];
  stylePack: StylePack;
}) => {
  const title = firstText(scene.props, ["title", "caption"], "THE EVIDENCE BOARD");
  const notes = textItems(scene.props.items, ["The visible clue", "The missing context", "The unresolved question"]);

  return (
    <EditorialFrame stylePack={stylePack}>
      <AbsoluteFill style={{backgroundColor: stylePack.colors.ink}} />
      <Scene3D perspective={1100}>
        <Step id="reveal" duration={120} z={160} scale={1.05} />
        <Element3D x={-360} y={-10} z={0} rotateY={-12}>
          <div style={{width: 620, height: 700, backgroundColor: stylePack.colors.paper, padding: 24}}>
            <SceneMedia assets={assets} stylePack={stylePack} fit="cover" />
          </div>
        </Element3D>
        <Element3D x={360} y={20} z={-40} rotateY={10}>
          <div
            style={{
              width: 620,
              minHeight: 560,
              backgroundColor: "rgba(241,238,231,0.96)",
              color: stylePack.colors.ink,
              padding: 46,
            }}
          >
            <div style={{fontFamily: stylePack.fonts.display, fontSize: 52, lineHeight: 1.04}}>{title}</div>
            <StaggeredMotion
              transition={{opacity: [0, 1], x: [22, 0], stagger: 7, delay: 18, duration: 26}}
              style={{marginTop: 34}}
            >
              {notes.map((note, index) => (
                <div
                  key={note}
                  style={{
                    display: "grid",
                    gridTemplateColumns: "36px 1fr",
                    gap: 16,
                    marginBottom: 18,
                    fontFamily: stylePack.fonts.body,
                    fontSize: 26,
                    lineHeight: 1.18,
                  }}
                >
                  <span style={{color: stylePack.colors.accent, fontFamily: stylePack.fonts.mono}}>
                    {index + 1}
                  </span>
                  <span>{note}</span>
                </div>
              ))}
            </StaggeredMotion>
          </div>
        </Element3D>
      </Scene3D>
    </EditorialFrame>
  );
};
