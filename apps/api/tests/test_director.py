import asyncio
import json
from uuid import uuid4
import httpx
import pytest
from pydantic import ValidationError
from studio.db import Session, Project, Revision, EditingPlan, AIConversation
from studio.director_schema import DirectorReply
from studio.llm import get_provider, MockProvider, LLMSettings, LocalOllamaProvider, OpenAICompatibleProvider, ProviderError
from studio.main import app
from test_editor import upload, image_bytes, audio_bytes, scene, save, wait_job


@pytest.fixture
def story(client, project):
    images=[upload(client,project['id'],f'photo-{i}.png',image_bytes(color)) for i,color in enumerate(['red','green','blue','yellow','purple'])]
    music=upload(client,project['id'],'song.wav',audio_bytes(10))
    timeline={'scenes':[scene(a) for a in images],'audio':[{'id':'music','media_id':music['id'],'duration':10}]}
    assert save(client,project,timeline).status_code==200
    return client.get('/api/projects/'+project['id']).json(), images, music


@pytest.fixture(autouse=True)
def clear_override():
    yield
    app.dependency_overrides.pop(get_provider,None)


def mock(replies):
    provider=MockProvider(replies)
    app.dependency_overrides[get_provider]=lambda:provider
    return provider


def reply(ops=None,kind='plan',message='I propose these changes for your approval.'):
    return {'kind':kind,'message':message,'operations':ops or []}


def ask(client,p,instruction='Make scene 3 last 10 seconds.',**extra):
    return client.post(f"/api/projects/{p['id']}/director/messages",json={'instruction':instruction,'revision':p['revision'],**extra})


def apply(client,p,plan,**extra):
    return client.post(f"/api/projects/{p['id']}/director/plans/{plan['id']}/apply",json={'revision':p['revision'],**extra})


def test_duration_plan_approval_persistence_history(client,story):
    p,images,music=story;target=p['timeline']['scenes'][2]['id']
    provider=mock([reply([{'type':'set_scene_duration','scene_ids':[target],'duration_seconds':10}])])
    proposed=ask(client,p);assert proposed.status_code==200,proposed.text
    plan=proposed.json()['plan']
    assert plan['revision']==p['revision'] and target in plan['affected_ids']
    assert client.get('/api/projects/'+p['id']).json()['timeline']==p['timeline']
    applied=apply(client,p,plan);assert applied.status_code==200,applied.text
    assert [s['duration'] for s in applied.json()['timeline']['scenes']]==[1,1,10,1,1]
    history=client.get(f"/api/projects/{p['id']}/history").json()
    assert history[0]['plan_id']==plan['id'] and history[0]['description'].startswith('AI:')
    assert apply(client,p,plan).status_code==409
    assert len(provider.requests)==1
    context=json.loads(provider.requests[0][1]['content'].split('\n',1)[1])
    assert context['scenes'][2]['id']==target and context['audio'][0]['duration']==10
    assert all('filename' not in a and 'url' not in a for a in context['media'])
    assert 'C:\\' not in json.dumps(context)
    # Undo/redo use the original revisioned save boundary; AI history remains.
    assert save(client,p,p['timeline'],applied.json()['revision']).status_code==200
    assert save(client,p,applied.json()['timeline'],applied.json()['revision']+1).status_code==200


def test_multi_turn_reference_context_and_selected_scene(client,story):
    p,*_=story;target=p['timeline']['scenes'][1]['id']
    provider=mock([reply(kind='clarification',message='How long should scene 2 be?'),reply([{'type':'set_scene_duration','scene_ids':[target],'duration_seconds':12}])])
    first=ask(client,p,'Make scene 2 longer.',selected_scene_id=target)
    assert first.json()['kind']=='clarification' and first.json()['plan'] is None
    second=ask(client,p,'12 seconds.');assert second.json()['plan']['operations'][0]['scene_ids']==[target]
    contents=[m['content'] for m in provider.requests[1]]
    assert 'Make scene 2 longer.' in contents and 'How long should scene 2 be?' in contents
    assert '12 seconds.'==contents[-1]


