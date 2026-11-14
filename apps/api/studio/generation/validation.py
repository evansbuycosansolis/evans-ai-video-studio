from fractions import Fraction
from uuid import UUID,uuid5
from ..config import FFMPEG
from ..media import probe,run,inspect_media,FORMATS
from ..db import MediaAsset
from .providers import GenerationError


def validate_and_import(db,job,raw,directory):
    info=probe(raw)
    video=next((s for s in info.get('streams',[]) if s.get('codec_type')=='video'),None)
    if not video:raise GenerationError('Generated output has no readable video stream')
    p=job.parameters;width,height=map(int,p['resolution'].split('x'))
    if (video.get('width'),video.get('height'))!=(width,height):raise GenerationError('Generated dimensions do not match the approved resolution')
    if video.get('codec_name') not in {'h264','hevc','vp9','av1'}:raise GenerationError('Unsupported generated codec')
    if video.get('pix_fmt') not in {'yuv420p','yuv420p10le','yuv422p','yuv444p','yuv444p10le','gbrp','yuvj420p'}:raise GenerationError('Unsupported generated pixel format')
    fps=float(Fraction(video.get('avg_frame_rate','0/1')))
    duration=float(video.get('duration') or info.get('format',{}).get('duration',0))
    if abs(fps-p['fps'])>.05 or abs(duration-p['frames']/p['fps'])>.12:raise GenerationError('Generated frame rate or duration does not match the approved settings')
    if video.get('nb_frames') not in {None,'N/A'} and int(video['nb_frames'])!=p['frames']:raise GenerationError('Generated frame count does not match the approved settings')
    asset_id=str(uuid5(UUID(job.id),'normalized-video'))
    proxy=directory/(asset_id+'.mp4')
    run([FFMPEG,'-v','error','-protocol_whitelist','file,pipe','-format_whitelist',FORMATS,'-i',str(raw),'-map','0:v:0','-an','-c:v','libx264','-preset','veryfast','-crf','18','-pix_fmt','yuv420p','-threads','4','-movflags','+faststart','-y',str(proxy)],120)
    normalized=probe(proxy);stream=next(s for s in normalized['streams'] if s['codec_type']=='video')
    if int(stream.get('nb_frames',0))!=p['frames']:raise GenerationError('Decoded generated frame count is invalid')
    metadata=inspect_media(proxy)
    provenance=dict(job_id=job.id,source_asset_id=job.source_asset_id,model_id=job.model_id,model_version=job.model_version,
        workflow_version=job.workflow_version,parameters=p,provider=job.provider,
        motion_verification='Unverified. Human review must distinguish object motion from static frames/camera-only transforms.',
        test_only=job.provider=='mock',review_status='unreviewed')
    asset=db.get(MediaAsset,asset_id)
    if not asset:
        asset=MediaAsset(id=asset_id,project_id=job.project_id,name='AI Motion '+job.id[:8]+'.mp4',filename=proxy.name,size=proxy.stat().st_size,generation_metadata=provenance,**metadata)
        db.add(asset)
    return asset,dict(codec=video['codec_name'],pixel_format=video['pix_fmt'],width=width,height=height,fps=fps,frames=p['frames'],duration=duration,
        original_container=info.get('format',{}).get('format_name'),normalized_codec='h264',test_only=job.provider=='mock',motion_verified=False)
