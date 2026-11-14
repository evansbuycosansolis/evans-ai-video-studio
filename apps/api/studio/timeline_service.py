"""The single validation and revision-write boundary for manual and AI edits."""
from fastapi import HTTPException
from sqlalchemy import select, update
from .db import MediaAsset, Project, Revision, now
from .schema import Timeline


def validate_assets(db, project_id: str, timeline: Timeline):
    assets = {a.id: a for a in db.scalars(select(MediaAsset).where(MediaAsset.project_id == project_id))}
    for visual, clips in [(True, timeline.scenes), (False, timeline.audio)]:
        for clip in clips:
            asset = assets.get(clip.media_id)
            if not asset:
                raise HTTPException(422, 'Timeline references media outside this project')
            if asset.generation_metadata and asset.generation_metadata.get('review_status')!='accepted':
                raise HTTPException(422,'Accept the generated result before adding it to the timeline')
            if (visual and asset.kind == 'audio') or (not visual and asset.kind != 'audio'):
                raise HTTPException(422, 'Media is on the wrong track')
            if visual and asset.kind == 'video' and clip.animation != 'none':
                raise HTTPException(422, 'Smart Motion is available for photos only')
            if asset.kind != 'image' and clip.trim_in + clip.duration > asset.duration + .02:
                raise HTTPException(422, 'Trim and duration exceed the source media')


def write_timeline(db, project_id: str, revision: int, timeline: Timeline, description='Manual edit', plan_id=None):
    """Caller commits; the timeline, history and plan can share one transaction."""
    validate_assets(db, project_id, timeline)
    data = timeline.model_dump()
    result = db.execute(update(Project).where(Project.id == project_id, Project.revision == revision).values(
        timeline=data, revision=revision + 1, updated_at=now()))
    if result.rowcount != 1:
        raise HTTPException(409, 'Project changed in another session. Reopen to load the latest revision.')
    db.add(Revision(project_id=project_id, number=revision + 1, timeline=data, description=description[:500], plan_id=plan_id))
    return data
