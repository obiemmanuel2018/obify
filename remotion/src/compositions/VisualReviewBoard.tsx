import type {CSSProperties} from "react";
import {AbsoluteFill, Sequence} from "remotion";
import {z} from "zod";
import {EpisodeComposition} from "./EpisodeComposition";
import {episodePropsSchema, type EpisodeProps} from "../schema";

export const visualReviewBoardPropsSchema = z.object({
  title: z.string().min(1),
  subtitle: z.string().min(1),
  timeline: z.object({
    width: z.number().int().positive(),
    height: z.number().int().positive(),
    fps: z.number().int().positive(),
    durationInFrames: z.number().int().positive(),
  }),
  episodes: z.record(z.string(), episodePropsSchema),
  tiles: z.array(
    z.object({
      id: z.string().min(1),
      episodeKey: z.string().min(1),
      label: z.string().min(1),
      note: z.string().min(1),
      frame: z.number().int().nonnegative(),
      badge: z.string().min(1),
    }),
  ),
});

export type VisualReviewBoardProps = z.infer<typeof visualReviewBoardPropsSchema>;

const sourceWidth = 1920;
const sourceHeight = 1080;
const tileWidth = 460;
const tileHeight = 259;
const tileScale = tileWidth / sourceWidth;

export const VisualReviewBoard = ({title, subtitle, episodes, tiles}: VisualReviewBoardProps) => (
  <AbsoluteFill
    style={{
      background: "linear-gradient(135deg, #111317 0%, #1b1816 55%, #101417 100%)",
      color: "#f4efe7",
      fontFamily: "Arial",
      padding: 36,
    }}
  >
    <div style={headerStyle}>
      <div>
        <div style={eyebrowStyle}>OBIFY REMOTION REVIEW</div>
        <div style={titleStyle}>{title}</div>
      </div>
      <div style={subtitleStyle}>{subtitle}</div>
    </div>
    <div style={gridStyle}>
      {tiles.slice(0, 9).map((tile) => (
        <PreviewTile
          key={tile.id}
          tile={tile}
          episode={episodes[tile.episodeKey]}
        />
      ))}
    </div>
  </AbsoluteFill>
);

const PreviewTile = ({
  tile,
  episode,
}: {
  tile: VisualReviewBoardProps["tiles"][number];
  episode?: EpisodeProps;
}) => (
  <div style={tileStyle}>
    <div style={thumbnailStyle}>
      {episode ? (
        <Sequence from={-tile.frame} durationInFrames={tile.frame + 1} layout="none">
          <div
            style={{
              position: "relative",
              width: sourceWidth,
              height: sourceHeight,
              transform: `scale(${tileScale})`,
              transformOrigin: "top left",
            }}
          >
            <EpisodeComposition {...episode} />
          </div>
        </Sequence>
      ) : (
        <div style={missingStyle}>Missing episode: {tile.episodeKey}</div>
      )}
      <div style={badgeStyle}>{tile.badge}</div>
      <div style={frameStyle}>F{tile.frame}</div>
    </div>
    <div style={tileLabelStyle}>{tile.label}</div>
    <div style={tileNoteStyle}>{tile.note}</div>
  </div>
);

const headerStyle: CSSProperties = {
  alignItems: "flex-end",
  display: "flex",
  justifyContent: "space-between",
  marginBottom: 18,
};

const eyebrowStyle: CSSProperties = {
  color: "#d8a94a",
  fontFamily: "Courier New",
  fontSize: 17,
  fontWeight: 800,
  letterSpacing: 2,
};

const titleStyle: CSSProperties = {
  fontFamily: "Georgia",
  fontSize: 46,
  fontWeight: 900,
  lineHeight: 1,
  marginTop: 8,
};

const subtitleStyle: CSSProperties = {
  color: "rgba(244,239,231,0.68)",
  fontFamily: "Courier New",
  fontSize: 14,
  letterSpacing: 1,
  maxWidth: 620,
  textAlign: "right",
  textTransform: "uppercase",
};

const gridStyle: CSSProperties = {
  display: "grid",
  columnGap: 26,
  rowGap: 16,
  gridTemplateColumns: `repeat(3, ${tileWidth}px)`,
};

const tileStyle: CSSProperties = {
  minHeight: 0,
};

const thumbnailStyle: CSSProperties = {
  background: "#08090b",
  border: "1px solid rgba(244,239,231,0.18)",
  boxShadow: "0 22px 50px rgba(0,0,0,0.35)",
  height: tileHeight,
  overflow: "hidden",
  position: "relative",
  width: tileWidth,
};

const badgeStyle: CSSProperties = {
  background: "rgba(15,16,18,0.82)",
  borderBottom: "2px solid #b94a3d",
  color: "#f4efe7",
  fontFamily: "Courier New",
  fontSize: 14,
  fontWeight: 800,
  left: 12,
  letterSpacing: 1.2,
  padding: "7px 9px",
  position: "absolute",
  textTransform: "uppercase",
  top: 12,
};

const frameStyle: CSSProperties = {
  background: "rgba(216,169,74,0.92)",
  bottom: 10,
  color: "#101112",
  fontFamily: "Courier New",
  fontSize: 13,
  fontWeight: 900,
  padding: "5px 8px",
  position: "absolute",
  right: 10,
};

const tileLabelStyle: CSSProperties = {
  fontFamily: "Georgia",
  fontSize: 21,
  fontWeight: 900,
  lineHeight: 1.08,
  marginTop: 8,
};

const tileNoteStyle: CSSProperties = {
  color: "rgba(244,239,231,0.66)",
  fontFamily: "Courier New",
  fontSize: 11,
  letterSpacing: 0.6,
  lineHeight: 1.25,
  marginTop: 3,
  textTransform: "uppercase",
};

const missingStyle: CSSProperties = {
  alignItems: "center",
  color: "#f4efe7",
  display: "flex",
  fontFamily: "Courier New",
  height: "100%",
  justifyContent: "center",
  width: "100%",
};
