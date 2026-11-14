"""Offline wire-contract coverage. No GPU/service requests or real model output."""
import json
import runpy
import sys
from pathlib import Path
from uuid import uuid4
import httpx
import pytest
from studio.db import Session,GenerationJob,GenerationBudget
from studio.generation.config import GenerationSettings
from studio.generation.providers import ComfyUIProvider,MockGenerationProvider,GenerationError
from studio.generation.schema import GenerationRequest
from studio.generation.workflow import ROLES,workflow_profile,model_catalog
from studio.media import run,probe
from studio.config import FFMPEG
from test_generation import gen,generated_fixture,object_info,proposal,approve,current
from test_editor import upload,audio_bytes,save,wait_job


def modern_object_info():
    info=object_info()
    fixture=json.loads((Path(__file__).parent/'fixtures/comfy044-video-contract.json').read_text())
    info.update(fixture['nodes'])
    return info


@pytest.mark.parametrize('profile,version',[('comfy-0.3.59','0.3.59'),('comfy-0.44.0','0.44.0')])
def test_versioned_submission_output_and_cancellation(profile,version,tmp_path):
    requests=[];pid=str(uuid4())
    info=modern_object_info() if version=='0.44.0' else object_info()
    def handler(req):
        requests.append(req)
        if req.url.path=='/system_stats':return httpx.Response(200,json={'system':{'comfyui_version':version},'devices':[{'name':'RTX 4090','type':'cuda','vram_total':24*1024**3}]})
        if req.url.path=='/object_info':return httpx.Response(200,json=info)
        if req.url.path=='/prompt':return httpx.Response(200,json={'prompt_id':pid,'node_errors':{}})
        if req.url.path.startswith('/history/'):
            return httpx.Response(200,json={pid:{'status':{'completed':True},'outputs':{'58':{'images':[{'filename':'wan.mp4','subfolder':'evans','type':'output'}]}}}})
        if req.url.path=='/view':return httpx.Response(200,content=b'synthetic contract bytes')
        return httpx.Response(200,json={})
    settings=GenerationSettings(base_url='http://localhost:8188',comfy_profile=profile)
    provider=ComfyUIProvider(settings,transport=httpx.MockTransport(handler));provider._connect_progress=lambda j:None
    try:
        ready=provider.readiness()
        assert ready['workflow_version']==workflow_profile(profile)['workflow_version']
        assert not ready['worker_commit_verified']
        params=GenerationRequest(source_asset_id='photo',motion_prompt='Leaves sway gently.',resolution='640x352',frames=49)
        provider.submit(params,'evans/source.png',pid)
        payload=json.loads(next(r.content for r in requests if r.url.path=='/prompt'))
        graph=payload['prompt'];output=graph[ROLES['output']]['inputs']
        assert output['format']=='mp4'
        if version=='0.44.0':assert output['format.codec']=='h264' and 'codec' not in output
        else:assert output['codec']=='h264' and 'format.codec' not in output
        latent=graph[ROLES['latent']]['inputs']
        assert (latent['width'],latent['height'],latent['length'])==(640,352,49)
        assert latent['start_image']==[ROLES['image'],0]
        state=provider.poll(pid);assert state.state=='completed'
        destination=tmp_path/'download.mp4';provider.download(state.output,destination)
        assert destination.read_bytes()==b'synthetic contract bytes'
        provider.cancel(pid)
        assert [json.loads(r.content) for r in requests if r.url.path in {'/queue','/interrupt'}]==[{'delete':[pid]},{'prompt_id':pid}]
    finally:provider.close()


