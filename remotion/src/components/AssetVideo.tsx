import {Video} from "@remotion/media";
import {staticFile} from "remotion";

const assetSource = (src: string) =>
  src.startsWith("public:") ? staticFile(src.slice("public:".length)) : src;

export const AssetVideo = ({src}: {src: string}) => (
  <Video
    src={assetSource(src)}
    muted
    loop
    style={{
      width: "100%",
      height: "100%",
      objectFit: "cover",
    }}
  />
);
