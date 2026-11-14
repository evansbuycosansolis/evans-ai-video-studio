"""Official SDK requests intercepted locally. Never invokes OpenAI or GPU services."""
import asyncio
import json
from uuid import uuid4
import httpx2
import pytest
from studio.main import app
from studio.llm import get_provider,LocalOllamaProvider,ProviderError
from studio.llm_openai import OpenAIProvider,openai_settings,responses_schema
from studio.director_schema import DirectorReply
from studio.db import Session,DirectorUsage,DirectorBudget
from test_director import story,clear_override,reply,apply


def response(payload,status='completed',usage=True):
    return dict(id='resp_test',object='response',created_at=1,model='gpt-6-luna',status=status,
        output=[{'id':'msg_test','type':'message','role':'assistant','status':'completed','content':[{'type':'output_text','text':json.dumps(payload),'annotations':[]}]}],
        usage={'input_tokens':120,'input_tokens_details':{'cached_tokens':20},'output_tokens':40,'output_tokens_details':{'reasoning_tokens':10},'total_tokens':160} if usage else None)


@pytest.fixture
def cloud(monkeypatch):
    monkeypatch.setenv('OPENAI_API_KEY','unit-test-backend-secret')
    monkeypatch.setenv('EVANS_OPENAI_INPUT_USD_PER_MILLION','0.10')
    monkeypatch.setenv('EVANS_OPENAI_OUTPUT_USD_PER_MILLION','0.50')
    monkeypatch.setenv('EVANS_OPENAI_BUDGET_SESSION',str(uuid4()))
    settings=openai_settings();requests=[]
    def factory(payload=None,status=200):
        def handler(request):
            requests.append(request)
            if request.url.path.startswith('/v1/models/'):
                return httpx2.Response(status,json={'id':settings.model,'object':'model','created':1,'owned_by':'openai'})
            return httpx2.Response(status,json=response(payload or reply(kind='clarification',message='Which scene?')))
        return OpenAIProvider(settings,transport=httpx2.MockTransport(handler))
    return settings,requests,factory


def ask_cloud(client,p,**extra):
    return client.post(f"/api/projects/{p['id']}/director/messages?provider=openai",json={
        'instruction':'Make scene 1 last 2 seconds.','revision':p['revision'],'allow_remote':True,
        'max_cost_usd':.05,'request_id':str(uuid4()),**extra})


def test_sdk_responses_contract_reuses_schema_and_records_usage(cloud):
    settings,requests,factory=cloud;provider=factory()
    result=asyncio.run(provider.complete([{'role':'user','content':'test metadata'}],DirectorReply.model_json_schema()))
    assert DirectorReply.model_validate_json(result).kind=='clarification'
    request=requests[0];body=json.loads(request.content)
    assert request.url.host=='api.openai.com' and request.url.path=='/v1/responses'
    assert request.headers['authorization']=='Bearer unit-test-backend-secret'
    assert body['model']=='gpt-6-luna' and body['store'] is False and body['tools']==[]
    assert body['max_output_tokens']==1600 and body['service_tier']=='default'
    assert body['text']['format']['strict'] is True
    serialized=json.dumps(body['text']['format']['schema'])
    assert 'oneOf' not in serialized and 'discriminator' not in serialized and 'default' not in serialized
    assert provider.last_usage['input_tokens']==120 and provider.response_id=='resp_test'


def test_strict_schema_keeps_every_operation_and_is_not_mutating_original():
    original=DirectorReply.model_json_schema();before=json.dumps(original)
    converted=responses_schema(original)
    assert set(converted['$defs'])==set(original['$defs'])
    assert json.dumps(original)==before
    def check(value):
        if isinstance(value,list):
            for v in value:check(v)
        if isinstance(value,dict):
            if value.get('type')=='object':
                assert value['additionalProperties'] is False
                assert set(value['required'])==set(value.get('properties',{}))
            for v in value.values():check(v)
    check(converted)


