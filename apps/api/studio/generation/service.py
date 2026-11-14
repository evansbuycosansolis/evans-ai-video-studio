"""Proposals and conservative, persistent approval/budget bookkeeping."""
from datetime import datetime,timedelta,timezone
import os
from fastapi import HTTPException
from sqlalchemy import select,update
from ..db import GenerationJob,GenerationBudget,MediaAsset,Project,uid,now
from ..config import asset_dir
from .schema import GenerationRequest,MODEL_VERSION,WORKFLOW_VERSION

ACTIVE={'queued','running','downloading','validating','cancelling'}
TERMINAL={'completed','failed','cancelled','expired','interrupted'}


def utc():return datetime.now(timezone.utc)


def project(db,project_id):
    p=db.get(Project,project_id)
    if not p:raise HTTPException(404,'Project not found')
    return p


def cost_quote(settings,params):
    seconds=settings.estimate_seconds
    rate=settings.hourly_rate
    return dict(hourly_rate_usd=rate,estimated_seconds=seconds,
        estimated_cost_usd=round(rate*seconds/3600,6) if rate and seconds else None,
        timeout_exposure_usd=round(rate*settings.timeout_seconds/3600,6) if rate else None,
        timeout_seconds=settings.timeout_seconds,per_job_limit_usd=settings.per_job_budget,session_limit_usd=settings.session_budget,
        basis='Operator-configured rate and benchmark time, not a provider quote or actual billing',
        warning='Unbenchmarked estimate. App limits cannot stop pod/volume billing. Verify provider billing and shutdown separately.',
        requested_duration_seconds=params.frames/params.fps,frame_count=params.frames)


def create_proposal(db,project_id,params,settings,request_id):
    p=project(db,project_id)
    existing=db.scalar(select(GenerationJob).where(GenerationJob.client_request_id==request_id))
    if existing:
        if existing.project_id!=project_id or existing.parameters!=params.model_dump():raise HTTPException(409,'Idempotency key was already used for a different proposal')
        return existing
    asset=db.get(MediaAsset,params.source_asset_id)
    if not asset or asset.project_id!=project_id or asset.kind!='image':raise HTTPException(422,'Generation source must be a photograph in this project')
    if not (asset_dir(project_id)/asset.filename).is_file():raise HTTPException(422,'Source photograph is missing')
    if params.source_scene_id:
        scene=next((s for s in p.timeline['scenes'] if s['id']==params.source_scene_id),None)
        scene_asset=db.get(MediaAsset,scene['media_id']) if scene else None
        if not scene_asset or (scene_asset.id!=asset.id and (scene_asset.generation_metadata or {}).get('source_asset_id')!=asset.id):
            raise HTTPException(422,'Source scene does not reference this photograph or its generated derivative')
    if params.parent_job_id:
        parent=db.get(GenerationJob,params.parent_job_id)
        if not parent or parent.project_id!=project_id:raise HTTPException(422,'Regeneration parent is not in this project')
    from .workflow import workflow_profile
    selected=workflow_profile(settings.comfy_profile)
    job=GenerationJob(project_id=project_id,source_asset_id=asset.id,source_scene_id=params.source_scene_id,
        client_request_id=request_id,model_id=params.model_id,model_version=MODEL_VERSION,workflow_version=selected['workflow_version'],
        parameters=params.model_dump(),provider=settings.provider,configuration_hash=settings.fingerprint,
        quote=cost_quote(settings,params),quote_expires_at=(utc()+timedelta(minutes=10)).isoformat(),events=[{'time':now(),'event':'Proposal created. No worker submission or media upload.'}])
    db.add(job);db.flush();return job


