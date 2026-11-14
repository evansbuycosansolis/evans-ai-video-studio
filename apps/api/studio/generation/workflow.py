"""Only this bundled, versioned graph may be submitted. No workflow imports."""
import copy
import hashlib
import json
from .schema import GenerationRequest, MODEL_ID, MODEL_VERSION, WORKFLOW_VERSION

COMFY_VERSION='0.3.59'
DEFAULT_PROFILE='comfy-0.3.59'
MODERN_PROFILE='comfy-0.44.0'
ROLES={'model':'37','text_encoder':'38','vae':'39','decode':'8','video':'57','output':'58','latent':'55','image':'56','negative':'7','positive':'6','sampler':'3','sampling':'48'}
GRAPH={
 '37':{'class_type':'UNETLoader','inputs':{'unet_name':'wan2.2_ti2v_5B_fp16.safetensors','weight_dtype':'default'}},
 '38':{'class_type':'CLIPLoader','inputs':{'clip_name':'umt5_xxl_fp8_e4m3fn_scaled.safetensors','type':'wan','device':'default'}},
 '39':{'class_type':'VAELoader','inputs':{'vae_name':'wan2.2_vae.safetensors'}},
 '48':{'class_type':'ModelSamplingSD3','inputs':{'model':['37',0],'shift':8}},
 '56':{'class_type':'LoadImage','inputs':{'image':'source.png'}},
 '6':{'class_type':'CLIPTextEncode','inputs':{'clip':['38',0],'text':''}},
 '7':{'class_type':'CLIPTextEncode','inputs':{'clip':['38',0],'text':''}},
 '55':{'class_type':'Wan22ImageToVideoLatent','inputs':{'vae':['39',0],'start_image':['56',0],'width':1280,'height':704,'length':121,'batch_size':1}},
 '3':{'class_type':'KSampler','inputs':{'model':['48',0],'positive':['6',0],'negative':['7',0],'latent_image':['55',0],'seed':0,'steps':20,'cfg':5,'sampler_name':'uni_pc','scheduler':'simple','denoise':1}},
 '8':{'class_type':'VAEDecode','inputs':{'samples':['3',0],'vae':['39',0]}},
 '57':{'class_type':'CreateVideo','inputs':{'images':['8',0],'fps':24}},
 '58':{'class_type':'SaveVideo','inputs':{'video':['57',0],'filename_prefix':'evans/output','format':'mp4','codec':'h264'}},
}
WORKFLOW_SHA256=hashlib.sha256(json.dumps(GRAPH,sort_keys=True).encode()).hexdigest()

MODERN_GRAPH=copy.deepcopy(GRAPH)
# V3 dynamic inputs are flattened on the HTTP API; Comfy reconstructs nested dicts.
MODERN_GRAPH[ROLES['output']]['inputs']={
    'video':[ROLES['video'],0], 'filename_prefix':'evans/output',
    'format':'mp4', 'format.codec':'h264',
}
PROFILES={
    DEFAULT_PROFILE:dict(comfy_version=COMFY_VERSION,comfy_commit='72212fef660bcd7d9702fa52011d089c027a64d8',workflow_version=WORKFLOW_VERSION,graph=GRAPH),
    MODERN_PROFILE:dict(comfy_version='0.44.0',comfy_commit='2c75dc1b379a59e0880619d029607af5169a62ef',workflow_version='evans-wan22-ti2v-comfy044-v1',graph=MODERN_GRAPH),
}

def workflow_profile(profile=DEFAULT_PROFILE):
    if profile not in PROFILES:raise ValueError('Unknown ComfyUI workflow profile; choose comfy-0.3.59 or comfy-0.44.0')
    value=PROFILES[profile]
    return {**value,'id':profile,'workflow_sha256':hashlib.sha256(json.dumps(value['graph'],sort_keys=True).encode()).hexdigest()}


def build_workflow(params:GenerationRequest,image_name:str,job_id:str,profile=DEFAULT_PROFILE):
    graph=copy.deepcopy(workflow_profile(profile)['graph'])
    def inputs(role):return graph[ROLES[role]]['inputs']
    inputs('image')['image']=image_name
    inputs('positive')['text']=params.motion_prompt
    inputs('negative')['text']=params.negative_prompt
    width,height=map(int,params.resolution.split('x'))
    inputs('latent').update(width=width,height=height,length=params.frames)
    inputs('sampler').update(seed=params.seed,steps=params.steps,cfg=params.guidance)
    inputs('video')['fps']=params.fps
    inputs('output')['filename_prefix']='evans/'+job_id
    return graph


def model_catalog(profile=DEFAULT_PROFILE):
    selected=workflow_profile(profile)
    return [dict(id=MODEL_ID,name='Wan2.2 TI2V-5B',version=MODEL_VERSION,workflow_version=selected['workflow_version'],
        workflow_sha256=selected['workflow_sha256'],comfy_version=selected['comfy_version'],workflow_profile=profile,
        resolutions=['640x352','1280x704','704x1280'],
        frames=[49,81,121],fps=[24],negative_prompt=True,seed=True,aspect_ratios=['20:11','11:20'],
        note='640×352 low-resolution acceptance or native 1280×704 / portrait. 4n+1 frames, 24 fps. No sound generation. User reports a 4090 low-resolution run; integrated acceptance remains pending.')]
