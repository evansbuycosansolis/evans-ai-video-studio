"""Simulate allowlisted operations on the existing canonical Timeline."""
from fastapi import HTTPException
from .db import uid
from .schema import Timeline, Scene, AudioClip
from .director_schema import (
    SetDuration, SetMotion, SetTransition, DeleteScenes, DuplicateScenes,
    ReorderScenes, ReplaceSource, SetProperties, TrimScene, SetAudio,
    MatchMusic, AddScene, AddAudio, UndoAI,
)
from .timeline_service import validate_assets
from .generation.schema import UseGeneratedClip


def simulate(db, project, operations):
    timeline = Timeline.model_validate(project.timeline).model_copy(deep=True)
    changes, affected = [], set()
    destructive = False
    for op in operations:
        scenes = {s.id: s for s in timeline.scenes}
        ids = getattr(op, 'scene_ids', [op.scene_id] if hasattr(op, 'scene_id') else [])
        if any(scene_id not in scenes for scene_id in ids):
            raise ValueError('A referenced scene is not in this project. Use current stable scene IDs.')
        targets = [scenes[scene_id] for scene_id in ids]
        affected.update(ids)
        positions = {s.id: i+1 for i, s in enumerate(timeline.scenes)}
        label = ', '.join(str(positions[i]) for i in ids)
        if isinstance(op, SetDuration):
            for scene in targets: scene.duration = op.duration_seconds
            changes.append(f'Scene(s) {label}: duration → {op.duration_seconds:g} seconds')
        elif isinstance(op, SetMotion):
            for scene in targets: scene.animation = op.effect
            changes.append(f'Scene(s) {label}: camera effect → {op.effect.replace("_", " ")}')
        elif isinstance(op, SetTransition):
            for scene in targets:
                scene.transition.type = op.transition
                scene.transition.duration = op.duration_seconds
            changes.append(f'Scene(s) {label}: {"fade through black" if op.transition == "fade" else "straight cut"} ({op.duration_seconds:g}s)')
        elif isinstance(op, DeleteScenes):
            timeline.scenes = [s for s in timeline.scenes if s.id not in ids]
            destructive = True
            changes.append(f'Delete scene(s) {label}; source media stays in the library')
        elif isinstance(op, DuplicateScenes):
            for scene in reversed(targets):
                index = timeline.scenes.index(scene)
                duplicate = scene.model_copy(deep=True, update={'id': uid()})
                timeline.scenes.insert(index+1, duplicate)
                affected.add(duplicate.id)
            changes.append(f'Duplicate scene(s) {label}')
        elif isinstance(op, ReorderScenes):
            if set(ids) != set(scenes): raise ValueError('Reorder must include every current scene exactly once')
            timeline.scenes = targets
            changes.append(f'Reorder scenes to: {label}')
        elif isinstance(op, ReplaceSource):
            targets[0].media_id = op.media_id
            targets[0].trim_in = 0
            destructive = True
            changes.append(f'Scene {label}: replace source (trim-in resets to zero)')
        elif isinstance(op, SetProperties):
            for scene in targets: scene.transform = op.transform.model_copy()
            changes.append(f'Scene(s) {label}: {op.transform.fit} framing, {op.transform.zoom:g}× base zoom')
        elif isinstance(op, TrimScene):
            from .db import MediaAsset
            source = db.get(MediaAsset, targets[0].media_id)
            if not source or source.kind != 'video':
                raise ValueError('Only video scenes support source trimming; set a photo duration instead')
            targets[0].trim_in = op.trim_in
            targets[0].duration = op.duration_seconds
            changes.append(f'Scene {label}: trim from {op.trim_in:g}s for {op.duration_seconds:g}s')
        elif isinstance(op, SetAudio):
            clip = next((a for a in timeline.audio if a.id == op.clip_id), None)
            if not clip: raise ValueError('The referenced audio clip is not in this project')
            patch = op.settings.model_dump(exclude_none=True)
            if not patch: raise ValueError('Audio settings must contain at least one change')
            for key, value in patch.items(): setattr(clip, key, value)
            affected.add(clip.id)
            changes.append('Audio settings: ' + ', '.join(f'{k.replace("_", " ")} → {v:g}' for k, v in patch.items()))
        elif isinstance(op, MatchMusic):
            if not timeline.audio or not timeline.scenes: raise ValueError('Add scenes and a soundtrack before matching duration')
            length = max(a.start+a.duration for a in timeline.audio)
            for scene in timeline.scenes: scene.duration = length / len(timeline.scenes)
            affected.update(s.id for s in timeline.scenes)
            changes.append(f'Distribute all scenes evenly across {length:g}s of music; no beat synchronization')
        elif isinstance(op, AddScene):
            timeline.scenes.append(Scene(id=uid(), media_id=op.media_id, duration=op.duration_seconds))
            affected.add(timeline.scenes[-1].id)
            changes.append(f'Append a {op.duration_seconds:g}s visual scene from the media library')
        elif isinstance(op, AddAudio):
            from .db import MediaAsset
            asset = db.get(MediaAsset, op.media_id)
            if not asset or asset.project_id != project.id or asset.kind != 'audio':
                raise ValueError('Audio source is not in this project')
            clip = AudioClip(id=uid(), media_id=asset.id, duration=asset.duration)
            timeline.audio.append(clip)
            affected.add(clip.id)
            changes.append(f'Add soundtrack at its original {asset.duration:g}s duration')
        elif isinstance(op, UseGeneratedClip):
            from .db import GenerationJob,MediaAsset
            job=db.get(GenerationJob,op.job_id)
            if not job or job.project_id!=project.id or job.status!='completed' or job.decision!='accepted':
                raise ValueError('Accept the completed generation in this project before proposing a replacement')
            asset=db.get(MediaAsset,job.output_asset_id)
            targets[0].media_id=asset.id;targets[0].trim_in=0;targets[0].duration=min(targets[0].duration,asset.duration);targets[0].animation='none'
            destructive=True;changes.append(f'Scene {label}: replace with accepted generated clip {job.id[:8]}; duration capped to source')
        elif isinstance(op, UndoAI):
            raise ValueError('Undo is resolved from persisted approved-plan history')
        else:
            raise ValueError('Unsupported operation')
    timeline = Timeline.model_validate(timeline.model_dump())
    validate_assets(db, project.id, timeline)
    if timeline.model_dump() == project.timeline:
        raise ValueError('This plan makes no change to the saved timeline')
    return timeline, changes, sorted(affected), destructive
