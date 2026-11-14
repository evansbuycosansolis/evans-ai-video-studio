"use client";
import { useEffect, useRef, useState } from "react";
import { Maximize2, Pause, Play, SkipBack } from "lucide-react";
import { useEditor } from "@/lib/store";
import { clock, duration } from "@/lib/types";
import { Button } from "./ui/button";

export function Preview() {
  const { project, assets, playhead, playing } = useEditor();
  const timeline = project?.timeline;
  const total = timeline ? duration(timeline) : 0;
  const scene =
    timeline?.scenes.find(
      (s) => playhead >= s.start && playhead < s.start + s.duration,
    ) ?? (playhead >= total ? timeline?.scenes.at(-1) : undefined);
  const asset = assets.find((a) => a.id === scene?.media_id);
  const video = useRef<HTMLVideoElement>(null);
  const audioRefs = useRef(new Map<string, HTMLAudioElement>());
  const stage = useRef<HTMLDivElement>(null);
  const [mediaError, setMediaError] = useState(false);
  useEffect(() => setMediaError(false), [asset?.id]);
  useEffect(() => {
    if (!playing) return;
    const start = performance.now();
    const position = useEditor.getState().playhead;
    let frame = 0;
    const tick = () => {
      const t = position + (performance.now() - start) / 1000;
      useEditor.setState({ playhead: Math.min(t, total), playing: t < total });
      if (t < total) frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [playing, total]);
  useEffect(() => {
    const v = video.current;
    if (v && scene) {
      const wanted =
        scene.trim_in +
        Math.min(scene.duration, Math.max(0, playhead - scene.start));
      if (Math.abs(v.currentTime - wanted) > 0.15) v.currentTime = wanted;
      if (playing) v.play().catch(() => setMediaError(true));
      else v.pause();
    }
    timeline?.audio.forEach((clip) => {
      const a = audioRefs.current.get(clip.id);
      if (!a) return;
      const local = playhead - clip.start;
      const active = local >= 0 && local < clip.duration;
      const wanted = clip.trim_in + Math.max(0, Math.min(local, clip.duration));
      if (Math.abs(a.currentTime - wanted) > 0.15) a.currentTime = wanted;
      let volume = clip.volume;
      if (clip.fade_in)
        volume *= Math.min(
          1,
          Math.max(0, local) / Math.min(clip.fade_in, clip.duration),
        );
      if (clip.fade_out)
        volume *= Math.min(
          1,
          Math.max(0, clip.duration - local) /
            Math.min(clip.fade_out, clip.duration),
        );
      a.volume = Math.min(1, volume);
      if (active && playing)
        a.play().catch(() => {
          useEditor.setState({
            playing: false,
            error:
              "Audio playback could not start. Check the source format or render an MP4 preview.",
          });
        });
      else a.pause();
    });
  }, [playhead, playing, scene, timeline]);
  const local = scene
    ? Math.max(0, Math.min(1, (playhead - scene.start) / scene.duration))
    : 0;
  let zoom = scene?.transform.zoom ?? 1;
  let translate = 0;
  if (scene?.animation === "zoom_in") zoom *= 1 + 0.12 * local;
  if (scene?.animation === "zoom_out") zoom *= 1.12 - 0.12 * local;
  if (scene?.animation.startsWith("pan_")) {
    zoom *= 1.12;
    // Translation as a percentage of untransformed stage width.
    translate =
      (scene.animation === "pan_right" ? 1 - 2 * local : 2 * local - 1) *
      (zoom - 1) *
      50;
  }
  const fade =
    scene?.transition.type === "fade"
      ? Math.min(scene.transition.duration, scene.duration / 2)
      : 0;
  const elapsed = scene ? playhead - scene.start : 0;
  const opacity =
    scene && fade > 0
      ? Math.max(
          0,
          Math.min(1, elapsed / fade, (scene.duration - elapsed) / fade),
        )
      : 1;
  return (
    <section className="preview-panel">
      <div className="panel-heading">
        <span>PREVIEW</span>
        <span className="subtle">
          {scene
            ? `Scene ${(timeline?.scenes.indexOf(scene) ?? 0) + 1}`
            : "Your canvas"}{" "}
          <span className="separator">/</span> 16:9
        </span>
      </div>
      <div className="preview-space">
        <div className="canvas" ref={stage}>
          {asset && !asset.missing && scene ? (
            <div
              className="visual-frame"
              style={{
                opacity,
                transform: `translateX(${translate}%) scale(${zoom})`,
              }}
            >
              {asset.kind === "image" ? (
                <img
                  src={asset.url}
                  alt={asset.name}
                  draggable={false}
                  style={{ objectFit: scene.transform.fit }}
                />
              ) : (
                <video
                  key={asset.id}
                  ref={video}
                  src={asset.url}
                  muted
                  playsInline
                  preload="auto"
                  onError={() => setMediaError(true)}
                  style={{
                    objectFit:
                      scene.transform.fit === "cover" ? "cover" : "contain",
                  }}
                />
              )}
            </div>
          ) : (
            <div className="canvas-empty">
              <div className="canvas-mark">
                E<span>↗</span>
              </div>
              <h2>Your next story starts here.</h2>
              <p>
                Import your photos, clips, and a soundtrack.
                <br />
                Then add them to the timeline.
              </p>
            </div>
          )}
          {mediaError && (
            <div className="preview-error">
              Browser cannot decode this source. Export an MP4 to preview the
              finished timeline.
            </div>
          )}
          {asset?.missing && (
            <div className="preview-error">
              Source file is missing. Re-import and replace this scene.
            </div>
          )}
        </div>
      </div>
      <div className="playback-controls">
        <span className="timecode">
          {clock(playhead)} <span>/ {clock(total)}</span>
        </span>
        <div className="transport">
          <Button
            variant="ghost"
            size="icon"
            aria-label="Go to start"
            onClick={() => useEditor.setState({ playhead: 0, playing: false })}
          >
            <SkipBack size={16} />
          </Button>
          <Button
            className="play-button"
            size="icon"
            aria-label={playing ? "Pause" : "Play"}
            disabled={!total}
            onClick={() =>
              useEditor.setState({
                playing: !playing,
                playhead: playhead >= total ? 0 : playhead,
              })
            }
          >
            {playing ? <Pause size={18} /> : <Play size={18} />}
          </Button>
        </div>
        <Button
          variant="ghost"
          size="icon"
          aria-label="Full screen preview"
          onClick={() =>
            stage.current?.requestFullscreen().catch(() =>
              useEditor.setState({
                error: "Full screen is unavailable in this browser.",
              }),
            )
          }
        >
          <Maximize2 size={16} />
        </Button>
      </div>
      <input
        className="preview-seek"
        type="range"
        min={0}
        max={total || 1}
        step={0.01}
        value={Math.min(playhead, total)}
        aria-label="Preview seek"
        disabled={!total}
        onChange={(e) =>
          useEditor.setState({ playhead: +e.target.value, playing: false })
        }
      />
      {timeline?.audio.map((clip) => {
        const a = assets.find((a) => a.id === clip.media_id);
        return a ? (
          <audio
            key={clip.id}
            ref={(el) => {
              if (el) audioRefs.current.set(clip.id, el);
              else audioRefs.current.delete(clip.id);
            }}
            src={a.url}
            preload="auto"
          />
        ) : null;
      })}
    </section>
  );
}
