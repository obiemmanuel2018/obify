import {Easing, interpolate, useCurrentFrame} from "remotion";

export const useEditorialEntrance = () => {
  const frame = useCurrentFrame();
  return interpolate(frame, [0, 36], [0, 1], {
    easing: Easing.bezier(0.16, 1, 0.3, 1),
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
};