@pytest.mark.parametrize('mutation', ['version','static_format','missing_h264','required_input','missing_model'])
def test_modern_readiness_rejects_incompatible_contract_before_upload(mutation):
    info=modern_object_info();version='0.44.0'
    if mutation=='version':version='0.45.0'
    if mutation=='static_format':info['SaveVideo']['input']['required']['format']=[['mp4'],{}]
    if mutation=='missing_h264':info['SaveVideo']['input']['required']['format'][1]['options'][0]['inputs']['required']['codec'][1]['options']=[]
    if mutation=='required_input':info['CreateVideo']['input']['required']['new_required']=['STRING',{}]
    if mutation=='missing_model':info['CLIPLoader']['input']['required']['clip_name']=[[],{}]
    methods=[]
    def handler(r):
        methods.append(r.method)
        return httpx.Response(200,json={'system':{'comfyui_version':version}} if r.url.path=='/system_stats' else info)
    provider=ComfyUIProvider(GenerationSettings(base_url='http://localhost:8188',comfy_profile='comfy-0.44.0'),transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(GenerationError):provider.readiness()
        assert methods==['GET','GET']
    finally:provider.close()


def test_profile_selection_is_bound_to_cost_approval(client,gen):
    previous=gen['settings'].fingerprint;job=proposal(client,gen)
    gen['settings'].comfy_profile='comfy-0.44.0'
    assert gen['settings'].fingerprint!=previous
    assert approve(client,gen,job).status_code==409
    small=proposal(client,gen,resolution='640x352')
    assert small['workflow_version']==workflow_profile('comfy-0.44.0')['workflow_version']
    assert small['quote']['frame_count']==49
    assert model_catalog('comfy-0.44.0')[0]['workflow_version']==small['workflow_version']
    assert approve(client,gen,small,approve_source_upload=False).status_code==422
    assert not gen['provider'].submissions


def test_completed_remote_failure_releases_slot_but_retains_cap(client,gen):
    class Failed(MockGenerationProvider):
        def poll(self,remote_id):raise GenerationError('Remote execution failed',remote_terminal=True)
    gen['worker'].provider_factory=lambda s:Failed(s)
    job=proposal(client,gen);approve(client,gen,job);gen['worker'].process(job['id'])
    failed=current(client,gen,job)
    assert failed['status']=='failed' and failed['reserved_usd']==.5
    with Session() as db:assert db.get(GenerationBudget,db.get(GenerationJob,job['id']).budget_id).active_job_id is None
    assert len(client.get(f"/api/projects/{gen['project']['id']}/assets").json())==1


def test_cancel_during_download_cannot_import_completed_output(client,gen):
    class CancelDuringDownload(MockGenerationProvider):
        def download(self,output,destination):
            with Session() as db:
                job=db.get(GenerationJob,self.submissions[0]);job.status='cancelling';db.commit()
            super().download(output,destination)
    provider=CancelDuringDownload(gen['settings'],gen['fixture']);gen['worker'].provider_factory=lambda s:provider
    job=proposal(client,gen);approve(client,gen,job);gen['worker'].process(job['id'])
    result=current(client,gen,job)
    assert result['status']=='cancelled' and not result['output_asset_id']
    assert provider.cancelled==[job['id']] and result['reserved_usd']==.5


def test_low_resolution_music_replace_reopen_and_export(client,gen,tmp_path):
    fixture=tmp_path/'small.mp4'
    run([FFMPEG,'-v','error','-f','lavfi','-i','testsrc2=s=640x352:r=24','-frames:v','49','-c:v','libx264','-preset','veryfast','-threads','4','-pix_fmt','yuv420p',str(fixture)])
    gen['settings'].comfy_profile='comfy-0.44.0';gen['provider'].output_path=fixture
    p=gen['project'];music=upload(client,p['id'],'original.wav',audio_bytes(4))
    p['timeline']['audio']=[{'id':'music','media_id':music['id'],'duration':4,'volume':.7}]
    assert save(client,p,p['timeline'],p['revision']).status_code==200
    p=client.get('/api/projects/'+p['id']).json()
    job=proposal(client,gen,resolution='640x352');assert approve(client,gen,job).status_code==200
    gen['worker'].process(job['id']);job=current(client,gen,job)
    assert job['status']=='completed' and job['output_metadata']['width']==640
    url=f"/api/projects/{p['id']}/generations/{job['id']}"
    assert client.post(url+'/review',json={'decision':'accepted','confirm_generated_motion':True}).status_code==200
    used=client.post(url+'/use',json={'mode':'replace','scene_id':p['timeline']['scenes'][0]['id'],'revision':p['revision'],'confirm_replace':True})
    assert used.status_code==200,used.text
    reopened=client.get('/api/projects/'+p['id']).json()
    assert reopened['timeline']['audio']==p['timeline']['audio']
    assert reopened['timeline']['scenes'][0]['media_id']==job['output_asset_id']
    exported=client.post(f"/api/projects/{p['id']}/exports",json={'resolution':'720p','fps':24}).json()
    wait_job(client,exported['id'])
    output=tmp_path/'export.mp4';output.write_bytes(client.get('/api/jobs/'+exported['id']+'/file').content)
    streams=probe(output)['streams'];v=next(s for s in streams if s['codec_type']=='video');a=next(s for s in streams if s['codec_type']=='audio')
    assert v['codec_name']=='h264' and a['codec_name']=='aac'
    assert abs(float(v['duration'])-float(a['duration']))<.1
    run([FFMPEG,'-v','error','-i',str(output),'-f','null','-'],120)


def test_acceptance_helper_preflight_never_uploads_or_submits(monkeypatch):
    requests=[]
    class LocalAPI:
        def __init__(self,**kw):pass
        def request(self,method,path,**kw):
            requests.append((method,path))
            return httpx.Response(200,json={'ready':True},request=httpx.Request(method,'http://localhost'+path))
    monkeypatch.setattr(httpx,'Client',LocalAPI)
    monkeypatch.setattr(sys,'argv',['real_generation_acceptance.py','--preflight-only'])
    with pytest.raises(SystemExit) as done:
        runpy.run_path(str(Path(__file__).resolve().parents[3]/'scripts/real_generation_acceptance.py'),run_name='__main__')
    assert done.value.code==0
    assert requests==[('GET','/generation/status'),('POST','/generation/test-worker')]


def test_acceptance_helper_requires_reviewed_job_before_paid_approval(monkeypatch):
    monkeypatch.setattr(sys,'argv',['real_generation_acceptance.py','--project-id','p','--source-id','photo','--approve-generation','--approve-source-upload'])
    monkeypatch.setattr(httpx,'Client',lambda **kw:pytest.fail('Must reject before any HTTP request'))
    with pytest.raises(SystemExit) as done:
        runpy.run_path(str(Path(__file__).resolve().parents[3]/'scripts/real_generation_acceptance.py'),run_name='__main__')
    assert done.value.code==2


def test_progress_ignores_other_prompts_and_reconnects_after_disconnect():
    import websocket
    pid=str(uuid4());other=str(uuid4())
    class Socket:
        def __init__(self):self.closed=False;self.events=iter([
            json.dumps({'type':'progress','data':{'prompt_id':other,'value':9,'max':10}}),
            json.dumps({'type':'progress','data':{'prompt_id':pid,'value':3,'max':20}})])
        def recv(self):
            try:return next(self.events)
            except StopIteration:raise websocket.WebSocketConnectionClosedException()
        def close(self):self.closed=True
    provider=ComfyUIProvider(GenerationSettings(base_url='http://localhost:8188'),transport=httpx.MockTransport(lambda r:httpx.Response(200,json={})))
    socket=Socket();provider.socket=socket
    try:
        assert provider._progress(pid)==.15
        assert socket.closed and provider.socket is None
        connections=[];provider._connect_progress=lambda j:connections.append(j)
        assert provider._progress(pid) is None and connections==[pid]
    finally:provider.close()


def test_history_failure_is_terminal_and_does_not_download():
    pid=str(uuid4());paths=[]
    def handler(r):
        paths.append(r.url.path)
        return httpx.Response(200,json={pid:{'status':{'completed':False,'status_str':'error','messages':[['execution_error',{'exception_message':'private worker detail'}]]}}})
    provider=ComfyUIProvider(GenerationSettings(base_url='http://localhost:8188',comfy_profile='comfy-0.44.0'),transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(GenerationError) as failed:provider.poll(pid)
        assert failed.value.remote_terminal and 'private worker detail' not in str(failed.value)
        assert paths==['/history/'+pid]
    finally:provider.close()
