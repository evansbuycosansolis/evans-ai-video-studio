"""Generation protocol is independent of infrastructure/provisioning."""
import json
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import PurePosixPath
from urllib.parse import urlsplit, urlunsplit
import httpx
from .config import GenerationSettings
from .workflow import ROLES, COMFY_VERSION, build_workflow,workflow_profile


class GenerationError(Exception):
    def __init__(self,message,retryable=False,ambiguous=False,remote_terminal=False):
        super().__init__(message);self.retryable=retryable;self.ambiguous=ambiguous;self.remote_terminal=remote_terminal


def expanded_inputs(schema,values,prefix=''):
    """Expand only declared DynamicCombo branches, matching ComfyUI V3's dotted API keys."""
    fields={};required=set()
    for group in ('required','optional'):
        for key,spec in schema.get(group,{}).items():
            full=prefix+key;fields[full]=spec
            if group=='required':required.add(full)
            if spec[0]=='COMFY_DYNAMICCOMBO_V3' and full in values:
                options=spec[1].get('options',[])
                selected=next((o for o in options if o['key']==values[full]),None)
                if selected is None:raise GenerationError('Worker dynamic input does not support '+full+'='+str(values[full]))
                nested,needed=expanded_inputs(selected['inputs'],values,full+'.')
                fields.update(nested);required.update(needed)
    return fields,required


@dataclass
class RemoteState:
    state:str
    output:dict|None=None
    progress:float|None=None
    detail:str=''


class VideoGenerationProvider(ABC):
    def __init__(self,settings):self.settings=settings
    @abstractmethod
    def readiness(self):...
    @abstractmethod
    def upload(self,path,job_id):...
    @abstractmethod
    def submit(self,params,image_name,job_id):...
    @abstractmethod
    def poll(self,remote_id):...
    @abstractmethod
    def download(self,output,destination):...
    @abstractmethod
    def cancel(self,remote_id):...
    def close(self):pass


