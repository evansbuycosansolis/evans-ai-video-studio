"""Explicit isolated browser-test harness. Never uses the user's data directory.

No mock is selectable by the production app's environment configuration.
"""
import os
import sys
import tempfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
temporary=Path(tempfile.mkdtemp(prefix='evans-generation-browser-test-'))
os.environ['EVANS_DATA_DIR']=str(temporary)
os.environ['EVANS_DATABASE_URL']='sqlite:///'+(temporary/'test.db').as_posix()
os.environ['EVANS_LLM_PROVIDER']='none'
os.environ['EVANS_GENERATION_BUDGET_SESSION']='isolated-browser-test'
sys.path.insert(0,str(ROOT/'apps/api'))

from studio.main import app,generation_worker
from studio.generation.config import GenerationSettings
from studio.generation.providers import MockGenerationProvider,get_generation_settings
from studio.generation import routes
from studio.media import run
from studio.config import FFMPEG
from studio.main import migrate
from studio.db import Session,Project,Revision
from studio.schema import Timeline

migrate()
with Session() as db:
    project=Project(name='Isolated acceptance workspace',timeline=Timeline().model_dump())
    db.add(project);db.flush();db.add(Revision(project_id=project.id,number=0,timeline=project.timeline));db.commit()

fixture=temporary/'explicit-synthetic-test-clip.mp4'
run([FFMPEG,'-v','error','-f','lavfi','-i','testsrc2=s=640x352:r=24','-frames:v','49','-c:v','libx264','-preset','veryfast','-threads','4','-pix_fmt','yuv420p',str(fixture)])
settings=GenerationSettings(provider='comfyui',base_url='http://127.0.0.1:8188',hourly_rate=.6,estimate_seconds=30,timeout_seconds=60,poll_seconds=.1,comfy_profile='comfy-0.44.0')
factory=lambda config:MockGenerationProvider(config,fixture)
app.dependency_overrides[get_generation_settings]=lambda:settings
routes.get_generation_provider=factory
generation_worker.provider_factory=factory
generation_worker.settings_factory=lambda:settings

if __name__=='__main__':
    import uvicorn
    print('ISOLATED TEST SERVER: synthetic clips only; no GPU or real AI generation. Data: '+str(temporary),flush=True)
    uvicorn.run(app,host='127.0.0.1',port=8765)