def test_multi_operation_is_one_revision_and_reject_is_nonmutating(client,story):
    p,*_=story;ids=[s['id'] for s in p['timeline']['scenes']]
    ops=[{'type':'set_scene_duration','scene_ids':ids,'duration_seconds':5},{'type':'set_smart_motion','scene_ids':ids,'effect':'zoom_in'}]
    mock([reply(ops),reply(ops)])
    first=ask(client,p,'Make all scenes five seconds long and apply gentle zoom effects.').json()['plan']
    assert client.post(f"/api/projects/{p['id']}/director/plans/{first['id']}/reject").status_code==200
    assert client.get('/api/projects/'+p['id']).json()['revision']==p['revision']
    assert apply(client,p,first).status_code==409
    second=ask(client,p,'Make all scenes five seconds long and apply gentle zoom effects.').json()['plan']
    updated=apply(client,p,second).json()
    assert updated['revision']==p['revision']+1
    assert all(s['duration']==5 and s['animation']=='zoom_in' for s in updated['timeline']['scenes'])


@pytest.mark.parametrize('bad',[
    {'type':'shell','command':'whoami'},
    {'type':'set_scene_duration','scene_ids':['unknown'],'duration_seconds':5},
    {'type':'set_scene_duration','scene_ids':['target'],'duration_seconds':-1},
    {'type':'set_transition','scene_ids':['target'],'transition':'crossfade'},
    {'type':'replace_source','scene_id':'target','media_id':'foreign'},
    {'type':'set_smart_motion','scene_ids':['target'],'effect':'waves_moving'},
])
def test_invalid_operations_and_atomic_rollback(client,story,bad):
    p,*_=story;target=p['timeline']['scenes'][0]['id']
    bad=json.loads(json.dumps(bad).replace('target',target))
    mock([reply([{'type':'set_scene_duration','scene_ids':[target],'duration_seconds':8},bad])])
    response=ask(client,p,'Do these two edits.')
    assert response.status_code in {422,502},response.text
    current=client.get('/api/projects/'+p['id']).json()
    assert current['timeline']==p['timeline'] and current['revision']==p['revision']
    assert not client.get(f"/api/projects/{p['id']}/director").json()['plans']


def test_stale_plan_and_destructive_confirmation(client,story):
    p,*_=story;target=p['timeline']['scenes'][0]['id']
    mock([reply([{'type':'delete_scenes','scene_ids':[target]}])])
    plan=ask(client,p,'Remove scene 1.').json()['plan'];assert plan['destructive']
    assert apply(client,p,plan).status_code==422
    assert save(client,p,p['timeline'],p['revision']).status_code==200
    assert apply(client,p,plan,confirm_destructive=True).status_code==409
    saved=client.get(f"/api/projects/{p['id']}/director").json()
    assert saved['plans'][0]['status']=='stale'


def test_project_ownership_and_selected_reference(client,story,project):
    p,*_=story;target=p['timeline']['scenes'][0]['id']
    other=client.post('/api/projects',json={'name':'Another project'}).json()
    mock([reply([{'type':'delete_scenes','scene_ids':[target]}])])
    assert ask(client,p,selected_scene_id='foreign-scene').status_code==422
    plan=ask(client,p).json()['plan']
    assert apply(client,other,plan,confirm_destructive=True).status_code==404
    assert apply(client,p,plan,confirm_destructive=True).status_code==200


@pytest.mark.parametrize('raw',['not json','{"kind":"plan","message":"oops","operations":[]}',json.dumps({'kind':'plan','message':'wrong','operations':[],'python':'malicious'}),'[]'])
def test_malformed_model_responses_are_not_executed(client,story,raw):
    p,*_=story;mock([raw])
    assert ask(client,p).status_code==502
    assert client.get('/api/projects/'+p['id']).json()['timeline']==p['timeline']


