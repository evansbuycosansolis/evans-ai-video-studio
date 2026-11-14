"""Explicit isolated browser harness: official SDK with local mock HTTP transport.

Includes the existing synthetic generation harness; never uses personal data, real
OpenAI credentials, Ollama inference, or GPU endpoints. Not runtime configuration.
"""
import json
import os
import sys
import httpx2
from fastapi import Query
import test_generation_server as harness
from studio.llm import get_provider,LLMSettings,MockProvider
from studio.llm_openai import OpenAIProvider


def response(request):
    if request.url.path.startswith('/v1/models/'):
        return httpx2.Response(200,json={'id':'gpt-6-luna','object':'model','created':1,'owned_by':'test-only'})
    payload=json.loads(request.content)
    context=json.loads(payload['input'][1]['content'].split('\n',1)[1])
    sid=context['scenes'][0]['id']
    result={'kind':'plan','message':'TEST ONLY: synthetic SDK response; no real GPT request.',
        'operations':[{'type':'set_scene_duration','scene_ids':[sid],'duration_seconds':2}]}
    return httpx2.Response(200,json={'id':'resp_fixture','object':'response','created_at':1,'model':'gpt-6-luna','status':'completed',
        'output':[{'id':'msg_fixture','type':'message','role':'assistant','status':'completed','content':[{'type':'output_text','text':json.dumps(result),'annotations':[]}]}],
        'usage':{'input_tokens':120,'input_tokens_details':{'cached_tokens':0},'output_tokens':40,'output_tokens_details':{'reasoning_tokens':0},'total_tokens':160}})


def select_provider(provider_name: str | None=Query(default=None,alias='provider')):
    if provider_name=='openai':
        settings=LLMSettings(provider='openai',model='gpt-6-luna',base_url='https://api.openai.com/v1',
            api_key='explicit-test-only-key',allow_remote=True,input_rate=.10,output_rate=.50,budget_session='isolated-sdk-browser')
        return OpenAIProvider(settings,transport=httpx2.MockTransport(response))
    if provider_name=='ollama':
        provider=MockProvider([])
        provider.settings=LLMSettings(provider='ollama',model='test-only local fixture',base_url='http://127.0.0.1:11434')
        return provider
    return None


harness.app.dependency_overrides[get_provider]=select_provider

class FixtureOrigin:
    """Map only the isolated frontend's exact origin into the existing local guard.

    Production Origin/Host protections remain untouched.
    """
    def __init__(self,app):self.app=app
    async def __call__(self,scope,receive,send):
        if scope['type']=='http':
            scope={**scope,'headers':[(key,b'http://127.0.0.1:3000' if key==b'origin' and value==b'http://127.0.0.1:3001' else value) for key,value in scope['headers']]}
        await self.app(scope,receive,send)

harness.app.add_middleware(FixtureOrigin)
if __name__=='__main__':
    import uvicorn
    print('ISOLATED SDK TEST SERVER: no OpenAI or GPU network requests. Data: '+str(harness.temporary),flush=True)
    uvicorn.run(harness.app,host='127.0.0.1',port=int(os.getenv('EVANS_TEST_API_PORT','8765')))
