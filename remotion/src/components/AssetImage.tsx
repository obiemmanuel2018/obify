import {Img, staticFile} from "remotion";

const assetSource = (src: string) =>
  src.startsWith("public:") ? staticFile(src.slice("public:".length)) : src;

export const AssetImage = ({
  src,
  fit = "cover",
}: {
  src: string;
  fit?: "cover" | "contain";
}) => (
  <Img
    src={assetSource(src)}
    style={{
      width: "100%",
      height: "100%",
      objectFit: fit,
    }}
  />
);