def approve(db,job,body,settings):
    if job.status!='awaiting_approval':
        if job.status in ACTIVE|{'completed'} and job.approved_at:return job
        raise HTTPException(409,'Job is not awaiting approval')
    if settings.provider!='comfyui' or not settings.base_url:raise HTTPException(503,'Configure a ComfyUI worker before approving generation')
    try:settings.validate_endpoint()
    except ValueError as exc:raise HTTPException(422,str(exc))
    if not body.approve_cost or not body.approve_source_upload:raise HTTPException(422,'Approve both the estimated GPU cost and photograph upload explicitly')
    if body.quote_token!=job.quote_token or job.configuration_hash!=settings.fingerprint:raise HTTPException(409,'Configuration or quote changed. Create a new proposal.')
    if datetime.fromisoformat(job.quote_expires_at)<utc():raise HTTPException(409,'Quote expired. Create a new proposal.')
    quote=job.quote
    if quote['estimated_cost_usd'] is None or quote['timeout_exposure_usd'] is None:
        raise HTTPException(422,'Cost is unknown. Configure the current hourly rate and a benchmark-based time estimate before paid generation.')
    if max(quote['estimated_cost_usd'],quote['timeout_exposure_usd'])>body.max_cost_usd or body.max_cost_usd>settings.per_job_budget:
        raise HTTPException(422,'Estimate or timeout exposure exceeds the approved per-job budget')
    if db.scalar(select(GenerationJob).where(GenerationJob.status.in_(list(ACTIVE)))):raise HTTPException(409,'Finish or cancel the active generation before approving another')
    budget_id=os.getenv('EVANS_GENERATION_BUDGET_SESSION','initial-test')[:100]
    budget=db.get(GenerationBudget,budget_id)
    if not budget:db.add(GenerationBudget(id=budget_id,reserved_usd=0));db.flush()
    claimed=db.execute(update(GenerationJob).where(GenerationJob.id==job.id,GenerationJob.status=='awaiting_approval').values(status='queued'))
    if claimed.rowcount!=1:raise HTTPException(409,'Job was already approved in another session')
    result=db.execute(update(GenerationBudget).where(GenerationBudget.id==budget_id,GenerationBudget.active_job_id==None,GenerationBudget.reserved_usd+body.max_cost_usd<=settings.session_budget+1e-8).values(reserved_usd=GenerationBudget.reserved_usd+body.max_cost_usd,active_job_id=job.id))
    if result.rowcount!=1:raise HTTPException(422,'Persistent session budget or single-active-job limit would be exceeded. No job submitted.')
    job.status='queued';job.approved_at=now();job.updated_at=now();job.budget_id=budget_id;job.reserved_usd=body.max_cost_usd;job.max_cost_usd=body.max_cost_usd
    job.deadline_at=(utc()+timedelta(seconds=settings.timeout_seconds)).isoformat()
    job.events=[*job.events,{'time':now(),'event':'User approved cost and image upload; budget cap reserved.'}]
    return job


def release_unsubmitted(db,job):
    if not job.submission_started and job.reserved_usd and job.budget_id:
        db.execute(update(GenerationBudget).where(GenerationBudget.id==job.budget_id).values(reserved_usd=GenerationBudget.reserved_usd-job.reserved_usd))
        job.reserved_usd=0;job.actual_cost_usd=0
        release_slot(db,job)


def release_slot(db,job):
    if job.budget_id:
        db.execute(update(GenerationBudget).where(GenerationBudget.id==job.budget_id,GenerationBudget.active_job_id==job.id).values(active_job_id=None))


def job_json(job):
    return dict(id=job.id,project_id=job.project_id,source_asset_id=job.source_asset_id,source_scene_id=job.source_scene_id,
        model_id=job.model_id,model_version=job.model_version,workflow_version=job.workflow_version,parameters=job.parameters,
        provider=job.provider,remote_id=job.remote_id,status=job.status,progress=job.progress,progress_scope='Current sampler node when available; not total wall time',
        quote=job.quote,quote_token=job.quote_token,quote_expires_at=job.quote_expires_at,reserved_usd=job.reserved_usd,
        max_cost_usd=job.max_cost_usd,actual_cost_usd=job.actual_cost_usd,decision=job.decision,error=job.error,
        output_asset_id=job.output_asset_id,output_metadata=job.output_metadata,events=job.events,
        created_at=job.created_at,updated_at=job.updated_at,approved_at=job.approved_at,deadline_at=job.deadline_at,
        original_url=f'/api/projects/{job.project_id}/generations/{job.id}/original' if job.original_output and job.status=='completed' else None)
