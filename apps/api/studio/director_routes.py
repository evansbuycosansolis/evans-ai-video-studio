import asyncio
import json
import os
from fastapi import APIRouter, Depends, HTTPException,Request
from pydantic import ValidationError
from sqlalchemy import select, update
from .db import Session, Project, MediaAsset, AIConversation, EditingPlan,uid
from .schema import Timeline
from .director_schema import DirectorInstruction, DirectorReply, ApprovePlan, UndoAI
from .director_operations import simulate
from .director import build_messages, plan_json
from .llm import get_provider, LLMProvider, ProviderError
from .timeline_service import write_timeline, validate_assets

router = APIRouter(prefix='/api', tags=['AI Director'])
generation_lock = asyncio.Lock()


@router.get('/director/schema')
def operation_schema():
    return DirectorReply.model_json_schema()


def require_project(db, project_id):
    project = db.get(Project, project_id)
    if not project: raise HTTPException(404, 'Project not found')
    return project


@router.get('/director/status')
def status(request:Request,provider: LLMProvider | None = Depends(get_provider)):
    options=[dict(id='openai',label='OpenAI GPT (Cloud)'),dict(id='ollama',label='Ollama (Local)')]
    if os.getenv('EVANS_LLM_PROVIDER')=='compatible':options.append(dict(id='compatible',label='Compatible API'))
    if provider is None:
        selected=request.query_params.get('provider','none')
        return dict(configured=False, provider=selected, model='', remote=selected=='openai', remote_enabled=False,providers=options,
                    message='OpenAI is unavailable. Set OPENAI_API_KEY on the FastAPI backend.' if selected=='openai' else 'Conversational AI is unavailable. Choose a configured provider or configure Ollama / OpenAI on the backend.')
    if provider.settings.provider=='compatible' and not any(p['id']=='compatible' for p in options):options.append(dict(id='compatible',label='Compatible API'))
    spend=None
    if provider.settings.provider=='openai':
        from .director_usage import summary
        spend=summary(provider.settings)
    return dict(configured=True, provider=provider.settings.provider, model=provider.settings.model,providers=options,spend=spend,
                remote=provider.remote, remote_enabled=provider.settings.allow_remote,
                message='Configuration loaded. Use Test connection; no inference runs automatically.')


@router.post('/director/test-connection')
async def test_connection(provider: LLMProvider | None = Depends(get_provider)):
    if provider is None:raise HTTPException(503,'The selected Director provider is not configured')
    try:return await asyncio.wait_for(provider.test_connection(),timeout=min(provider.settings.timeout,30))
    except (ProviderError,asyncio.TimeoutError) as exc:
        raise HTTPException(502,str(exc) if isinstance(exc,ProviderError) else 'Connection test timed out; no inference requested')


@router.get('/projects/{project_id}/director')
def conversation(project_id: str):
    with Session() as db:
        project = require_project(db, project_id)
        messages = list(db.scalars(select(AIConversation).where(AIConversation.project_id==project_id).order_by(AIConversation.created_at.desc()).limit(100)))
        plans = list(db.scalars(select(EditingPlan).where(EditingPlan.project_id==project_id).order_by(EditingPlan.created_at.desc()).limit(30)))
        return dict(messages=[dict(id=m.id,role=m.role,content=m.content,plan_id=m.plan_id,created_at=m.created_at) for m in reversed(messages)],
                    plans=[plan_json(p,project.revision) for p in plans])


