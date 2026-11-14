"""Provider-independent structured generation. Never executes model tools/code."""
import asyncio
import json
import os
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from urllib.parse import urlsplit
from typing import Literal
from fastapi import Query,HTTPException
import httpx


class ProviderError(Exception):
    pass


@dataclass
class LLMSettings:
    provider: str = 'none'
    model: str = ''
    base_url: str = ''
    api_key: str = field(default='', repr=False)
    allow_remote: bool = False
    timeout: float = 180
    max_tokens: int = 1600
    input_rate: float | None = None
    output_rate: float | None = None
    request_budget: float = .05
    session_budget: float = 1
    budget_session: str = 'openai-initial'

    @classmethod
    def from_env(cls):
        return cls(
            provider=os.getenv('EVANS_LLM_PROVIDER', 'none'), model=os.getenv('EVANS_LLM_MODEL', ''),
            base_url=os.getenv('EVANS_LLM_BASE_URL', ''), api_key=os.getenv('EVANS_LLM_API_KEY', ''),
            allow_remote=os.getenv('EVANS_LLM_ALLOW_REMOTE', '').lower() == 'true',
            timeout=max(5, min(300, float(os.getenv('EVANS_LLM_TIMEOUT_SECONDS', '180')))),
            max_tokens=max(128, min(4096, int(os.getenv('EVANS_LLM_MAX_TOKENS', '1600')))),
        )


def is_loopback(url):
    parsed = urlsplit(url)
    return parsed.hostname in {'localhost', '127.0.0.1', '::1'}


class LLMProvider(ABC):
    def __init__(self, settings): self.settings = settings

    @property
    def remote(self): return not is_loopback(self.settings.base_url)

    @abstractmethod
    async def complete(self, messages: list[dict], schema: dict) -> str: ...

    async def test_connection(self):
        raise ProviderError('Connection testing is not supported by this provider')


class HTTPProvider(LLMProvider):
    async def post(self, path, body):
        url = self.settings.base_url.rstrip('/') + path
        parsed = urlsplit(url)
        if parsed.scheme not in {'http', 'https'} or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ProviderError('Invalid provider URL; use an HTTP(S) base URL without credentials, query or fragment')
        if not is_loopback(url) and parsed.scheme != 'https':
            raise ProviderError('Remote providers require HTTPS')
        headers = {'Authorization': 'Bearer ' + self.settings.api_key} if self.settings.api_key else {}
        try:
            # No retries or redirects: one approved request must not become several paid calls.
            async with httpx.AsyncClient(timeout=self.settings.timeout, follow_redirects=False, trust_env=False) as client:
                async with client.stream('POST', url, json=body, headers=headers) as response:
                    if response.status_code != 200:
                        raise ProviderError(f'Model endpoint returned HTTP {response.status_code}; check server configuration')
                    content = bytearray()
                    async for chunk in response.aiter_bytes():
                        content.extend(chunk)
                        if len(content) > 128_000: raise ProviderError('Model response exceeds the size limit')
                    parsed = json.loads(content)
                    if not isinstance(parsed, dict): raise ProviderError('Model endpoint returned an invalid response object')
                    return parsed
        except (httpx.HTTPError, asyncio.TimeoutError) as exc:
            # Provider bodies and exception strings may contain secrets. Never expose them.
            raise ProviderError('Model request timed out or could not connect. Check the model service and retry.') from exc
        except (ValueError, KeyError, TypeError) as exc:
            raise ProviderError('Model endpoint returned malformed JSON') from exc


