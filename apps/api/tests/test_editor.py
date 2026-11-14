import io
import json
import math
import struct
import time
import wave
from uuid import uuid4
from pathlib import Path
import pytest
from PIL import Image, ImageDraw
from pydantic import ValidationError
from studio.config import asset_dir
from studio.db import Session, RenderJob, MediaAsset
from studio.media import probe, run
from studio.config import FFMPEG
from studio.schema import Timeline
from studio.renderer import Worker, render, shutdown
from studio.main import worker

def image_bytes(color='red'):
    im=Image.new('RGB',(640,360),color)
    ImageDraw.Draw(im).rectangle((220,80,340,280),fill='white')
    data=io.BytesIO();im.save(data,format='PNG');return data.getvalue()

def audio_bytes(seconds=5):
    data=io.BytesIO()
    with wave.open(data,'wb') as f:
        f.setnchannels(1);f.setsampwidth(2);f.setframerate(24000)
        f.writeframes(b''.join(struct.pack('<h',int(12000*math.sin(2*math.pi*440*i/24000))) for i in range(int(seconds*24000))))
    return data.getvalue()

def upload(client,pid,name,content):
    r=client.post(f'/api/projects/{pid}/assets',files={'file':(name,content)})
    assert r.status_code==201,r.text
    return r.json()

def scene(asset,**kwargs):
    return dict(id=str(uuid4()),media_id=asset['id'],start=0,duration=1,trim_in=0,animation='none',transform={'fit':'contain','zoom':1},transition={'type':'none','duration':.2},**kwargs)

def save(client,p,timeline,revision=0):
    return client.put(f"/api/projects/{p['id']}/timeline",json={'revision':revision,'timeline':timeline})

def wait_job(client,job_id):
    deadline=time.monotonic()+120
    while time.monotonic()<deadline:
        j=client.get(f'/api/jobs/{job_id}').json()
        if j['status'] in {'completed','failed','cancelled'}:
            assert j['status']=='completed',j
            return j
        time.sleep(.2)
    pytest.fail('Render timed out')

def test_schema_canonical_and_bounds():
    t=Timeline.model_validate({'scenes':[scene({'id':'a'}),scene({'id':'b'})]})
    assert [s.start for s in t.scenes]==[0,1]
    for invalid in [{'scenes':[scene({'id':'a'},**{})|{'duration':-1}]},{'scenes':[scene({'id':'a'})|{'duration':float('inf')}]},{'shell':'rm -rf'}]:
        with pytest.raises(ValidationError):Timeline.model_validate(invalid)
    with pytest.raises(ValidationError):Timeline.model_validate({'scenes':[t.scenes[0].model_dump()]*2})

def test_projects_revision_conflict_and_persistence(client,project):
    a=upload(client,project['id'],'photo.png',image_bytes())
    t={'scenes':[scene(a)],'audio':[]}
    saved=save(client,project,t);assert saved.status_code==200,saved.text
    assert save(client,project,t).status_code==409
    reopened=client.get(f"/api/projects/{project['id']}").json()
    assert reopened['timeline']==saved.json()['timeline']
    history=client.get(f"/api/projects/{project['id']}/history").json()
    assert [h['number'] for h in history]==[1,0]
    assert save(client,project,history[1]['timeline'],1).status_code==200

def test_upload_validation_and_originals(client,project):
    pid=project['id'];data=image_bytes('blue')
    a=upload(client,pid,'../../danger.png',data)
    assert a['name']=='danger.png'
    assert client.get(a['url']).content==data
    thumb=client.get(a['thumbnail_url']);assert thumb.status_code==200
    assert Image.open(io.BytesIO(thumb.content)).size==(320,180)
    for name,payload,code in [('evil.exe',b'bad',415),('fake.png',b'bad',422),('empty.mp4',b'',422),('playlist.mp4',b'#EXTM3U\nhttp://localhost:8765/api/projects',422)]:
        assert client.post(f'/api/projects/{pid}/assets',files={'file':(name,payload)}).status_code==code
    assert client.get('/api/assets/nope/file').status_code==404
    assert client.get('/api/projects/not-a-uuid').status_code==404

