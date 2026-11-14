"""Single durable worker. Ambiguous submissions are reconciled, never retried."""
import threading
from datetime import datetime
from pathlib import Path
from PIL import Image,ImageOps
from sqlalchemy import select,update
from ..db import Session,GenerationJob,MediaAsset,now
from ..config import asset_dir
from .providers import get_generation_provider,get_generation_settings,GenerationError,MockGenerationProvider
from .schema import GenerationRequest
from .service import ACTIVE,utc,release_unsubmitted,release_slot
from .validation import validate_and_import


def change(job_id,**values):
    with Session() as db:
        job=db.get(GenerationJob,job_id)
        if not job:return
        for key,value in values.items():setattr(job,key,value)
        job.updated_at=now();db.commit()


def advance(job_id,status):
    # A concurrent Cancel must not be overwritten by a successful poll/download.
    with Session() as db:
        result=db.execute(update(GenerationJob).where(GenerationJob.id==job_id,GenerationJob.status.in_(['queued','running','downloading'])).values(status=status,updated_at=now()))
        db.commit();return result.rowcount==1


class GenerationWorker:
    def __init__(self,provider_factory=None,settings_factory=None):
        self.provider_factory=provider_factory or get_generation_provider
        self.settings_factory=settings_factory or get_generation_settings
        self.stop=threading.Event();self.thread=None

    def start(self):
        self.stop.clear()
        with Session() as db:
            for job in db.scalars(select(GenerationJob).where(GenerationJob.status.in_(['running','downloading','validating']))):
                job.status='queued';job.events=[*job.events,{'time':now(),'event':'Restart recovery: reconcile existing remote ID; never blindly resubmit.'}]
            db.commit()
        self.thread=threading.Thread(target=self.loop,name='generation-worker',daemon=True);self.thread.start()

    def loop(self):
        while not self.stop.is_set():
            try:
                with Session() as db:
                    job=db.scalar(select(GenerationJob).where(GenerationJob.status.in_(['queued','cancelling'])).order_by(GenerationJob.created_at).limit(1))
                    job_id=job.id if job else None
                if job_id:self.process(job_id)
                else:self.stop.wait(.5)
            except Exception:
                self.stop.wait(1)  # Do not kill the queue if storage temporarily fails.

    def process(self,job_id):
        provider=None;raw=None;remote_finished=False
        try:
            settings=self.settings_factory()
            with Session() as db:
                job=db.get(GenerationJob,job_id)
                if not job or job.status not in ACTIVE:return
                if job.configuration_hash!=settings.fingerprint:raise GenerationError('Worker configuration changed after approval. Create a new proposal; do not reuse this approval.')
                if not job.approved_at:raise GenerationError('Generation has not been approved')
                directory=asset_dir(job.project_id)
                source=db.get(MediaAsset,job.source_asset_id)
                params=GenerationRequest.model_validate(job.parameters)
                submitted=job.submission_started
                remote_id=job.remote_id
            provider=self.provider_factory(settings)
            if provider is None:raise GenerationError('Configured video provider is unavailable')
            if isinstance(provider,MockGenerationProvider):change(job_id,provider='mock')
            def cancel_check():
                with Session() as check_db:
                    row=check_db.get(GenerationJob,job_id)
                    return self.stop.is_set() or not row or row.status in {'cancelled','cancelling'} or datetime.fromisoformat(row.deadline_at)<utc()
            provider.cancel_check=cancel_check
            if not submitted:
                with Session() as db:
                    job=db.get(GenerationJob,job_id)
                    if job.status=='cancelled':return
                    if datetime.fromisoformat(job.deadline_at)<utc():
                        job.status='expired';release_unsubmitted(db,job);db.commit();return
                    db.execute(update(GenerationJob).where(GenerationJob.id==job_id,GenerationJob.status=='queued').values(status='running'))
                    db.commit()
                readiness=provider.readiness()
                with Session() as db:
                    row=db.get(GenerationJob,job_id)
                    row.events=[*row.events,{'time':now(),'event':'Worker readiness checked before photo upload.','readiness':readiness}]
                    db.commit()
                image_path=directory/(job_id+'-source.png')
                try:
                    with Image.open(directory/source.filename) as im:ImageOps.exif_transpose(im).convert('RGB').save(image_path)
                    image_name=provider.upload(image_path,job_id)
                finally:image_path.unlink(missing_ok=True)
                with Session() as db:
                    # Cancellation and submission claiming use the same CAS boundary.
                    result=db.execute(update(GenerationJob).where(GenerationJob.id==job_id,GenerationJob.status=='running',GenerationJob.submission_started==False).values(submission_started=True,remote_id=job_id))
                    db.commit()
                    if result.rowcount!=1:return
                remote_id=job_id
                try:provider.submit(params,image_name,job_id)
                except GenerationError as exc:
                    if not exc.ambiguous:raise
                    change(job_id,error='Submission acknowledgement lost. Reconciling the existing remote identifier, without resubmission.')
            while not self.stop.is_set():
                with Session() as db:
                    job=db.get(GenerationJob,job_id)
                    if not job:return
                    status=job.status
                    expired=datetime.fromisoformat(job.deadline_at)<utc()
                if status in {'cancelled','failed','expired'}:return
                if status=='cancelling' or expired:
                    provider.cancel(remote_id)
                    with Session() as db:
                        job=db.get(GenerationJob,job_id);job.status='expired' if expired else 'cancelled';job.error='Remote cancellation requested; verify worker execution and GPU/storage billing separately.';release_slot(db,job);db.commit()
                    if raw:raw.unlink(missing_ok=True)
                    return
                try:
                    state=provider.poll(remote_id)
                    if state.state=='missing':
                        change(job_id,status='interrupted',error=state.detail or 'Remote job missing. No automatic resubmission; inspect worker queue/history.')
                        return
                    if state.progress is not None:change(job_id,progress=state.progress,error=None)
                    if state.state=='completed':
                        remote_finished=True
                        if not advance(job_id,'downloading'):continue
                        raw=directory/(job_id+'-original.mp4')
                        provider.download(state.output,raw)
                        if not advance(job_id,'validating'):continue
                        with Session() as db:
                            job=db.get(GenerationJob,job_id)
                            if job.status=='cancelling':continue
                            asset,metadata=validate_and_import(db,job,raw,directory)
                            # Recheck cancellation before committing an output asset.
                            db.refresh(job)
                            if job.status=='cancelling':db.rollback();continue
                            job.output_asset_id=asset.id;job.original_output=raw.name;job.output_metadata=metadata;job.status='completed';job.progress=1;job.updated_at=now()
                            job.events=[*job.events,{'time':now(),'event':'Output validated and normalized. Timeline unchanged; human review required.'}]
                            release_slot(db,job)
                            db.commit()
                        return
                except GenerationError as exc:
                    if not exc.retryable:raise
                    with Session() as db:
                        job=db.get(GenerationJob,job_id);job.retry_count+=1;job.error=str(exc)
                        exhausted=job.retry_count>=settings.max_retries
                        if exhausted:job.status='interrupted'
                        db.commit()
                    if exhausted:return
                self.stop.wait(settings.poll_seconds)
            change(job_id,status='interrupted',error='Application stopped. Use Resume to reconcile this remote job; it will not be resubmitted.')
        except Exception as exc:
            remote_finished=remote_finished or (isinstance(exc,GenerationError) and exc.remote_terminal)
            message=str(exc) if isinstance(exc,GenerationError) else 'Generation output validation or local processing failed. Check worker formats and local storage.'
            with Session() as db:
                job=db.get(GenerationJob,job_id)
                if job:
                    job.status='cancelled' if job.status=='cancelling' else ('interrupted' if job.submission_started and not remote_finished else 'failed');job.error=message;job.updated_at=now();release_unsubmitted(db,job)
                    if job.status in {'failed','cancelled'}:release_slot(db,job)
                    db.commit()
            if raw:raw.unlink(missing_ok=True)
        finally:
            if provider:provider.close()

    def close(self):
        self.stop.set()
        if self.thread:self.thread.join(timeout=3)
