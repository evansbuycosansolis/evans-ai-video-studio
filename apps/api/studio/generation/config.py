import hashlib
import json
import os
from dataclasses import dataclass, field
from urllib.parse import urlsplit


@dataclass
class GenerationSettings:
    provider: str = 'none'
    base_url: str = ''
    token: str = field(default='', repr=False)
    infrastructure: str = 'external'
    pod_id: str = ''
    runpod_key: str = field(default='', repr=False)
    hourly_rate: float | None = None
    estimate_seconds: int | None = None
    per_job_budget: float = 1
    session_budget: float = 2
    timeout_seconds: int = 1800
    max_output_mb: int = 500
    poll_seconds: float = 3
    max_retries: int = 3
    comfy_profile: str = 'comfy-0.3.59'

    @classmethod
    def from_env(cls):
        def number(key, cast, default):
            value=os.getenv(key)
            return cast(value) if value else default
        result=cls(provider=os.getenv('EVANS_VIDEO_PROVIDER','none'),base_url=os.getenv('EVANS_COMFY_URL',''),
            token=os.getenv('EVANS_COMFY_TOKEN',''), infrastructure=os.getenv('EVANS_GPU_INFRASTRUCTURE','external'),
            pod_id=os.getenv('EVANS_RUNPOD_POD_ID',''),runpod_key=os.getenv('EVANS_RUNPOD_API_KEY',''),
            hourly_rate=number('EVANS_GPU_HOURLY_USD',float,None),estimate_seconds=number('EVANS_GENERATION_ESTIMATE_SECONDS',int,None),
            per_job_budget=number('EVANS_GENERATION_JOB_BUDGET_USD',float,1),session_budget=number('EVANS_GENERATION_SESSION_BUDGET_USD',float,2),
            timeout_seconds=number('EVANS_GENERATION_TIMEOUT_SECONDS',int,1800),max_output_mb=number('EVANS_GENERATION_MAX_OUTPUT_MB',int,500),
            comfy_profile=os.getenv('EVANS_COMFY_PROFILE','comfy-0.3.59'))
        from .workflow import workflow_profile
        workflow_profile(result.comfy_profile)
        if not 30<=result.timeout_seconds<=7200 or not 1<=result.max_output_mb<=1000:
            raise ValueError('Invalid generation timeout or output size configuration')
        if not 0<result.per_job_budget<=100 or not 0<result.session_budget<=100:
            raise ValueError('Generation budgets must be positive and <= USD 100')
        if result.hourly_rate is not None and not 0<result.hourly_rate<=100:
            raise ValueError('Configure a finite positive GPU hourly rate')
        if result.estimate_seconds is not None and not 1<=result.estimate_seconds<=7200:
            raise ValueError('Estimated generation seconds must be in 1..7200')
        return result

    def validate_endpoint(self):
        p=urlsplit(self.base_url)
        local=p.hostname in {'127.0.0.1','localhost','::1'}
        if p.scheme not in {'http','https'} or not p.hostname or p.username or p.password or p.query or p.fragment:
            raise ValueError('ComfyUI URL must be an HTTP(S) base URL without credentials or query parameters')
        if not local and (p.scheme!='https' or not self.token):
            raise ValueError('Remote ComfyUI requires HTTPS and an authentication token, or use an authenticated SSH tunnel on loopback')
        return p.hostname

    @property
    def fingerprint(self):
        # The destination/rate/deadline are approval-bound. Credentials stay out of hashes and browser responses.
        from .schema import MODEL_VERSION
        from .workflow import workflow_profile
        selected=workflow_profile(self.comfy_profile)
        # Retain the original fingerprint for legacy approvals; new profiles bind their own graph/version.
        values=[self.provider,self.base_url,self.infrastructure,self.pod_id,self.hourly_rate,self.estimate_seconds,self.timeout_seconds,MODEL_VERSION,selected['workflow_version'],selected['workflow_sha256']]
        return hashlib.sha256(json.dumps(values).encode()).hexdigest()
