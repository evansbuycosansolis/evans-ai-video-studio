import os
from fastapi import APIRouter,Depends,Header,HTTPException
from fastapi.responses import FileResponse
from sqlalchemy import select,update
from ..db import Session,GenerationJob,GenerationBudget,MediaAsset,uid,now
from ..config import asset_dir
from ..schema import Scene,Timeline,Strict
from ..timeline_service import write_timeline
from .providers import get_generation_settings,get_generation_provider,GenerationError
from .schema import GenerationRequest,ApproveGeneration,UseGeneration
from .service import create_proposal,approve,project,job_json,ACTIVE,release_unsubmitted
from .workflow import model_catalog
from .infrastructure import RunPodInfrastructureProvider
from .service import release_slot

router=APIRouter(prefix='/api',tags=['AI video generation'])


def owned(db,project_id,job_id):
    project(db,project_id);job=db.get(GenerationJob,job_id)
    if not job or job.project_id!=project_id:raise HTTPException(404,'Generation job not found')
    return job


@router.get('/generation/status')
def status(settings=Depends(get_generation_settings)):
    with Session() as db:
        budget=db.get(GenerationBudget,os.getenv('EVANS_GENERATION_BUDGET_SESSION','initial-test')[:100])
        reserved=budget.reserved_usd if budget else 0
    configured=settings.provider=='comfyui' and bool(settings.base_url)
    try:host=settings.validate_endpoint() if configured else None
    except ValueError:host=None;configured=False
    return dict(configured=configured,provider=settings.provider,worker_host=host,infrastructure=settings.infrastructure,
        message='Settings loaded; use Test worker to verify connectivity/models.' if configured else 'Configure an authenticated ComfyUI worker. AI Motion is unavailable; Smart Motion and editing remain local.',
        models=model_catalog(settings.comfy_profile),workflow_profile=settings.comfy_profile,hourly_rate_usd=settings.hourly_rate,estimated_seconds=settings.estimate_seconds,
        per_job_budget_usd=settings.per_job_budget,session_budget_usd=settings.session_budget,reserved_usd=reserved,
        available_usd=max(0,settings.session_budget-reserved),real_generation_verified=False)


@router.post('/generation/test-worker')
def test_worker(settings=Depends(get_generation_settings)):
    provider=None
    try:
        provider=get_generation_provider(settings)
        if provider is None:raise HTTPException(503,'No ComfyUI worker configured')
        result=provider.readiness()
        if settings.infrastructure=='runpod':result['infrastructure']=RunPodInfrastructureProvider(settings).inspect()
        return result
    except (GenerationError,ValueError) as exc:raise HTTPException(502,str(exc))
    finally:
        if provider:provider.close()


@router.get('/projects/{project_id}/generations')
def list_jobs(project_id:str):
    with Session() as db:
        project(db,project_id)
        return [job_json(j) for j in db.scalars(select(GenerationJob).where(GenerationJob.project_id==project_id).order_by(GenerationJob.created_at.desc()).limit(100))]


@router.post('/projects/{project_id}/generations',status_code=201)
def propose(project_id:str,body:GenerationRequest,idempotency_key:str|None=Header(default=None,max_length=100),settings=Depends(get_generation_settings)):
    with Session() as db:
        job=create_proposal(db,project_id,body,settings,idempotency_key or uid());db.commit();return job_json(job)


@router.get('/projects/{project_id}/generations/{job_id}')
def get_job(project_id:str,job_id:str):
    with Session() as db:return job_json(owned(db,project_id,job_id))


@router.post('/projects/{project_id}/generations/{job_id}/approve')
def approve_job(project_id:str,job_id:str,body:ApproveGeneration,settings=Depends(get_generation_settings)):
    with Session() as db:
        job=owned(db,project_id,job_id);approve(db,job,body,settings);db.commit();return job_json(job)


@router.post('/projects/{project_id}/generations/{job_id}/cancel')
def cancel(project_id:str,job_id:str):
    with Session() as db:
        job=owned(db,project_id,job_id)
        if job.status in {'completed','failed','cancelled','expired'}:return job_json(job)
        result=db.execute(update(GenerationJob).where(GenerationJob.id==job_id,GenerationJob.submission_started==False).values(status='cancelled'))
        db.refresh(job)
        if result.rowcount:release_unsubmitted(db,job)
        else:job.status='cancelling'
        job.updated_at=now();db.commit();return job_json(job)


