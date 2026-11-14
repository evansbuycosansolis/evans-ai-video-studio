"use client";
import { useEffect, useRef } from "react";
import { trimTimeline, type TrimEdge } from "@/lib/trim";
import { useEditor } from "@/lib/store";
import type { Asset, Timeline } from "@/lib/types";

export function TrimHandle({
  id,
  edge,
  name,
  timeline,
  assets,
  zoom,
  onPreview,
}: {
  id: string;
  edge: TrimEdge;
  name: string;
  timeline: Timeline;
  assets: Asset[];
  zoom: number;
  onPreview: (timeline: Timeline | null) => void;
}) {
  const drag = useRef<{
    x: number;
    scroll: number;
    container: HTMLElement | null;
    before: Timeline;
    next: Timeline;
    projectId: string;
  } | null>(null);
  const clip =
    timeline.scenes.find((c) => c.id === id) ||
    timeline.audio.find((c) => c.id === id)!;
  const commit = (before: Timeline, next: Timeline, projectId: string) => {
    const current = useEditor.getState().project;
    if (
      next !== before &&
      current?.id === projectId &&
      JSON.stringify(current.timeline) === JSON.stringify(before)
    ) {
      useEditor.getState().edit((t) => {
        t.scenes = next.scenes;
        t.audio = next.audio;
      });
    }
  };
  useEffect(
    () => () => {
      if (drag.current) onPreview(null);
    },
    [onPreview],
  );
  return (
    <div
      className={`trim-handle trim-${edge}`}
      role="slider"
      tabIndex={0}
      aria-label={`Trim ${edge} of ${name}`}
      aria-valuemin={0.1}
      aria-valuemax={3600}
      aria-valuenow={clip.duration}
      aria-valuetext={`${clip.duration.toFixed(1)} seconds; source starts at ${clip.trim_in.toFixed(1)} seconds`}
      title={`Drag to trim or extend ${edge}. Arrow keys: 0.1s; Shift: 1s. Escape cancels.`}
      data-testid={`trim-${edge}`}
      onClick={(e) => {
        e.preventDefault();
        e.stopPropagation();
      }}
      onDragStart={(e) => e.preventDefault()}
      onPointerDown={(e) => {
        if (e.button !== 0 || useEditor.getState().directorApplying) return;
        e.preventDefault();
        e.stopPropagation();
        const project = useEditor.getState().project;
        if (!project) return;
        const container = e.currentTarget.closest(
          ".timeline-scroll",
        ) as HTMLElement | null;
        drag.current = {
          x: e.clientX,
          scroll: container?.scrollLeft || 0,
          container,
          before: timeline,
          next: timeline,
          projectId: project.id,
        };
        useEditor.setState({ selected: id, playing: false });
        onPreview(timeline);
        e.currentTarget.focus({ preventScroll: true });
        e.currentTarget.setPointerCapture(e.pointerId);
      }}
      onPointerMove={(e) => {
        const d = drag.current;
        if (!d) return;
        e.preventDefault();
        if (d.container) {
          const bounds = d.container.getBoundingClientRect();
          if (e.clientX > bounds.right - 24) d.container.scrollLeft += 12;
          else if (e.clientX < bounds.left + 24) d.container.scrollLeft -= 12;
        }
        d.next = trimTimeline(
          d.before,
          assets,
          id,
          edge,
          (e.clientX - d.x + (d.container?.scrollLeft || 0) - d.scroll) / zoom,
        );
        onPreview(d.next);
      }}
      onPointerUp={(e) => {
        const d = drag.current;
        if (!d) return;
        e.preventDefault();
        e.stopPropagation();
        drag.current = null;
        if (e.currentTarget.hasPointerCapture(e.pointerId))
          e.currentTarget.releasePointerCapture(e.pointerId);
        onPreview(null);
        commit(d.before, d.next, d.projectId);
      }}
      onPointerCancel={() => {
        drag.current = null;
        onPreview(null);
      }}
      onLostPointerCapture={() => {
        if (drag.current) {
          drag.current = null;
          onPreview(null);
        }
      }}
      onKeyDown={(e) => {
        if (e.key === "Escape" && drag.current) {
          e.stopPropagation();
          drag.current = null;
          onPreview(null);
        }
        if (!["ArrowLeft", "ArrowRight"].includes(e.key) || drag.current)
          return;
        e.preventDefault();
        e.stopPropagation();
        const project = useEditor.getState().project;
        if (!project) return;
        useEditor.setState({ selected: id, playing: false });
        const next = trimTimeline(
          project.timeline,
          assets,
          id,
          edge,
          (e.key === "ArrowLeft" ? -1 : 1) * (e.shiftKey ? 1 : 0.1),
        );
        commit(project.timeline, next, project.id);
      }}
    >
      <span />
    </div>
  );
}