class ComfyUIProvider(VideoGenerationProvider):
    def __init__(self,settings,transport=None):
        super().__init__(settings);settings.validate_endpoint()
        self.client=httpx.Client(base_url=settings.base_url.rstrip('/')+'/',timeout=30,follow_redirects=False,trust_env=False,
            headers={'Authorization':'Bearer '+settings.token} if settings.token else {},transport=transport)
        self.socket=None;self.socket_job=None

    def request(self,method,path,**kwargs):
        try:
            with self.client.stream(method,path,**kwargs) as response:
                if response.status_code>=400:
                    raise GenerationError(f'ComfyUI HTTP {response.status_code}; check worker logs and configuration',retryable=response.status_code in {429,502,503,504},ambiguous=method=='POST' and response.status_code>=500,
                        remote_terminal=path=='prompt' and 400<=response.status_code<500 and response.status_code!=429)
                if response.status_code in {301,302,307,308}:raise GenerationError('Worker redirects are blocked; configure its final authenticated URL')
                content=bytearray()
                for chunk in response.iter_bytes(1024*1024):
                    content.extend(chunk)
                    if len(content)>8*1024*1024:raise GenerationError('Worker JSON response exceeds limit')
                return json.loads(content) if content else {}
        except (httpx.HTTPError,ValueError) as exc:
            raise GenerationError('Worker connection interrupted or returned invalid JSON',retryable=True,ambiguous=method=='POST') from exc

    def readiness(self):
        stats=self.request('GET','system_stats');info=self.request('GET','object_info')
        version=stats.get('system',{}).get('comfyui_version','').lstrip('v')
        profile=workflow_profile(self.settings.comfy_profile)
        graph=profile['graph']
        missing=sorted({node['class_type'] for node in graph.values()}-set(info))
        if missing:raise GenerationError('Worker is missing required nodes: '+', '.join(missing))
        if version!=profile['comfy_version']:raise GenerationError(f'Workflow profile requires ComfyUI {profile["comfy_version"]}; worker reports {version or "unknown"}. Select the matching EVANS_COMFY_PROFILE; see GPU_SETUP.md')
        for node in graph.values():
            node_info=info[node['class_type']].get('input',{})
            allowed,required=expanded_inputs(node_info,node['inputs'])
            absent=required-set(node['inputs'])
            if absent:raise GenerationError('Worker node '+node['class_type']+' requires unsupported inputs: '+', '.join(sorted(absent)))
            for key,value in node['inputs'].items():
                if key not in allowed:raise GenerationError(f'Worker node {node["class_type"]} lacks expected input {key}')
                spec=allowed[key]
                if key in {'unet_name','clip_name','vae_name'} and (not spec or value not in spec[0]):
                    raise GenerationError(f'Required model file is not installed: {value}')
                if isinstance(spec[0],list) and not isinstance(value,list) and value not in spec[0]:
                    raise GenerationError('Worker does not support approved '+node['class_type']+'.'+key)
        output_format=info['SaveVideo']['input']['required']['format'][0]
        if profile['id']=='comfy-0.44.0' and output_format!='COMFY_DYNAMICCOMBO_V3':
            raise GenerationError('ComfyUI 0.44.0 SaveVideo contract differs from the supported dynamic format profile')
        devices=[{k:d.get(k) for k in ['name','type','vram_total','vram_free']} for d in stats.get('devices',[])]
        return dict(ready=True,comfy_version=version,workflow_profile=profile['id'],workflow_version=profile['workflow_version'],workflow_sha256=profile['workflow_sha256'],
            reference_commit=profile['comfy_commit'],worker_commit_verified=False,devices=devices,required_models_present=True)

    def upload(self,path,job_id):
        with path.open('rb') as source:
            result=self.request('POST','upload/image',files={'image':(job_id+'.png',source,'image/png')},data={'overwrite':'true','type':'input','subfolder':'evans'})
        name=result.get('name','');subfolder=result.get('subfolder','')
        if not name or PurePosixPath(name).name!=name or '\\' in name or '\\' in subfolder or '..' in PurePosixPath(subfolder).parts or subfolder.startswith('/'):
            raise GenerationError('Worker returned an unsafe upload reference')
        return str(PurePosixPath(subfolder)/name)

    def _connect_progress(self,job_id):
        try:
            import websocket
            parts=urlsplit(self.settings.base_url)
            url=urlunsplit(('wss' if parts.scheme=='https' else 'ws',parts.netloc,parts.path.rstrip('/')+'/ws','clientId='+job_id,''))
            self.socket=websocket.create_connection(url,timeout=1,header=['Authorization: Bearer '+self.settings.token] if self.settings.token else [])
            self.socket.settimeout(.02);self.socket_job=job_id
        except Exception:
            self.socket=None  # HTTP polling remains authoritative; progress is unavailable, not invented.

    def submit(self,params,image_name,job_id):
        self._connect_progress(job_id)
        result=self.request('POST','prompt',json={'prompt':build_workflow(params,image_name,job_id,self.settings.comfy_profile),'prompt_id':job_id,'client_id':job_id,'extra_data':{'evans_job_id':job_id}})
        if result.get('node_errors') or result.get('prompt_id')!=job_id:raise GenerationError('Worker rejected workflow or did not preserve its idempotency identifier',remote_terminal=bool(result.get('node_errors')))
        return job_id

    def _progress(self,remote_id):
        if self.socket is None:self._connect_progress(remote_id)
        value=None
        if self.socket:
            for _ in range(30):
                try:
                    event=json.loads(self.socket.recv())
                    data=event.get('data',{})
                    if event.get('type')=='progress' and data.get('prompt_id')==remote_id and data.get('max',0)>0:
                        value=max(0,min(1,data['value']/data['max']))
                except Exception as exc:
                    import websocket
                    if not isinstance(exc,websocket.WebSocketTimeoutException):
                        try:self.socket.close()
                        except Exception:pass
                        self.socket=None
                    break
        return value

    def poll(self,remote_id):
        history=self.request('GET','history/'+remote_id)
        record=history.get(remote_id)
        if record:
            status=record.get('status',{})
            if status.get('status_str')=='error' or any(m[0] in {'execution_error','execution_interrupted'} for m in status.get('messages',[])):
                raise GenerationError('Worker execution failed or was interrupted; inspect its server logs',remote_terminal=True)
            if status.get('completed'):
                output=record.get('outputs',{}).get(ROLES['output'],{})
                candidates=[item for key in ['images','videos','gifs'] for item in output.get(key,[]) if str(item.get('filename','')).lower().endswith(('.mp4','.webm','.mov','.mkv'))]
                if len(candidates)!=1:raise GenerationError('Expected one video from the approved output node')
                return RemoteState('completed',output=candidates[0],progress=1)
        queue=self.request('GET','queue')
        for key,state in [('queue_running','running'),('queue_pending','queued')]:
            if any(str(item[1])==remote_id for item in queue.get(key,[])):
                return RemoteState(state,progress=self._progress(remote_id))
        return RemoteState('missing',detail='Prompt is absent from queue/history. Submission will not be repeated automatically.')

    def download(self,output,destination):
        name=output.get('filename','');folder=output.get('subfolder','');kind=output.get('type','output')
        if not name or PurePosixPath(name).name!=name or '\\' in name or '..' in PurePosixPath(folder).parts or '\\' in folder or folder.startswith('/') or kind!='output':
            raise GenerationError('Worker returned an unsafe output file reference')
        try:
            with self.client.stream('GET','view',params={'filename':name,'subfolder':folder,'type':kind}) as response:
                if response.status_code!=200:raise GenerationError('Could not download worker output',retryable=True)
                size=0
                started=time.monotonic()
                with destination.open('wb') as target:
                    for chunk in response.iter_bytes(1024*1024):
                        if time.monotonic()-started>min(120,self.settings.timeout_seconds) or (getattr(self,'cancel_check',None) and self.cancel_check()):
                            raise GenerationError('Generated output download was cancelled or exceeded its deadline')
                        size+=len(chunk)
                        if size>self.settings.max_output_mb*1024*1024:raise GenerationError('Generated output exceeds the configured file size limit')
                        target.write(chunk)
                if not size:raise GenerationError('Worker returned an empty video')
        except httpx.HTTPError as exc:raise GenerationError('Output download interrupted',retryable=True) from exc

    def cancel(self,remote_id):
        # Never use a global interrupt or clear another application's queue.
        self.request('POST','queue',json={'delete':[remote_id]})
        self.request('POST','interrupt',json={'prompt_id':remote_id})
        return True

    def close(self):
        if self.socket:
            try:self.socket.close()
            except Exception:pass
        self.client.close()


class MockGenerationProvider(VideoGenerationProvider):
    """Only dependency injection in tests may use this provider; no fake runtime AI."""
    def __init__(self,settings,output_path=None):
        super().__init__(settings);self.output_path=output_path;self.submissions=[];self.cancelled=[];self.states=[]
    def readiness(self):return {'ready':True,'comfy_version':COMFY_VERSION,'devices':[],'test_only':True}
    def upload(self,path,job_id):return 'evans/'+job_id+'.png'
    def submit(self,params,image_name,job_id):self.submissions.append(job_id);return job_id
    def poll(self,remote_id):return self.states.pop(0) if self.states else RemoteState('completed',output={'filename':'mock.mp4'})
    def download(self,output,destination):
        import shutil
        shutil.copyfile(self.output_path,destination)
    def cancel(self,remote_id):self.cancelled.append(remote_id);return True


def get_generation_settings():return GenerationSettings.from_env()


def get_generation_provider(settings=None):
    settings=settings or get_generation_settings()
    return ComfyUIProvider(settings) if settings.provider=='comfyui' and settings.base_url else None