def test_missing_config_and_remote_approval(client,story):
    p,*_=story
    app.dependency_overrides[get_provider]=lambda:None
    assert not client.get('/api/director/status').json()['configured']
    assert ask(client,p).status_code==503
    provider=MockProvider([]);provider.settings.base_url='https://api.example.invalid/v1'
    app.dependency_overrides[get_provider]=lambda:provider
    assert ask(client,p,allow_remote=True).status_code==403
    provider.settings.allow_remote=True
    assert ask(client,p).status_code==403
    assert not provider.requests


def test_match_music_and_natural_undo_do_not_erase_manual_edits(client,story):
    p,*_=story
    mock([reply([{'type':'match_music_duration'}]),reply([{'type':'undo_last_ai_edit'}]),reply([{'type':'undo_last_ai_edit'}])])
    plan=ask(client,p,'Make the video end when the music ends.').json()['plan']
    updated=apply(client,p,plan).json()
    assert sum(s['duration'] for s in updated['timeline']['scenes'])==10
    undo=ask(client,updated,'Undo the last AI edit.').json()['plan']
    restored=apply(client,updated,undo,confirm_destructive=True).json()
    assert restored['timeline']==p['timeline']
    manual=restored['timeline'];manual['scenes'][0]['duration']=3
    assert save(client,restored,manual,restored['revision']).status_code==200
    current=client.get('/api/projects/'+p['id']).json()
    assert ask(client,current,'Undo the last AI edit.').status_code==422


def test_unsupported_reply_has_no_plan(client,story):
    p,*_=story;mock([reply(kind='unsupported',message='Real object animation requires Phase 3. Beat synchronization requires Phase 4.')])
    answer=ask(client,p,'Make trees sway and match the beat.').json()
    assert answer['kind']=='unsupported' and answer['plan'] is None


def test_ollama_and_compatible_http_adapters(monkeypatch):
    original=httpx.AsyncClient;requests=[]
    payload=reply([{'type':'match_music_duration'}])
    def handler(request):
        requests.append(request)
        if request.url.path=='/api/chat':return httpx.Response(200,json={'message':{'content':json.dumps(payload)},'done':True})
        return httpx.Response(200,json={'choices':[{'message':{'content':json.dumps(payload)}}]})
    monkeypatch.setattr(httpx,'AsyncClient',lambda **kw:original(transport=httpx.MockTransport(handler),**kw))
    for provider in [LocalOllamaProvider(LLMSettings(provider='ollama',model='local',base_url='http://127.0.0.1:11434')),OpenAICompatibleProvider(LLMSettings(provider='compatible',model='custom',base_url='https://example.invalid/v1',api_key='test-secret'))]:
        result=asyncio.run(provider.complete([{'role':'user','content':'test'}],DirectorReply.model_json_schema()))
        assert DirectorReply.model_validate_json(result).kind=='plan'
    assert requests[0].url.path=='/api/chat' and json.loads(requests[0].content)['stream'] is False
    assert requests[1].url.path=='/v1/chat/completions'
    assert requests[1].headers['authorization']=='Bearer test-secret'


def test_provider_errors_do_not_expose_credentials(monkeypatch):
    original=httpx.AsyncClient
    def handler(request):return httpx.Response(401,text='secret=never-expose-this')
    monkeypatch.setattr(httpx,'AsyncClient',lambda **kw:original(transport=httpx.MockTransport(handler),**kw))
    provider=OpenAICompatibleProvider(LLMSettings(model='test',base_url='https://example.invalid',api_key='secret'))
    with pytest.raises(ProviderError) as error:asyncio.run(provider.complete([],{}))
    assert 'never-expose' not in str(error.value) and '401' in str(error.value)


