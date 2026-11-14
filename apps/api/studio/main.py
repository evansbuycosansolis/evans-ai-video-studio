import json
import shutil
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import UUID
from alembic import command
from alembic.config import Config
from fastapi import FastAPI, HTTPException, UploadFile, Request
from fastapi.responses import FileResponse, JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware
from sqlalchemy import select, delete, update
from starlette.concurrency import run_in_threadpool
from .config import MAX_UPLOAD, asset_dir, FFMPEG, FFPROBE
from .db import Session, Project, MediaAsset, Revision, RenderJob, AIConversation, EditingPlan, GenerationJob, uid, now
from .schema import Timeline, SaveTimeline, ProjectInput, ExportSettings
from .media import ALLOWED, inspect_media
from .renderer import Worker
from .generation.worker import GenerationWorker
from .timeline_service import validate_assets, write_timeline

worker = Worker()
generation_worker = GenerationWorker()

def migrate():
    config = Config(str(Path(__file__).resolve().parents[1] / 'alembic.ini'))
    command.upgrade(config, 'head')

@asynccontextmanager
async def lifespan(app):
    migrate()
    worker.start()
    generation_worker.start()
    yield
    generation_worker.close()
    worker.close()

app = FastAPI(title='Evans AI Video Studio', lifespan=lifespan)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=['127.0.0.1', 'localhost', 'testserver'])

class BodyLimitMiddleware:
    """Count actual ASGI body bytes, including chunked multipart uploads."""
    def __init__(self, app): self.app = app
    async def __call__(self, scope, receive, send):
        total = 0
        async def limited_receive():
            nonlocal total
            message = await receive()
            if message['type'] == 'http.request':
                total += len(message.get('body', b''))
                if total > MAX_UPLOAD + 1024*1024:
                    raise HTTPException(413, 'Request exceeds upload size limit')
            return message
        await self.app(scope, limited_receive, send)

app.add_middleware(BodyLimitMiddleware)

@app.middleware('http')
async def local_guard(request: Request, call_next):
    origin = request.headers.get('origin')
    if origin and origin not in {'http://127.0.0.1:3000', 'http://localhost:3000', 'http://127.0.0.1:8765', 'http://localhost:8765'}:
        return JSONResponse({'detail': 'Cross-origin access denied'}, status_code=403)
    if request.method in {'POST', 'PUT', 'DELETE', 'PATCH'} and request.headers.get('sec-fetch-site') == 'cross-site':
        return JSONResponse({'detail': 'Cross-site mutation denied'}, status_code=403)
    length = request.headers.get('content-length')
    if length:
        try: declared = int(length)
        except ValueError: return JSONResponse({'detail': 'Invalid Content-Length'}, status_code=400)
        if declared > MAX_UPLOAD + 1024*1024:
            return JSONResponse({'detail': 'Upload exceeds size limit'}, status_code=413)
    return await call_next(request)

def project_or_404(db, project_id):
    try: UUID(project_id)
    except ValueError: raise HTTPException(404, 'Project not found')
    project = db.get(Project, project_id)
    if not project: raise HTTPException(404, 'Project not found')
    return project

def project_json(p):
    return dict(id=p.id, name=p.name, revision=p.revision, timeline=p.timeline, created_at=p.created_at, updated_at=p.updated_at)

def asset_json(a):
    directory = asset_dir(a.project_id)
    return dict(id=a.id, project_id=a.project_id, name=a.name, kind=a.kind, duration=a.duration, width=a.width, height=a.height, size=a.size, waveform=a.waveform, missing=not (directory/a.filename).is_file(), url=f'/api/assets/{a.id}/file', thumbnail_url=f'/api/assets/{a.id}/thumbnail' if a.thumbnail else None, generation_metadata=a.generation_metadata)

def job_json(j):
    return dict(id=j.id, project_id=j.project_id, status=j.status, progress=j.progress, error=j.error, settings=j.settings, created_at=j.created_at, download_url=f'/api/jobs/{j.id}/file' if j.status == 'completed' else None)