@router.post('/projects/{project_id}/generations/{job_id}/resume')
def resume(project_id:str,job_id:str):
    with Session() as db:
        job=owned(db,project_id,job_id)
        if job.status!='interrupted' or not job.remote_id:raise HTTPException(409,'Only interrupted jobs with a known remote ID can be reconciled')
        job.status='queued';job.retry_count=0;job.error=None;job.updated_at=now();db.commit();return job_json(job)


class Review(Strict):
    decision:str
    confirm_generated_motion:bool=False


class AbandonMonitoring(Strict):
    confirm_provider_cleanup:bool


@router.post('/projects/{project_id}/generations/{job_id}/abandon-monitoring')
def abandon(project_id:str,job_id:str,body:AbandonMonitoring):
    with Session() as db:
        job=owned(db,project_id,job_id)
        if job.status not in {'interrupted','cancelling'} or not body.confirm_provider_cleanup:
            raise HTTPException(422,'First verify remote job/worker cleanup and provider billing, then explicitly confirm. This action only stops local monitoring.')
        job.status='cancelled';job.error='Local monitoring abandoned after operator cleanup acknowledgement. No provider lifecycle action was performed; reserved budget is retained.'
        release_slot(db,job);db.commit();return job_json(job)


@router.post('/projects/{project_id}/generations/{job_id}/review')
def review(project_id:str,job_id:str,body:Review):
    with Session() as db:
        job=owned(db,project_id,job_id)
        if job.status!='completed' or not job.output_asset_id:raise HTTPException(409,'Generation has not completed')
        if body.decision not in {'accepted','rejected'}:raise HTTPException(422,'Choose accepted or rejected')
        if body.decision=='accepted' and not body.confirm_generated_motion:raise HTTPException(422,'Review the output for genuine generated object motion before accepting it')
        job.decision=body.decision;job.updated_at=now()
        asset=db.get(MediaAsset,job.output_asset_id)
        asset.generation_metadata={**asset.generation_metadata,'review_status':body.decision,'human_motion_reviewed':body.confirm_generated_motion,'motion_verified':body.confirm_generated_motion and job.provider!='mock'}
        job.output_metadata={**job.output_metadata,'motion_verified':body.confirm_generated_motion and job.provider!='mock'}
        db.commit();return job_json(job)


@router.get('/projects/{project_id}/generations/{job_id}/original')
def original(project_id:str,job_id:str):
    with Session() as db:
        job=owned(db,project_id,job_id)
        if job.status!='completed' or not job.original_output:raise HTTPException(404,'Original generated output is unavailable')
        path=asset_dir(project_id)/job.original_output
        if not path.is_file():raise HTTPException(404,'Original generated output is missing')
        return FileResponse(path,filename='original-'+job.id[:8]+'.mp4')


@router.post('/projects/{project_id}/generations/{job_id}/use')
def use(project_id:str,job_id:str,body:UseGeneration):
    with Session() as db:
        p=project(db,project_id);job=owned(db,project_id,job_id)
        if job.status!='completed' or job.decision!='accepted':raise HTTPException(422,'Accept the generated result before using it')
        asset=db.get(MediaAsset,job.output_asset_id)
        if not asset or not (asset_dir(project_id)/asset.filename).is_file():raise HTTPException(422,'Generated editing proxy is missing')
        timeline=Timeline.model_validate(p.timeline).model_copy(deep=True)
        if body.mode=='insert':timeline.scenes.append(Scene(id=uid(),media_id=asset.id,duration=asset.duration))
        else:
            if not body.confirm_replace:raise HTTPException(422,'Confirm replacement explicitly')
            scene=next((s for s in timeline.scenes if s.id==body.scene_id),None)
            if not scene:raise HTTPException(422,'Replacement scene is not in this project')
            scene.media_id=asset.id;scene.trim_in=0;scene.duration=min(scene.duration,asset.duration);scene.animation='none'
        timeline=Timeline.model_validate(timeline.model_dump())
        write_timeline(db,project_id,body.revision,timeline,'AI video: '+body.mode+' generated clip '+job.id[:8])
        db.commit();db.refresh(p)
        return dict(id=p.id,name=p.name,timeline=p.timeline,revision=p.revision,created_at=p.created_at,updated_at=p.updated_at)
