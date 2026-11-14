import json
from datetime import timedelta
from uuid import uuid4
import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy import select
from studio.main import app,generation_worker
from studio.db import Session,GenerationJob,GenerationBudget,MediaAsset
from studio.generation.config import GenerationSettings
from studio.generation.schema import GenerationRequest
from studio.generation.providers import ComfyUIProvider,MockGenerationProvider,RemoteState,GenerationError,get_generation_settings
from studio.generation.worker import GenerationWorker
from studio.generation.workflow import GRAPH,ROLES,build_workflow,COMFY_VERSION
from studio.generation.infrastructure import RunPodInfrastructureProvider
from studio.generation.service import utc,ACTIVE
from studio.media import run,probe
from studio.config import FFMPEG,asset_dir
from test_editor import upload,image_bytes,scene,save,audio_bytes,wait_job
from test_director import mock,reply,ask


@pytest.fixture(scope='session')
def generated_fixture(tmp_path_factory):
    path=tmp_path_factory.mktemp('generation-output')/'synthetic-motion.mp4'
    run([FFMPEG,'-v','error','-f','lavfi','-i','testsrc2=s=1280x704:r=24','-frames:v','49','-c:v','libx264','-preset','veryfast','-threads','4','-pix_fmt','yuv420p',str(path)])
    return path


@pytest.fixture
def gen(client,project,monkeypatch,generated_fixture):
    generation_worker.close()
    monkeypatch.setenv('EVANS_GENERATION_BUDGET_SESSION',str(uuid4()))
    settings=GenerationSettings(provider='comfyui',base_url='http://127.0.0.1:8188',hourly_rate=.6,estimate_seconds=30,timeout_seconds=60,poll_seconds=.001)
    provider=MockGenerationProvider(settings,generated_fixture)
    worker=GenerationWorker(provider_factory=lambda s:provider,settings_factory=lambda:settings)
    app.dependency_overrides[get_generation_settings]=lambda:settings
    from studio.generation import routes
    monkeypatch.setattr(routes,'get_generation_provider',lambda s:provider)
    a=upload(client,project['id'],'source.png',image_bytes('blue'))
    assert save(client,project,{'scenes':[scene(a)]}).status_code==200
    p=client.get('/api/projects/'+project['id']).json()
    params={'source_asset_id':a['id'],'source_scene_id':p['timeline']['scenes'][0]['id'],'motion_prompt':'Waves move naturally; synthetic test request, not real generation.','frames':49}
    yield dict(project=p,asset=a,params=params,settings=settings,provider=provider,worker=worker,fixture=generated_fixture)
    worker.close()
    app.dependency_overrides.pop(get_generation_settings,None)
    from studio.llm import get_provider
    app.dependency_overrides.pop(get_provider,None)
    with Session() as db:
        for job in db.scalars(select(GenerationJob).where(GenerationJob.project_id==p['id'],GenerationJob.status.in_(list(ACTIVE)))):job.status='cancelled'
        db.commit()


def proposal(client,g,**changes):
    params={**g['params'],**changes}
    r=client.post(f"/api/projects/{g['project']['id']}/generations",json=params,headers={'Idempotency-Key':str(uuid4())})
    assert r.status_code==201,r.text
    return r.json()


def approve(client,g,j,**changes):
    return client.post(f"/api/projects/{g['project']['id']}/generations/{j['id']}/approve",json={'quote_token':j['quote_token'],'approve_cost':True,'approve_source_upload':True,'max_cost_usd':.5,**changes})


def current(client,g,j):return client.get(f"/api/projects/{g['project']['id']}/generations/{j['id']}").json()


def complete(client,g):
    j=proposal(client,g);assert approve(client,g,j).status_code==200
    g['worker'].process(j['id']);j=current(client,g,j)
    assert j['status']=='completed',j
    return j


def test_proposal_no_submission_and_cost_consent(client,gen):
    j=proposal(client,gen)
    assert j['status']=='awaiting_approval' and not gen['provider'].submissions
    assert j['quote']['estimated_cost_usd']==.005
    assert approve(client,gen,j,approve_cost=False).status_code==422
    assert approve(client,gen,j,approve_source_upload=False).status_code==422
    assert approve(client,gen,j,max_cost_usd=.001).status_code==422
    assert approve(client,gen,j).status_code==200
    assert approve(client,gen,j).status_code==200
    assert current(client,gen,j)['reserved_usd']==.5
    assert not gen['provider'].submissions


