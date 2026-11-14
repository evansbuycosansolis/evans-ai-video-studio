from abc import ABC,abstractmethod
import httpx
from .providers import GenerationError


class GPUInfrastructureProvider(ABC):
    @abstractmethod
    def inspect(self):...


class RunPodInfrastructureProvider(GPUInfrastructureProvider):
    """Read-only access to a manually provisioned pod. No lifecycle mutations."""
    def __init__(self,settings,transport=None):self.settings=settings;self.transport=transport
    def inspect(self):
        if not self.settings.pod_id or not self.settings.runpod_key:
            raise GenerationError('Set EVANS_RUNPOD_POD_ID and EVANS_RUNPOD_API_KEY for read-only pod inspection')
        with httpx.Client(base_url='https://rest.runpod.io/v1/',timeout=15,follow_redirects=False,trust_env=False,transport=self.transport,
            headers={'Authorization':'Bearer '+self.settings.runpod_key}) as client:
            try:r=client.get('pods/'+self.settings.pod_id)
            except httpx.HTTPError as exc:raise GenerationError('RunPod metadata connection failed',retryable=True) from exc
        if r.status_code!=200:raise GenerationError(f'RunPod inspection returned HTTP {r.status_code}')
        data=r.json()
        return {k:data.get(k) for k in ['id','name','desiredStatus','costPerHr','gpuCount','machineId']}