@app.get('/api/health')
def health():
    return {'status':'ok', 'ffmpeg':bool(shutil.which(FFMPEG)), 'ffprobe':bool(shutil.which(FFPROBE)), 'encoder':'libx264 (CPU)', 'generative_ai':False}

@app.get('/api/timeline-schema')
def timeline_schema(): return Timeline.model_json_schema()

@app.get('/api/projects')
def list_projects():
    with Session() as db: return [project_json(p) for p in db.scalars(select(Project).order_by(Project.updated_at.desc()))]

@app.post('/api/projects', status_code=201)
def create_project(body: ProjectInput):
    if not body.name.strip(): raise HTTPException(422, 'Project name cannot be blank')
    with Session() as db:
        p = Project(name=body.name.strip(), timeline=Timeline().model_dump())
        db.add(p); db.flush()
        db.add(Revision(project_id=p.id, number=0, timeline=p.timeline))
        db.commit()
        return project_json(p)

@app.get('/api/projects/{project_id}')
def get_project(project_id: str):
    with Session() as db: return project_json(project_or_404(db, project_id))

@app.patch('/api/projects/{project_id}')
def rename_project(project_id: str, body: ProjectInput):
    if not body.name.strip(): raise HTTPException(422, 'Project name cannot be blank')
    with Session() as db:
        p=project_or_404(db, project_id); p.name=body.name.strip(); p.updated_at=now(); db.commit()
        return project_json(p)

@app.delete('/api/projects/{project_id}', status_code=204)
def delete_project(project_id: str):
    with Session() as db:
        p = project_or_404(db, project_id)
        if db.scalar(select(RenderJob).where(RenderJob.project_id==project_id, RenderJob.status.in_(['running','queued','cancelling']))):
            raise HTTPException(409, 'Cancel or finish renders before deleting this project')
        if db.scalar(select(GenerationJob).where(GenerationJob.project_id==project_id, GenerationJob.status.in_(['queued','running','downloading','validating','cancelling','interrupted']))):
            raise HTTPException(409, 'Resolve or cancel generation jobs before deleting this project; inspect provider billing separately')
        directory = asset_dir(project_id)
        # Delete files first: a cleanup failure remains visible and retryable.
        shutil.rmtree(directory)
        for model in [AIConversation, EditingPlan, Revision, RenderJob, GenerationJob, MediaAsset]: db.execute(delete(model).where(model.project_id==project_id))
        db.delete(p); db.commit()

@app.get('/api/projects/{project_id}/assets')
def get_assets(project_id: str):
    with Session() as db:
        project_or_404(db, project_id)
        return [asset_json(a) for a in db.scalars(select(MediaAsset).where(MediaAsset.project_id==project_id)) if not a.generation_metadata or a.generation_metadata.get('review_status')=='accepted']

@app.post('/api/projects/{project_id}/assets', status_code=201)
async def upload(project_id: str, file: UploadFile):
    with Session() as db: project_or_404(db, project_id)
    ext = Path(file.filename or '').suffix.lower()
    if ext not in ALLOWED: raise HTTPException(415, 'Supported: JPEG, PNG, WebP, MP4, MOV, WebM, MP3, WAV, M4A')
    asset_id = uid()
    path = asset_dir(project_id) / (asset_id + ext)
    total = 0
    try:
        with path.open('wb') as output:
            while chunk := await file.read(1024*1024):
                total += len(chunk)
                if total > MAX_UPLOAD: raise HTTPException(413, 'File exceeds upload size limit')
                output.write(chunk)
        if not total: raise ValueError('Empty upload')
        metadata = await run_in_threadpool(inspect_media, path)
        name = (file.filename or 'media').replace('\\', '/').split('/')[-1][:240]
        with Session() as db:
            project_or_404(db, project_id)
            a = MediaAsset(id=asset_id, project_id=project_id, filename=path.name, name=name, size=total, **metadata)
            db.add(a); db.commit()
            return asset_json(a)
    except HTTPException:
        path.unlink(missing_ok=True)
        raise
    except Exception as exc:
        path.unlink(missing_ok=True)
        path.with_name(path.stem + '-thumb.jpg').unlink(missing_ok=True)
        raise HTTPException(422, f'Media validation failed: {str(exc)[-700:]}')
    finally: await file.close()