def test_track_validation_and_foreign_project_media(client,project):
    a=upload(client,project['id'],'photo.png',image_bytes())
    other=client.post('/api/projects',json={'name':'Other'}).json()
    assert save(client,other,{'scenes':[scene(a)]}).status_code==422
    music=upload(client,project['id'],'tone.wav',audio_bytes(1))
    assert save(client,project,{'scenes':[scene(music)]}).status_code==422
    audio={'id':'audio','media_id':music['id'],'start':0,'trim_in':.5,'duration':1}
    assert save(client,project,{'audio':[audio]}).status_code==422
    assert save(client,project,{'scenes':[scene(a)],'extra':'no'}).status_code==422

def test_origin_protection(client,project):
    assert client.post('/api/projects',json={'name':'bad'},headers={'origin':'https://evil.example'}).status_code==403
    assert client.get('/api/projects',headers={'host':'evil.example'}).status_code==400
    assert client.post('/api/projects',json={'name':'bad'},headers={'sec-fetch-site':'cross-site'}).status_code==403
    assert client.post('/api/projects',json={'name':'  '}).status_code==422

def test_five_images_audio_real_export_and_reopen(client,project):
    pid=project['id'];colors=['red','green','blue','yellow','purple']
    images=[upload(client,pid,f'photo-{i}.png',image_bytes(c)) for i,c in enumerate(colors)]
    music=upload(client,pid,'soundtrack.wav',audio_bytes(5))
    assert max(music['waveform'])>.1
    scenes=[scene(a) for a in images]
    for i,s in enumerate(scenes):s['animation']=['zoom_in','pan_left','zoom_out','pan_right','none'][i]
    scenes[0]['transition']={'type':'fade','duration':.1}
    audio={'id':'music','media_id':music['id'],'start':0,'trim_in':0,'duration':5,'volume':.7,'fade_in':.1,'fade_out':.1}
    saved=save(client,project,{'scenes':scenes,'audio':[audio]});assert saved.status_code==200,saved.text
    job=client.post(f'/api/projects/{pid}/exports',json={'resolution':'720p','fps':24});assert job.status_code==202,job.text
    # Editing after enqueue must not mutate the render snapshot.
    assert save(client,project,{'scenes':list(reversed(scenes)),'audio':[audio]},1).status_code==200
    completed=wait_job(client,job.json()['id'])
    with Session() as db:j=db.get(RenderJob,completed['id']);path=asset_dir(pid)/j.output
    info=probe(path)
    video=next(s for s in info['streams'] if s['codec_type']=='video');audio_stream=next(s for s in info['streams'] if s['codec_type']=='audio')
    assert (video['codec_name'],video['width'],video['height'])==('h264',1280,720)
    assert audio_stream['codec_name']=='aac'
    assert abs(float(video['duration'])-5)<.05
    assert abs(float(video['duration'])-float(audio_stream['duration']))<.08
    assert client.get(completed['download_url']).content[:16]==path.read_bytes()[:16]
    # Decode all output: successful muxing alone does not demonstrate playability.
    run([FFMPEG,'-v','error','-i',str(path),'-f','null','-'],30)
    raw=run([FFMPEG,'-v','error','-i',str(path),'-vn','-ac','1','-ar','8000','-f','s16le','pipe:1'])
    assert max(abs(v[0]) for v in struct.iter_unpack('<h',raw))>1000
    # Verify saved order from actual decoded pixels, including post-enqueue isolation.
    for i,color in enumerate(colors):
        raw=run([FFMPEG,'-v','error','-ss',str(i+.5),'-i',str(path),'-vf','crop=100:100:20:20,scale=1:1','-frames:v','1','-f','rawvideo','-pix_fmt','rgb24','pipe:1'])
        expected=Image.new('RGB',(1,1),color).getpixel((0,0))
        assert all(abs(raw[c]-expected[c])<30 for c in range(3)),(i,raw,expected)
    # Camera motion produces different decoded image frames.
    frames=[run([FFMPEG,'-v','error','-ss',str(t),'-i',str(path),'-frames:v','1','-vf','scale=160:90','-f','rawvideo','-pix_fmt','rgb24','pipe:1']) for t in [.2,.7]]
    assert frames[0]!=frames[1]
    reopened=client.get(f'/api/projects/{pid}').json()
    assert reopened['timeline']['scenes'][0]['media_id']==images[-1]['id']