class LocalOllamaProvider(HTTPProvider):
    async def test_connection(self):
        if not is_loopback(self.settings.base_url):raise ProviderError('Ollama must use loopback')
        try:
            async with httpx.AsyncClient(timeout=15,follow_redirects=False,trust_env=False) as client:
                r=await client.get(self.settings.base_url.rstrip('/')+'/api/tags')
                r.raise_for_status()
                models=r.json().get('models',[])
                if self.settings.model not in {m.get('name') for m in models}|{m.get('model') for m in models}:
                    raise ProviderError('The configured Ollama model is not installed. No download was started.')
            return dict(connected=True,model=self.settings.model,inference_tested=False,message='Ollama responds and the model is installed. No inference requested.')
        except (httpx.HTTPError,ValueError,TypeError) as exc:raise ProviderError('Could not read Ollama models. Check the local service.') from exc
    async def complete(self, messages, schema):
        if not is_loopback(self.settings.base_url): raise ProviderError('Ollama provider is restricted to loopback; remote services must use the compatible provider with approval')
        data = await self.post('/api/chat', {
            'model': self.settings.model, 'messages': messages, 'stream': False,
            'format': schema, 'keep_alive': '2m',
            'options': {'temperature': 0, 'num_predict': self.settings.max_tokens, 'num_ctx': 8192, 'num_gpu': 0, 'num_thread': 4},
        })
        try:
            if data.get('done_reason') == 'length': raise ProviderError('Model output was truncated; simplify the request or raise the configured token limit')
            return data['message']['content']
        except (KeyError, TypeError) as exc: raise ProviderError('Ollama response has no assistant content') from exc


class OpenAICompatibleProvider(HTTPProvider):
    async def complete(self, messages, schema):
        messages = [dict(m) for m in messages]
        if not messages: messages = [{'role':'system','content':'Return a JSON object.'}]
        messages[0]['content'] += '\nResponse JSON schema:\n' + json.dumps(schema,separators=(',',':'))
        data = await self.post('/chat/completions', {
            'model': self.settings.model, 'messages': messages, 'temperature': 0,
            'max_tokens': self.settings.max_tokens, 'stream': False,
            'response_format': {'type': 'json_object'},
        })
        try:
            if data['choices'][0].get('finish_reason') == 'length': raise ProviderError('Model output was truncated; simplify the request')
            return data['choices'][0]['message']['content']
        except (KeyError, IndexError, TypeError) as exc: raise ProviderError('Compatible response has no assistant content') from exc


class MockProvider(LLMProvider):
    """Dependency-injected test fixture; never selectable from runtime configuration."""
    def __init__(self, replies):
        super().__init__(LLMSettings(provider='mock', model='deterministic test', base_url='http://127.0.0.1'))
        self.replies = iter(replies)
        self.requests = []

    async def complete(self, messages, schema):
        self.requests.append(messages)
        reply = next(self.replies)
        return reply if isinstance(reply, str) else json.dumps(reply)


def get_provider(provider_name: Literal['openai','ollama','compatible'] | None = Query(default=None,alias='provider')):
    # Also callable outside FastAPI without interpreting Query's default as a selection.
    if not isinstance(provider_name,str):provider_name=None
    settings = LLMSettings.from_env()
    if provider_name=='openai' or (provider_name is None and settings.provider=='openai'):
        from .llm_openai import OpenAIProvider,openai_settings
        try:configured=openai_settings()
        except ValueError as exc:raise HTTPException(503,'Invalid OpenAI backend model, rate or budget configuration') from exc
        return OpenAIProvider(configured) if configured.api_key else None
    if provider_name=='ollama':
        is_default=settings.provider=='ollama'
        settings.provider='ollama'
        settings.model=os.getenv('EVANS_OLLAMA_MODEL') or (settings.model if is_default else '') or 'llama3.2:3b'
        settings.base_url=os.getenv('EVANS_OLLAMA_BASE_URL') or (settings.base_url if is_default else '') or 'http://127.0.0.1:11434'
        settings.api_key='';settings.allow_remote=False
    elif provider_name=='compatible' and settings.provider!='compatible':return None
    if settings.provider == 'none' or not settings.model: return None
    if settings.provider == 'ollama':
        settings.base_url = settings.base_url or 'http://127.0.0.1:11434'
        return LocalOllamaProvider(settings)
    if settings.provider == 'compatible' and settings.base_url:
        return OpenAICompatibleProvider(settings)
    return None