@app.get('/api/assets/{asset_id}/{variant}')
def get_asset_file(asset_id: str, variant: str):
    with Session() as db:
        a = db.get(MediaAsset, asset_id)
        if not a or variant not in {'file','thumbnail'}: raise HTTPException(404, 'Asset not found')
        filename = a.filename if variant == 'file' else a.thumbnail
        if not filename: raise HTTPException(404, 'No thumbnail')
        path = asset_dir(a.project_id) / filename
        if not path.is_file(): raise HTTPException(404, 'Source file is missing')
        return FileResponse(path)

@app.put('/api/projects/{project_id}/timeline')
def save_timeline(project_id: str, body: SaveTimeline):
    with Session() as db:
        project_or_404(db, project_id)
        if body.plan_id:
            plan = db.get(EditingPlan, body.plan_id)
            if not plan or plan.project_id != project_id or plan.status != 'applied' or body.timeline.model_dump() not in [plan.before, plan.after]:
                raise HTTPException(422, 'AI history provenance must reference this project and an exact approved before/after snapshot')
        write_timeline(db, project_id, body.revision, body.timeline, body.description, body.plan_id)
        db.commit()
        return project_json(db.get(Project, project_id))

@app.get('/api/projects/{project_id}/history')
def get_history(project_id: str):
    with Session() as db:
        project_or_404(db, project_id)
        return [dict(number=r.number, timeline=r.timeline, created_at=r.created_at, description=r.description, plan_id=r.plan_id) for r in db.scalars(select(Revision).where(Revision.project_id==project_id).order_by(Revision.number.desc()).limit(100))]

@app.get('/api/projects/{project_id}/jobs')
def jobs(project_id: str):
    with Session() as db:
        project_or_404(db, project_id)
        return [job_json(j) for j in db.scalars(select(RenderJob).where(RenderJob.project_id==project_id).order_by(RenderJob.created_at.desc()))]

@app.post('/api/projects/{project_id}/exports', status_code=202)
def export(project_id: str, body: ExportSettings):
    with Session() as db:
        p = project_or_404(db, project_id)
        timeline = Timeline.model_validate(p.timeline)
        if not timeline.scenes: raise HTTPException(422, 'Add a visual scene before exporting')
        validate_assets(db, project_id, timeline)
        for clip in [*timeline.scenes, *timeline.audio]:
            asset = db.get(MediaAsset, clip.media_id)
            if not (asset_dir(project_id)/asset.filename).is_file(): raise HTTPException(422, f'Missing source: {asset.name}')
        if len(list(db.scalars(select(RenderJob).where(RenderJob.status.in_(['running','queued','cancelling']))))) >= 3:
            raise HTTPException(429, 'Finish or cancel a render before starting another')
        job = RenderJob(project_id=project_id, snapshot=timeline.model_dump(), settings=body.model_dump())
        db.add(job); db.commit()
        return job_json(job)

@app.get('/api/jobs/{job_id}')
def get_job(job_id: str):
    with Session() as db:
        j = db.get(RenderJob, job_id)
        if not j: raise HTTPException(404, 'Render not found')
        return job_json(j)

@app.post('/api/jobs/{job_id}/cancel')
def cancel_job(job_id: str):
    with Session() as db:
        j = db.get(RenderJob, job_id)
        if not j: raise HTTPException(404, 'Render not found')
        if j.status in {'queued','running'}:
            j.status='cancelled' if j.status=='queued' else 'cancelling'
            db.commit()
        return job_json(j)

@app.get('/api/jobs/{job_id}/file')
def download(job_id: str):
    with Session() as db:
        j = db.get(RenderJob, job_id)
        if not j or j.status != 'completed' or not j.output: raise HTTPException(404, 'Export not ready')
        path = asset_dir(j.project_id) / j.output
        if not path.is_file(): raise HTTPException(404, 'Export file missing')
        return FileResponse(path, media_type='video/mp4', filename='Evans-Studio-' + job_id[:8] + '.mp4')

from .director_routes import router as director_router
app.include_router(director_router)

from .generation.routes import router as generation_router
app.include_router(generation_router)