def test_unknown_cost_and_stale_quotes_block_submission(client,gen):
    gen['settings'].estimate_seconds=None;j=proposal(client,gen)
    assert approve(client,gen,j).status_code==422
    gen['settings'].estimate_seconds=30
    assert approve(client,gen,j).status_code==409
    j=proposal(client,gen)
    with Session() as db:row=db.get(GenerationJob,j['id']);row.quote_expires_at=(utc()-timedelta(seconds=1)).isoformat();db.commit()
    assert approve(client,gen,j).status_code==409


def test_idempotent_proposals_and_wrong_project_source(client,gen):
    url=f"/api/projects/{gen['project']['id']}/generations";key=str(uuid4())
    first=client.post(url,json=gen['params'],headers={'Idempotency-Key':key}).json()
    second=client.post(url,json=gen['params'],headers={'Idempotency-Key':key}).json()
    assert first['id']==second['id']
    assert client.post(url,json={**gen['params'],'motion_prompt':'different'},headers={'Idempotency-Key':key}).status_code==409
    assert client.post(url,json={**gen['params'],'source_asset_id':'foreign'}).status_code==422
    assert client.post(url,json={**gen['params'],'frames':120}).status_code==422


def test_mock_completion_accept_insert_undo_reopen_and_real_render(client,gen):
    p=gen['project'];j=complete(client,gen)
    assert len(gen['provider'].submissions)==1 and j['output_metadata']['test_only']
    assert client.get(f"/api/projects/{p['id']}/assets").json()==[gen['asset']]
    url=f"/api/projects/{p['id']}/generations/{j['id']}"
    body={'revision':p['revision'],'mode':'insert'}
    assert client.post(url+'/use',json=body).status_code==422
    assert client.post(url+'/review',json={'decision':'accepted'}).status_code==422
    assert client.post(url+'/review',json={'decision':'accepted','confirm_generated_motion':True}).status_code==200
    assets=client.get(f"/api/projects/{p['id']}/assets").json();assert len(assets)==2
    assert assets[-1]['generation_metadata']['test_only'] and not assets[-1]['generation_metadata'].get('motion_verified')
    inserted=client.post(url+'/use',json=body);assert inserted.status_code==200,inserted.text
    t=inserted.json();assert len(t['timeline']['scenes'])==2
    # Existing save/history API provides undo without deleting the generated asset.
    assert save(client,p,p['timeline'],t['revision']).status_code==200
    assert client.get('/api/assets/'+j['output_asset_id']+'/file').status_code==200
    assert save(client,p,t['timeline'],t['revision']+1).status_code==200
    music=upload(client,p['id'],'music.wav',audio_bytes(4))
    t['timeline']['audio']=[{'id':'music','media_id':music['id'],'duration':4}]
    assert save(client,p,t['timeline'],t['revision']+2).status_code==200
    exported=client.post(f"/api/projects/{p['id']}/exports",json={'fps':24}).json();wait_job(client,exported['id'])
    assert client.get(f"/api/projects/{p['id']}").json()['timeline']['scenes'][1]['media_id']==j['output_asset_id']
    assert client.get(url+'/original').status_code==200


def test_replace_stale_guard_and_no_automatic_timeline_change(client,gen):
    p=gen['project'];j=complete(client,gen);url=f"/api/projects/{p['id']}/generations/{j['id']}"
    assert client.get('/api/projects/'+p['id']).json()['timeline']==p['timeline']
    client.post(url+'/review',json={'decision':'accepted','confirm_generated_motion':True})
    body={'revision':p['revision'],'mode':'replace','scene_id':p['timeline']['scenes'][0]['id']}
    assert client.post(url+'/use',json=body).status_code==422
    assert client.post(url+'/use',json={**body,'confirm_replace':True,'revision':0}).status_code==409
    updated=client.post(url+'/use',json={**body,'confirm_replace':True}).json()
    assert updated['timeline']['scenes'][0]['media_id']==j['output_asset_id']
    assert client.get(gen['asset']['url']).status_code==200


def test_rejected_output_and_regeneration_preserve_history(client,gen):
    p=gen['project'];j=complete(client,gen)
    client.post(f"/api/projects/{p['id']}/generations/{j['id']}/review",json={'decision':'rejected'})
    second=proposal(client,gen,parent_job_id=j['id'],seed=123)
    assert second['id']!=j['id'] and current(client,gen,j)['decision']=='rejected'
    assert len(client.get(f"/api/projects/{p['id']}/generations").json())==2


