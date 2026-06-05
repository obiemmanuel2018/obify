import type {ReactNode} from "react";
import {AbsoluteFill} from "remotion";
import type {StylePack} from "../../../../schema";

export const EditorialFrame = ({
  stylePack,
  children,
}: {
  stylePack: StylePack;
  children: ReactNode;
}) => (
  <AbsoluteFill
    style={{
      backgroundColor: stylePack.colors.ink,
      color: stylePack.colors.paper,
      fontFamily: stylePack.fonts.body,
      overflow: "hidden",
    }}
  >
    {children}
  </AbsoluteFill>
);
