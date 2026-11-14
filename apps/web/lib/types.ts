export type Motion = "none" | "zoom_in" | "zoom_out" | "pan_left" | "pan_right";
export type Scene = {
  id: string;
  media_id: string;
  start: number;
  duration: number;
  trim_in: number;
  animation: Motion;
  transform: { fit: "contain" | "cover"; zoom: number };
  transition: { type: "none" | "fade"; duration: number };
};
export type AudioClip = {
  id: string;
  media_id: string;
  start: number;
  trim_in: number;
  duration: number;
  volume: number;
  fade_in: number;
  fade_out: number;
};
export type Timeline = {
  version: 1;
  aspect: "16:9";
  scenes: Scene[];
  audio: AudioClip[];
};
export type Project = {
  id: string;
  name: string;
  revision: number;
  timeline: Timeline;
  created_at: string;
  updated_at: string;
};
export type Asset = {
  generation_metadata?: Record<string, unknown> | null;
  id: string;
  project_id: string;
  name: string;
  kind: "image" | "video" | "audio";
  duration: number;
  width: number;
  height: number;
  size: number;
  waveform: number[];
  missing: boolean;
  url: string;
  thumbnail_url: string | null;
};
export type Job = {
  id: string;
  status: string;
  progress: number;
  error: string | null;
  settings: { resolution: string; fps: number };
  download_url: string | null;
  created_at: string;
};
export const duration = (t: Timeline) =>
  t.scenes.reduce((n, s) => n + s.duration, 0);
export const clock = (s: number) =>
  `${Math.floor(s / 60)
    .toString()
    .padStart(2, "0")}:${(s % 60).toFixed(1).padStart(4, "0")}`;
export function canonical(t: Timeline): Timeline {
  let start = 0;
  return {
    ...t,
    scenes: t.scenes.map((s) => {
      const next = { ...s, start };
      start += s.duration;
      return next;
    }),
  };
}