def test_video_trim_1080_export(client,project,tmp_path):
    source=tmp_path/'clip.mp4'
    run([FFMPEG,'-v','error','-f','lavfi','-i','testsrc2=s=320x180:r=30','-t','1.5','-c:v','libx264','-pix_fmt','yuv420p',str(source)])
    a=upload(client,project['id'],'clip.mp4',source.read_bytes())
    s=scene(a)|{'duration':.5,'trim_in':.5}
    assert save(client,project,{'scenes':[s]}).status_code==200
    j=client.post(f"/api/projects/{project['id']}/exports",json={'resolution':'1080p','fps':30}).json()
    wait_job(client,j['id'])
    with Session() as db:row=db.get(RenderJob,j['id']);info=probe(asset_dir(project['id'])/row.output)
    video=next(s for s in info['streams'] if s['codec_type']=='video')
    assert (video['width'],video['height'])==(1920,1080)
    assert abs(float(video['duration'])-.5)<.05

def test_missing_detection_and_cleanup(client,project):
    a=upload(client,project['id'],'photo.png',image_bytes())
    assert save(client,project,{'scenes':[scene(a)]}).status_code==200
    with Session() as db:row=db.get(MediaAsset,a['id']);(asset_dir(project['id'])/row.filename).unlink()
    assert client.get(f"/api/projects/{project['id']}/assets").json()[0]['missing']
    assert client.post(f"/api/projects/{project['id']}/exports",json={}).status_code==422
    directory=asset_dir(project['id'])
    assert client.delete(f"/api/projects/{project['id']}").status_code==204
    assert not directory.exists()
    assert client.get(a['url']).status_code==404

def test_failed_job_and_queue_recovery(client,project):
    with Session() as db:
        j=RenderJob(project_id=project['id'],status='running',snapshot={'scenes':[scene({'id':'missing'})]},settings={'resolution':'720p','fps':24})
        db.add(j);db.commit();job_id=j.id
    # Simulate restart recovery using the same persisted queue.
    with Session() as db: assert db.get(RenderJob,job_id).status=='running'
    render(job_id)
    failed=client.get('/api/jobs/'+job_id).json()
    assert failed['status']=='failed' and failed['error']

def test_empty_export_and_bad_settings(client,project):
    assert client.post(f"/api/projects/{project['id']}/exports",json={}).status_code==422
    assert client.post(f"/api/projects/{project['id']}/exports",json={'resolution':'4k'}).status_code==422

def test_persisted_queue_restart_cancellation_and_delete_guard(client,project):
    a=upload(client,project['id'],'photo.png',image_bytes())
    assert save(client,project,{'scenes':[scene(a)]}).status_code==200
    worker.close()
    recovered=Worker()
    try:
        queued=client.post(f"/api/projects/{project['id']}/exports",json={'fps':24}).json()
        assert client.delete(f"/api/projects/{project['id']}").status_code==409
        cancelled=client.post(f"/api/jobs/{queued['id']}/cancel").json()
        assert cancelled['status']=='cancelled'
        with Session() as db:
            interrupted=RenderJob(project_id=project['id'],status='running',snapshot={'scenes':[scene(a)]},settings={'resolution':'720p','fps':24})
            db.add(interrupted);db.commit();job_id=interrupted.id
        recovered.start()
        wait_job(client,job_id)
        assert client.get(f"/api/jobs/{queued['id']}").json()['status']=='cancelled'
    finally:
        recovered.close()
        worker.start()

def test_request_size_guard(client,project,monkeypatch):
    import studio.main as main
    monkeypatch.setattr(main,'MAX_UPLOAD',32)
    r=client.post(f"/api/projects/{project['id']}/assets",files={'file':('large.png',image_bytes())})
    assert r.status_code==413
    r=client.post('/api/projects',content=b'x',headers={'content-length':str(2*1024*1024),'content-type':'application/json'})
    assert r.status_code==413