def test_cloud_plan_needs_apply_and_preserves_existing_undo_history(client,story,cloud):
    p,*_=story;settings,requests,factory=cloud
    provider=factory(reply([{'type':'set_scene_duration','scene_ids':[p['timeline']['scenes'][0]['id']],'duration_seconds':2}]))
    app.dependency_overrides[get_provider]=lambda:provider
    result=ask_cloud(client,p);assert result.status_code==200,result.text
    plan=result.json()['plan'];assert plan['provider']=='openai'
    assert client.get('/api/projects/'+p['id']).json()['timeline']==p['timeline']
    payload=json.loads(requests[0].content)
    context=payload['input'][1]['content']
    assert 'scenes' in context and 'media' in context and 'audio' in context
    assert '/assets/' not in json.dumps(payload['input']) and 'C:\\' not in json.dumps(payload['input'])
    updated=apply(client,p,plan);assert updated.status_code==200
    assert updated.json()['timeline']['scenes'][0]['duration']==2
    assert updated.json()['timeline']['audio']==p['timeline']['audio']
    from test_editor import save
    assert save(client,p,p['timeline'],updated.json()['revision']).status_code==200
    assert save(client,p,updated.json()['timeline'],updated.json()['revision']+1).status_code==200
    spend=client.get('/api/director/status?provider=openai').json()['spend']
    assert spend['accounted_usd']<.05 and spend['requests'][0]['tokens']['output_tokens']==40
    assert 'unit-test-backend-secret' not in json.dumps(spend)


def test_consent_unknown_price_caps_and_duplicates_prevent_requests(client,story,cloud):
    p,*_=story;settings,requests,factory=cloud;provider=factory()
    app.dependency_overrides[get_provider]=lambda:provider
    assert ask_cloud(client,p,allow_remote=False).status_code==403
    assert ask_cloud(client,p,max_cost_usd=None).status_code==422
    assert ask_cloud(client,p,max_cost_usd=.000001).status_code==422
    assert ask_cloud(client,p,max_cost_usd=.06).status_code==422
    settings.input_rate=None
    assert ask_cloud(client,p).status_code==422
    assert requests==[]
    settings.input_rate=.10
    rid=str(uuid4());assert ask_cloud(client,p,request_id=rid).status_code==200
    assert ask_cloud(client,p,request_id=rid).status_code==409
    assert len(requests)==1


def test_connection_check_only_reads_model_metadata(client,cloud):
    settings,requests,factory=cloud
    app.dependency_overrides[get_provider]=lambda:factory()
    result=client.post('/api/director/test-connection?provider=openai')
    assert result.status_code==200 and not result.json()['inference_tested']
    assert [(r.method,r.url.path) for r in requests]==[('GET','/v1/models/gpt-6-luna')]
    assert client.get('/api/director/status?provider=openai').json()['spend']['accounted_usd']==0


@pytest.mark.parametrize('status',[401,404,429,500])
def test_sdk_error_redaction_no_retries_and_unknown_cost_reservation(client,story,cloud,status):
    p,*_=story;settings,requests,factory=cloud
    app.dependency_overrides[get_provider]=lambda:factory(status=status)
    result=ask_cloud(client,p)
    assert result.status_code==502 and 'unit-test-backend-secret' not in result.text
    assert len(requests)==1
    spend=client.get('/api/director/status?provider=openai').json()['spend']
    assert spend['accounted_usd']==.05 and spend['requests'][0]['status']=='unknown_cost'
    assert client.get('/api/projects/'+p['id']).json()['timeline']==p['timeline']


def test_failed_or_invalid_output_still_accounts_reported_tokens(client,story,cloud):
    p,*_=story;settings,requests,factory=cloud
    provider=factory({'kind':'plan','message':'bad','operations':[{'type':'shell','command':'run'}]})
    app.dependency_overrides[get_provider]=lambda:provider
    result=ask_cloud(client,p);assert result.status_code==502
    spend=client.get('/api/director/status?provider=openai').json()['spend']
    assert spend['requests'][0]['status']=='usage_reported'
    assert client.get('/api/projects/'+p['id']).json()['revision']==p['revision']


def test_persistent_session_cap_blocks_subsequent_call(client,story,cloud):
    p,*_=story;settings,requests,factory=cloud;settings.session_budget=.05
    app.dependency_overrides[get_provider]=lambda:factory(status=500)
    assert ask_cloud(client,p).status_code==502
    assert ask_cloud(client,p).status_code==422
    assert len(requests)==1
    assert client.get('/api/director/status?provider=openai').json()['spend']['available_usd']==0