def test_cancel_before_submit_releases_budget(client,gen):
    j=proposal(client,gen);approve(client,gen,j)
    r=client.post(f"/api/projects/{gen['project']['id']}/generations/{j['id']}/cancel").json()
    assert r['status']=='cancelled' and r['reserved_usd']==0
    gen['worker'].process(j['id']);assert gen['provider'].submissions==[]


def test_network_retries_interruption_and_resume_never_duplicate(client,gen):
    class DroppedAck(MockGenerationProvider):
        def submit(self,p,i,j):self.submissions.append(j);raise GenerationError('lost acknowledgement',retryable=True,ambiguous=True)
    provider=DroppedAck(gen['settings'],gen['fixture']);provider.states=[RemoteState('missing')]
    gen['worker'].provider_factory=lambda s:provider
    j=proposal(client,gen);approve(client,gen,j);gen['worker'].process(j['id'])
    assert current(client,gen,j)['status']=='interrupted' and len(provider.submissions)==1
    client.post(f"/api/projects/{gen['project']['id']}/generations/{j['id']}/resume")
    gen['worker'].process(j['id'])
    assert current(client,gen,j)['status']=='completed' and len(provider.submissions)==1


def test_worker_restart_recovers_known_prompt_without_resubmit(client,gen):
    j=proposal(client,gen);approve(client,gen,j)
    with Session() as db:
        row=db.get(GenerationJob,j['id']);row.status='running';row.submission_started=True;row.remote_id=row.id;db.commit()
    gen['worker'].process(j['id'])
    assert current(client,gen,j)['status']=='completed' and not gen['provider'].submissions


def test_budget_persists_after_completed_job_and_blocks_excess(client,gen):
    gen['settings'].session_budget=.5
    complete(client,gen)
    other=proposal(client,gen)
    assert approve(client,gen,other).status_code==422
    assert client.get('/api/generation/status').json()['available_usd']==0


def test_invalid_output_is_not_registered(client,gen,tmp_path):
    invalid=tmp_path/'bad.mp4';invalid.write_bytes(b'not a video')
    gen['provider'].output_path=invalid
    j=proposal(client,gen);approve(client,gen,j);gen['worker'].process(j['id'])
    assert current(client,gen,j)['status']=='failed'
    assert len(client.get(f"/api/projects/{gen['project']['id']}/assets").json())==1


def object_info():
    result={}
    for node in GRAPH.values():
        fields={key:([value],) if key in {'unet_name','clip_name','vae_name'} else ['ANY'] for key,value in node['inputs'].items()}
        result[node['class_type']]={'input':{'required':fields}}
    return result


def test_real_comfy_adapter_http_contract_and_security(tmp_path):
    requests=[];pid=str(uuid4())
    def handler(req):
        requests.append(req)
        if req.url.path=='/system_stats':return httpx.Response(200,json={'system':{'comfyui_version':COMFY_VERSION},'devices':[]})
        if req.url.path=='/object_info':return httpx.Response(200,json=object_info())
        if req.url.path=='/upload/image':return httpx.Response(200,json={'name':pid+'.png','subfolder':'evans'})
        if req.url.path=='/prompt':return httpx.Response(200,json={'prompt_id':pid,'node_errors':{}})
        if req.url.path=='/history/'+pid:return httpx.Response(200,json={pid:{'status':{'completed':True},'outputs':{ROLES['output']:{'images':[{'filename':'result.mp4','subfolder':'evans','type':'output'}]}}}})
        if req.url.path=='/view':return httpx.Response(200,content=b'mocked bytes')
        return httpx.Response(200,json={})
    s=GenerationSettings(provider='comfyui',base_url='http://127.0.0.1:8188')
    provider=ComfyUIProvider(s,transport=httpx.MockTransport(handler));provider._connect_progress=lambda j:None
    try:
        assert provider.readiness()['ready']
        image=tmp_path/'source.png';image.write_bytes(image_bytes())
        name=provider.upload(image,pid)
        params=GenerationRequest(source_asset_id='source',motion_prompt='water moves',frames=49)
        assert provider.submit(params,name,pid)==pid
        state=provider.poll(pid);assert state.state=='completed'
        out=tmp_path/'download.mp4';provider.download(state.output,out);assert out.read_bytes()==b'mocked bytes'
        provider.cancel(pid)
        posts=[json.loads(r.content) for r in requests if r.url.path in {'/queue','/interrupt'}]
        assert posts==[{'delete':[pid]},{'prompt_id':pid}]
        with pytest.raises(GenerationError):provider.download({'filename':'../../secret','type':'output'},out)
        assert build_workflow(params,name,pid)[ROLES['latent']]['inputs']['start_image']==[ROLES['image'],0]
    finally:provider.close()


