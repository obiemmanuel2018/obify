import type {ReactNode} from "react";
import {AbsoluteFill} from "remotion";
import type {StylePack} from "../../../../schema";

export const StoryFrame = ({children, stylePack}: {children: ReactNode; stylePack: StylePack}) => (
  <AbsoluteFill style={{backgroundColor: stylePack.colors.ink, color: stylePack.colors.paper, overflow: "hidden"}}>
    {children}
  </AbsoluteFill>
);