def test_provider_selection_preserves_ollama_and_does_not_leak_key(client,monkeypatch):
    monkeypatch.setenv('OPENAI_API_KEY','unit-test-backend-secret')
    monkeypatch.setenv('EVANS_LLM_PROVIDER','none')
    assert isinstance(get_provider('ollama'),LocalOllamaProvider)
    assert isinstance(get_provider('openai'),OpenAIProvider)
    assert get_provider('openai').settings.model=='gpt-6-luna'
    data=client.get('/api/director/status?provider=openai')
    assert data.status_code==200 and data.json()['configured']
    assert 'unit-test-backend-secret' not in data.text
    monkeypatch.delenv('OPENAI_API_KEY')
    assert not client.get('/api/director/status?provider=openai').json()['configured']


def test_configured_model_is_used_without_fallback(cloud):
    settings,requests,factory=cloud;settings.model='custom-approved-model'
    asyncio.run(factory().complete([{'role':'user','content':'metadata'}],DirectorReply.model_json_schema()))
    assert json.loads(requests[0].content)['model']=='custom-approved-model'


def test_openai_stale_plan_is_rejected_without_more_api_requests(client,story,cloud):
    from test_editor import save
    p,*_=story;settings,requests,factory=cloud
    app.dependency_overrides[get_provider]=lambda:factory(reply([{'type':'set_scene_duration','scene_ids':[p['timeline']['scenes'][0]['id']],'duration_seconds':2}]))
    plan=ask_cloud(client,p).json()['plan']
    p['timeline']['scenes'][0]['duration']=3
    assert save(client,p,p['timeline'],p['revision']).status_code==200
    assert apply(client,p,plan).status_code==409
    assert len(requests)==1
    assert client.get('/api/projects/'+p['id']).json()['timeline']['scenes'][0]['duration']==3


def test_connection_timeout_does_not_retry_or_release_unknown_cost(client,story,cloud):
    p,*_=story;settings,requests,factory=cloud
    attempts=[]
    def broken(request):
        attempts.append(request)
        raise httpx2.ReadTimeout('private endpoint detail')
    provider=OpenAIProvider(settings,transport=httpx2.MockTransport(broken))
    app.dependency_overrides[get_provider]=lambda:provider
    result=ask_cloud(client,p)
    assert result.status_code==502 and 'private endpoint detail' not in result.text
    assert len(attempts)==1
    spend=client.get('/api/director/status?provider=openai').json()['spend']
    assert spend['accounted_usd']==.05


def test_openai_generation_reply_remains_unsubmitted_gpu_proposal(client,story,cloud):
    from studio.db import GenerationJob
    from sqlalchemy import select
    p,*_=story;settings,requests,factory=cloud
    app.dependency_overrides[get_provider]=lambda:factory(reply([{'type':'propose_video_generation','scene_id':p['timeline']['scenes'][0]['id'],'motion_prompt':'Waves roll naturally.','resolution':'640x352','frames':49}],kind='generation'))
    result=ask_cloud(client,p);assert result.status_code==200,result.text
    job=result.json()['generation']
    assert job['status']=='awaiting_approval' and job['remote_id'] is None
    with Session() as db:assert not db.get(GenerationJob,job['id']).submission_started
    assert client.get('/api/projects/'+p['id']).json()['timeline']==p['timeline']


def test_openai_request_without_client_id_gets_server_id(client,story,cloud):
    p,*_=story;settings,requests,factory=cloud
    app.dependency_overrides[get_provider]=lambda:factory()
    result=ask_cloud(client,p,request_id=None)
    assert result.status_code==200,result.text
    assert len(requests)==1


@pytest.mark.parametrize('kind',['incomplete','refusal'])
def test_incomplete_or_refused_response_never_creates_a_plan(client,story,cloud,kind):
    p,*_=story;settings,requests,factory=cloud
    def handler(request):
        requests.append(request)
        data=response(reply(kind='clarification'),status='incomplete' if kind=='incomplete' else 'completed')
        if kind=='refusal':data['output'][0]['content']=[{'type':'refusal','refusal':'private refusal detail'}]
        return httpx2.Response(200,json=data)
    app.dependency_overrides[get_provider]=lambda:OpenAIProvider(settings,transport=httpx2.MockTransport(handler))
    result=ask_cloud(client,p)
    assert result.status_code==502 and 'private refusal detail' not in result.text
    assert client.get('/api/projects/'+p['id']).json()['revision']==p['revision']
    assert client.get('/api/director/status?provider=openai').json()['spend']['requests'][0]['tokens']['output_tokens']==40