def test_readiness_missing_models_and_authenticated_remote_only():
    with pytest.raises(ValueError):ComfyUIProvider(GenerationSettings(base_url='https://public.example'))
    with pytest.raises(ValueError):ComfyUIProvider(GenerationSettings(base_url='http://public.example',token='secret'))
    info=object_info();info['UNETLoader']['input']['required']['unet_name']=[[]]
    provider=ComfyUIProvider(GenerationSettings(base_url='http://localhost:8188'),transport=httpx.MockTransport(lambda r:httpx.Response(200,json={'system':{'comfyui_version':COMFY_VERSION}} if r.url.path=='/system_stats' else info)))
    with pytest.raises(GenerationError,match='model file'):provider.readiness()
    provider.close()


def test_runpod_adapter_is_read_only_and_redacts_data():
    requests=[]
    def handler(r):requests.append(r);return httpx.Response(200,json={'id':'pod','name':'worker','desiredStatus':'RUNNING','secretEnv':'hidden','costPerHr':.42})
    s=GenerationSettings(pod_id='pod',runpod_key='unit-test-secret')
    data=RunPodInfrastructureProvider(s,httpx.MockTransport(handler)).inspect()
    assert [r.method for r in requests]==['GET'] and 'secretEnv' not in data


def test_director_creates_unsubmitted_generation_proposal(client,gen):
    p=gen['project'];sid=p['timeline']['scenes'][0]['id']
    mock([reply([{'type':'propose_video_generation','scene_id':sid,'motion_prompt':'Ocean waves move naturally.','frames':49}],kind='generation')])
    result=ask(client,p,'Animate scene 1 with moving waves.')
    assert result.status_code==200,result.text
    assert result.json()['generation']['status']=='awaiting_approval'
    assert not gen['provider'].submissions
    assert client.get('/api/projects/'+p['id']).json()['timeline']==p['timeline']


def test_poll_retries_are_bounded_without_repeated_submission(client,gen):
    class Offline(MockGenerationProvider):
        def poll(self,remote_id):raise GenerationError('network unavailable',retryable=True)
    provider=Offline(gen['settings'],gen['fixture']);gen['worker'].provider_factory=lambda s:provider
    j=proposal(client,gen);approve(client,gen,j);gen['worker'].process(j['id'])
    assert current(client,gen,j)['status']=='interrupted' and len(provider.submissions)==1
    with Session() as db:assert db.get(GenerationJob,j['id']).retry_count==3
    url=f"/api/projects/{gen['project']['id']}/generations/{j['id']}/abandon-monitoring"
    assert client.post(url,json={'confirm_provider_cleanup':False}).status_code==422
    abandoned=client.post(url,json={'confirm_provider_cleanup':True}).json()
    assert abandoned['status']=='cancelled' and abandoned['reserved_usd']==.5


def test_running_cancellation_is_targeted_and_does_not_refund_unknown_billing(client,gen):
    j=proposal(client,gen);approve(client,gen,j)
    with Session() as db:
        row=db.get(GenerationJob,j['id']);row.submission_started=True;row.remote_id=row.id;row.status='running';db.commit()
    client.post(f"/api/projects/{gen['project']['id']}/generations/{j['id']}/cancel")
    gen['worker'].process(j['id'])
    assert gen['provider'].cancelled==[j['id']]
    assert current(client,gen,j)['status']=='cancelled'
    assert current(client,gen,j)['reserved_usd']==.5


def test_timeout_expires_and_cancels_remote_work(client,gen):
    j=proposal(client,gen);approve(client,gen,j)
    with Session() as db:
        row=db.get(GenerationJob,j['id']);row.submission_started=True;row.remote_id=row.id;row.status='running';row.deadline_at=(utc()-timedelta(seconds=1)).isoformat();db.commit()
    gen['worker'].process(j['id'])
    assert current(client,gen,j)['status']=='expired' and gen['provider'].cancelled==[j['id']]
