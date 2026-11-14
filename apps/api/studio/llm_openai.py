"""Official OpenAI SDK / Responses adapter. Metadata only; no tools or execution."""
import copy
import math
import os
import openai
from .llm import LLMProvider,LLMSettings,ProviderError


def openai_settings():
    def rate(name):
        raw=os.getenv(name,'')
        value=float(raw) if raw else None
        if value is not None and (not math.isfinite(value) or not 0<value<=10000):
            raise ValueError('Invalid OpenAI per-million token rate configuration')
        return value
    settings=LLMSettings(provider='openai',model=os.getenv('EVANS_OPENAI_MODEL','gpt-6-luna'),
        base_url='https://api.openai.com/v1',api_key=os.getenv('OPENAI_API_KEY',''),allow_remote=True,
        timeout=max(5,min(300,float(os.getenv('EVANS_LLM_TIMEOUT_SECONDS','180')))),
        max_tokens=max(128,min(4096,int(os.getenv('EVANS_LLM_MAX_TOKENS','1600')))),
        input_rate=rate('EVANS_OPENAI_INPUT_USD_PER_MILLION'),output_rate=rate('EVANS_OPENAI_OUTPUT_USD_PER_MILLION'),
        request_budget=float(os.getenv('EVANS_OPENAI_REQUEST_BUDGET_USD','0.05')),
        session_budget=float(os.getenv('EVANS_OPENAI_SESSION_BUDGET_USD','1')),
        budget_session=os.getenv('EVANS_OPENAI_BUDGET_SESSION','openai-initial'))
    if not all(math.isfinite(v) and 0<v<=100 for v in (settings.request_budget,settings.session_budget)):
        raise ValueError('OpenAI budgets must be finite and in USD (0,100]')
    if not settings.model or len(settings.model)>200 or not 1<=len(settings.budget_session)<=100:
        raise ValueError('Invalid OpenAI model or budget session configuration')
    return settings


def responses_schema(schema):
    """Adapt the same operation schema to OpenAI's strict JSON Schema dialect."""
    def walk(value):
        if isinstance(value,list):return [walk(x) for x in value]
        if not isinstance(value,dict):return value
        result={k:walk(v) for k,v in value.items() if k not in {'default','discriminator'}}
        if 'oneOf' in result:result['anyOf']=result.pop('oneOf')
        if 'const' in result:result['enum']=[result.pop('const')]
        if result.get('type')=='object':
            result['additionalProperties']=False
            result['required']=list(result.get('properties',{}))
        return result
    return walk(copy.deepcopy(schema))


class OpenAIProvider(LLMProvider):
    def __init__(self,settings,transport=None):
        super().__init__(settings);self.transport=transport;self.last_usage=None;self.response_id=None

    def client(self):
        # Explicit destination: OPENAI_BASE_URL and HTTP proxy variables cannot redirect credentials.
        return openai.AsyncOpenAI(api_key=self.settings.api_key,base_url='https://api.openai.com/v1',
            max_retries=0,timeout=self.settings.timeout,
            http_client=openai.DefaultAsyncHttpxClient(timeout=self.settings.timeout,follow_redirects=False,
                trust_env=False,transport=self.transport))

    async def test_connection(self):
        try:
            async with self.client() as client:
                model=await client.models.retrieve(self.settings.model)
            return dict(connected=True,model=model.id,inference_tested=False,
                message='API authentication and model metadata access succeeded. No text generation requested; Responses/structured-output capability is not yet inference-tested.')
        except openai.OpenAIError as exc:raise self.error(exc) from exc

    @staticmethod
    def error(exc):
        if isinstance(exc,openai.AuthenticationError):return ProviderError('OpenAI authentication failed. Check OPENAI_API_KEY on the backend.')
        if isinstance(exc,openai.RateLimitError):return ProviderError('OpenAI rate limit or quota exceeded. No automatic retry was made.')
        if isinstance(exc,openai.NotFoundError):return ProviderError('The configured OpenAI model is unavailable to this API project. Configure an accessible model; no fallback was used.')
        if isinstance(exc,(openai.APIConnectionError,openai.APITimeoutError)):return ProviderError('OpenAI connection failed or timed out. Charges may be unknown; no automatic retry was made.')
        return ProviderError('OpenAI rejected the request. Check model availability, structured-output support and backend settings. No automatic retry was made.')

    async def complete(self,messages,schema):
        self.last_usage=None;self.response_id=None
        # Never accept media payloads or URLs through this adapter's message interface.
        if any(not isinstance(m.get('content'),str) or m.get('role') not in {'system','user','assistant'} for m in messages):
            raise ProviderError('OpenAI Director accepts metadata-only text messages')
        try:
            async with self.client() as client:
                response=await client.responses.create(model=self.settings.model,input=messages,
                    text={'format':{'type':'json_schema','name':'director_reply','strict':True,'schema':responses_schema(schema)}},
                    max_output_tokens=self.settings.max_tokens,store=False,tools=[],service_tier='default')
            self.response_id=response.id
            if response.usage:
                self.last_usage=response.usage.model_dump()
            if response.status!='completed':raise ProviderError('OpenAI output was incomplete or failed. No edits were applied; token usage may still be billed.')
            if any(c.type=='refusal' for item in response.output if item.type=='message' for c in item.content):
                raise ProviderError('OpenAI declined this instruction. No edits were applied.')
            if not response.output_text:raise ProviderError('OpenAI returned no editing-plan text. No edits were applied.')
            return response.output_text
        except openai.OpenAIError as exc:raise self.error(exc) from exc