@router.post('/projects/{project_id}/director/messages')
async def propose(project_id: str, body: DirectorInstruction, provider: LLMProvider | None = Depends(get_provider)):
    if provider is None: raise HTTPException(503, 'No language model configured. The local editor remains available.')
    if provider.remote and (not provider.settings.allow_remote or not body.allow_remote):
        raise HTTPException(403, 'Remote model requests require backend opt-in and explicit approval for this request. No request was sent.')
    if generation_lock.locked(): raise HTTPException(429, 'Another model request is in progress. Wait before sending another instruction.')
    async with generation_lock:
        with Session() as db:
            project = require_project(db, project_id)
            if project.revision != body.revision: raise HTTPException(409, 'Save/reopen the current project before asking the Director')
            if not body.instruction.strip(): raise HTTPException(422, 'Enter an editing instruction')
            if body.selected_scene_id and body.selected_scene_id not in {s['id'] for s in project.timeline['scenes']}:
                raise HTTPException(422, 'Selected scene is not in this project')
            try: messages = build_messages(db, project, body.instruction, body.selected_scene_id)
            except ValueError as exc: raise HTTPException(422, str(exc))
            db.add(AIConversation(project_id=project_id, role='user', content=body.instruction))
            db.commit()
        usage_id=None
        if provider.settings.provider=='openai':
            from .director_usage import reserve
            usage_id=reserve(provider.settings,project_id,body.request_id or uid(),body.max_cost_usd,messages,DirectorReply.model_json_schema())
        try:
            try:
                raw = await asyncio.wait_for(provider.complete(messages, DirectorReply.model_json_schema()), timeout=provider.settings.timeout)
            finally:
                if usage_id:
                    from .director_usage import settle
                    settle(usage_id,provider)
            if not isinstance(raw, str) or len(raw)>100_000: raise ValueError('Invalid model response size')
            reply = DirectorReply.model_validate_json(raw)
        except (ProviderError, asyncio.TimeoutError, ValidationError, ValueError) as exc:
            message = str(exc) if isinstance(exc, ProviderError) else 'The model returned an invalid editing response or exceeded its time limit. No changes were made. Rephrase and retry.'
            with Session() as db:
                if db.get(Project,project_id):
                    db.add(AIConversation(project_id=project_id,role='error',content=message));db.commit()
            raise HTTPException(502, message)
        with Session() as db:
            project = require_project(db, project_id)
            if project.revision != body.revision:
                message='The timeline changed while the model was planning. No plan was applied. Ask again using the current project.'
                db.add(AIConversation(project_id=project_id,role='error',content=message));db.commit()
                raise HTTPException(409, message)
            plan = None
            if reply.kind=='generation':
                from .generation.schema import GenerationRequest
                from .generation.service import create_proposal,job_json
                from .generation.providers import get_generation_settings
                op=reply.operations[0]
                scene=next((s for s in project.timeline['scenes'] if s['id']==op.scene_id),None)
                if not scene:raise HTTPException(422,'Generation scene is not in this project')
                source=db.get(MediaAsset,scene['media_id'])
                source_id=source.id if source.kind=='image' else (source.generation_metadata or {}).get('source_asset_id')
                if not source_id:raise HTTPException(422,'Choose a photograph or a generated scene with its preserved photograph')
                params=GenerationRequest(source_asset_id=source_id,source_scene_id=scene['id'],model_id=op.model_id,motion_prompt=op.motion_prompt,frames=op.frames,resolution=op.resolution,seed=op.seed)
                job=create_proposal(db,project_id,params,get_generation_settings(),uid())
                message=reply.message+' Proposal only: review AI Motion settings, cost and upload consent before submission.'
                db.add(AIConversation(project_id=project_id,role='assistant',content=message));db.commit()
                return dict(kind='generation',message=message,plan=None,generation=job_json(job))
            if reply.kind == 'plan':
                try:
                    if isinstance(reply.operations[0], UndoAI):
                        last=db.scalar(select(EditingPlan).where(EditingPlan.project_id==project_id,EditingPlan.status=='applied').order_by(EditingPlan.created_at.desc()).limit(1))
                        if not last or last.after != project.timeline:
                            raise ValueError('Manual edits follow the last AI change, or there is no AI edit to undo. Use editor Undo first.')
                        after=Timeline.model_validate(last.before)
                        validate_assets(db,project_id,after)
                        changes=['Undo AI: '+last.description]
                        affected=list({s['id'] for s in project.timeline['scenes']}|{s.id for s in after.scenes})
                        destructive=True
                    else:
                        after, changes, affected, destructive = simulate(db, project, reply.operations)
                except (ValueError, ValidationError, HTTPException) as exc:
                    message='Plan rejected: '+(exc.detail if isinstance(exc,HTTPException) else str(exc))[:1200]
                    db.add(AIConversation(project_id=project_id,role='error',content=message));db.commit()
                    raise HTTPException(422,message)
                plan=EditingPlan(project_id=project_id,revision=project.revision,description='; '.join(changes)[:500],
                    operations=[op.model_dump(exclude_none=True) for op in reply.operations],changes=changes,affected_ids=affected,
                    destructive=destructive,before=project.timeline,after=after.model_dump(),
                    provider=provider.settings.provider,model=provider.settings.model)
                db.add(plan);db.flush()
            message=AIConversation(project_id=project_id,role='assistant',content=reply.message,plan_id=plan.id if plan else None)
            db.add(message);db.commit()
            return dict(kind=reply.kind,message=reply.message,plan=plan_json(plan,project.revision) if plan else None)


@router.post('/projects/{project_id}/director/plans/{plan_id}/reject')
def reject(project_id: str, plan_id: str):
    with Session() as db:
        require_project(db,project_id)
        result=db.execute(update(EditingPlan).where(EditingPlan.id==plan_id,EditingPlan.project_id==project_id,EditingPlan.status=='pending').values(status='rejected'))
        if result.rowcount!=1: raise HTTPException(409,'Plan is missing or has already been resolved')
        db.add(AIConversation(project_id=project_id,role='event',content='Plan rejected; timeline unchanged.',plan_id=plan_id))
        db.commit()
        return {'status':'rejected'}


@router.post('/projects/{project_id}/director/plans/{plan_id}/apply')
def apply(project_id: str, plan_id: str, body: ApprovePlan):
    with Session() as db:
        project=require_project(db,project_id)
        plan=db.get(EditingPlan,plan_id)
        if not plan or plan.project_id!=project_id: raise HTTPException(404,'Plan not found')
        if plan.status!='pending': raise HTTPException(409,'This plan has already been resolved')
        if plan.revision!=project.revision or body.revision!=project.revision or plan.before!=project.timeline:
            raise HTTPException(409,'Plan is stale. Ask the Director to create a new plan against the current timeline.')
        if plan.destructive and not body.confirm_destructive:
            raise HTTPException(422,'Confirm the destructive changes explicitly before applying this plan')
        after=Timeline.model_validate(plan.after)
        # All validation occurs before this transaction can commit.
        write_timeline(db,project_id,project.revision,after,'AI: '+plan.description,plan.id)
        claimed=db.execute(update(EditingPlan).where(EditingPlan.id==plan_id,EditingPlan.status=='pending').values(status='applied'))
        if claimed.rowcount!=1: raise HTTPException(409,'Plan was resolved in another session')
        db.add(AIConversation(project_id=project_id,role='event',content='Applied as one undoable edit: '+plan.description,plan_id=plan_id))
        db.commit()
        db.refresh(project)
        return dict(id=project.id,name=project.name,revision=project.revision,timeline=project.timeline,created_at=project.created_at,updated_at=project.updated_at)
