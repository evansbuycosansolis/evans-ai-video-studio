import { canonical, duration, type Asset, type Timeline } from "./types";

export type TrimEdge = "start" | "end";
const clamp = (value: number, min: number, max: number) =>
  Math.max(min, Math.min(max, value));

/** Gapless visual scenes ripple; audio left trims keep the existing right edge. */
export function trimTimeline(
  before: Timeline,
  assets: Asset[],
  id: string,
  edge: TrimEdge,
  seconds: number,
): Timeline {
  if (!Number.isFinite(seconds)) return before;
  const original =
    before.scenes.find((c) => c.id === id) ||
    before.audio.find((c) => c.id === id);
  const asset = assets.find((a) => a.id === original?.media_id);
  if (!original || !asset || asset.missing) return before;
  const delta = Math.round(seconds * 10) / 10;
  if (!delta) return before;
  const next = structuredClone(before);
  const audio = next.audio.find((c) => c.id === id);
  const clip = audio || next.scenes.find((c) => c.id === id)!;
  const maxDuration = audio
    ? Math.min(asset.duration - clip.trim_in, 3600 - clip.start)
    : Math.min(
        3600 - (duration(before) - clip.duration),
        asset.kind === "image" ? 3600 : asset.duration - clip.trim_in,
      );
  if (edge === "end") {
    clip.duration = clamp(clip.duration + delta, 0.1, maxDuration);
  } else {
    const lower = Math.max(
      audio
        ? Math.max(-clip.trim_in, -clip.start)
        : asset.kind === "image"
          ? -3600
          : -clip.trim_in,
      clip.duration -
        (audio ? 3600 - clip.start : 3600 - (duration(before) - clip.duration)),
    );
    const moved = clamp(delta, lower, clip.duration - 0.1);
    clip.duration = Math.max(0.1, clip.duration - moved);
    if (asset.kind !== "image") clip.trim_in += moved;
    if (audio) clip.start += moved;
  }
  if (audio) {
    audio.fade_in = Math.min(audio.fade_in, audio.duration);
    audio.fade_out = Math.min(audio.fade_out, audio.duration);
  }
  return JSON.stringify(next) === JSON.stringify(before)
    ? before
    : canonical(next);
}