def test_remaining_supported_operations_share_timeline_contract(client,story):
    p,images,music=story;ids=[s['id'] for s in p['timeline']['scenes']]
    mock([reply([
        {'type':'reorder_scenes','scene_ids':list(reversed(ids))},
        {'type':'set_transition','scene_ids':ids,'transition':'fade','duration_seconds':.2},
        {'type':'set_scene_properties','scene_ids':[ids[0]],'transform':{'fit':'cover','zoom':1.1}},
        {'type':'duplicate_scenes','scene_ids':[ids[1]]},
        {'type':'replace_source','scene_id':ids[0],'media_id':images[4]['id']},
        {'type':'set_audio_settings','clip_id':'music','settings':{'volume':.5,'fade_in':1,'fade_out':1}},
        {'type':'add_scene','media_id':images[2]['id'],'duration_seconds':2},
        {'type':'add_audio','media_id':music['id']},
    ])])
    proposed=ask(client,p,'Apply this detailed edit plan.');assert proposed.status_code==200,proposed.text
    updated=apply(client,p,proposed.json()['plan'],confirm_destructive=True).json()
    t=updated['timeline'];assert len(t['scenes'])==7 and len(t['audio'])==2
    assert t['scenes'][0]['id']==ids[-1] and t['audio'][0]['volume']==.5
    assert next(s for s in t['scenes'] if s['id']==ids[0])['transform']['fit']=='cover'


def test_apply_revalidates_sources_and_rolls_back(client,story):
    p,images,music=story
    mock([reply([{'type':'set_audio_settings','clip_id':'music','settings':{'volume':.6}}])])
    plan=ask(client,p,'Lower the music.').json()['plan']
    from studio.db import MediaAsset
    with Session() as db:
        asset=db.get(MediaAsset,music['id']);asset.duration=.1;db.commit()
    response=apply(client,p,plan)
    assert response.status_code==422
    assert client.get('/api/projects/'+p['id']).json()['timeline']==p['timeline']
    assert client.get(f"/api/projects/{p['id']}/director").json()['plans'][0]['status']=='pending'


def test_timeline_change_while_model_is_planning_is_rejected(client,story):
    p,*_=story;target=p['timeline']['scenes'][0]['id']
    from studio.timeline_service import write_timeline
    from studio.schema import Timeline
    class ConcurrentProvider(MockProvider):
        async def complete(self,messages,schema):
            with Session() as db:
                write_timeline(db,p['id'],p['revision'],Timeline.model_validate(p['timeline']))
                db.commit()
            return json.dumps(reply([{'type':'set_scene_duration','scene_ids':[target],'duration_seconds':10}]))
    provider=ConcurrentProvider([])
    app.dependency_overrides[get_provider]=lambda:provider
    assert ask(client,p).status_code==409
    current=client.get('/api/projects/'+p['id']).json()
    assert current['timeline']==p['timeline'] and current['revision']==p['revision']+1
    assert client.get(f"/api/projects/{p['id']}/director").json()['plans']==[]


def test_model_numbers_are_strict_and_discriminators_are_first():
    with pytest.raises(ValidationError):
        DirectorReply.model_validate(reply([{'type':'set_scene_duration','scene_ids':['a'],'duration_seconds':True}]))
    definitions=DirectorReply.model_json_schema()['$defs']
    assert list(definitions['SetDuration']['properties'])[0]=='type'


def test_undo_redo_history_provenance_is_persisted_and_validated(client,story):
    p,*_=story;target=p['timeline']['scenes'][0]['id']
    mock([reply([{'type':'set_scene_duration','scene_ids':[target],'duration_seconds':10}])])
    plan=ask(client,p).json()['plan'];updated=apply(client,p,plan).json()
    for description,timeline in [('Undo AI plan',p['timeline']),('Redo AI plan',updated['timeline'])]:
        r=client.put(f"/api/projects/{p['id']}/timeline",json={'revision':updated['revision'],'timeline':timeline,'description':description,'plan_id':plan['id']})
        assert r.status_code==200,r.text
        updated=r.json()
    history=client.get(f"/api/projects/{p['id']}/history").json()
    assert history[0]['plan_id']==plan['id'] and history[0]['description']=='Redo AI plan'
    modified=json.loads(json.dumps(updated['timeline']));modified['scenes'][0]['duration']=20
    assert client.put(f"/api/projects/{p['id']}/timeline",json={'revision':updated['revision'],'timeline':modified,'plan_id':plan['id']}).status_code==422
