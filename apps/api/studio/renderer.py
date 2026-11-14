"""Deterministic, bounded CPU rendering. No shell interpolation or provider calls."""
import shutil
import threading
import subprocess
import time
from pathlib import Path
from sqlalchemy import select, update as sql_update
from .config import FFMPEG, asset_dir
from .db import Session, RenderJob, MediaAsset
from .schema import Timeline
from .media import FORMATS

class Cancelled(Exception): pass
class Interrupted(Exception): pass
shutdown = threading.Event()

def update(job_id, **fields):
    with Session() as db:
        job = db.get(RenderJob, job_id)
        if job:
            for key, value in fields.items(): setattr(job, key, value)
            db.commit()

def cancelled(job_id):
    with Session() as db:
        job = db.get(RenderJob, job_id)
        return job is None or job.status in {'cancelled', 'cancelling'}

def command(args, job_id, log: Path, timeout=900):
    # File-backed diagnostic output avoids pipe deadlocks. Keep only tail in the API.
    with log.open('wb') as stderr:
        process = subprocess.Popen([FFMPEG, '-hide_banner', '-loglevel', 'error', '-nostdin', '-y', *args], stdout=subprocess.DEVNULL, stderr=stderr, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        start = time.monotonic()
        try:
            while process.poll() is None:
                if shutdown.is_set(): raise Interrupted()
                if cancelled(job_id): raise Cancelled()
                if time.monotonic() - start > timeout: raise TimeoutError('FFmpeg step exceeded 15 minutes')
                time.sleep(.2)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
    if process.returncode: raise RuntimeError(log.read_text(errors='replace')[-1800:])

def scene_filter(scene, width, height, fps):
    fit = scene.transform.fit
    base = f'fps={fps},scale={width}:{height}:force_original_aspect_ratio={"increase" if fit == "cover" else "decrease"}'
    base += f',crop={width}:{height}' if fit == 'cover' else f',pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:black'
    frames = max(1, round(scene.duration * fps))
    zoom = scene.transform.zoom
    progress = f'min(on/{max(1, frames-1)},1)'
    z = str(zoom)
    x, y = 'iw/2-iw/zoom/2', 'ih/2-ih/zoom/2'
    if scene.animation == 'zoom_in': z = f'{zoom}*(1+0.12*{progress})'
    if scene.animation == 'zoom_out': z = f'{zoom}*(1.12-0.12*{progress})'
    if scene.animation.startswith('pan_'):
        z = str(zoom * 1.12)
        x = f'(iw-iw/zoom)*{progress}' if scene.animation == 'pan_right' else f'(iw-iw/zoom)*(1-{progress})'
    base += f",zoompan=z='{z}':x='{x}':y='{y}':d=1:s={width}x{height}:fps={fps},setsar=1,format=yuv420p"
    if scene.transition.type == 'fade':
        fade = min(scene.transition.duration, scene.duration / 2)
        if fade > 0: base += f',fade=t=in:st=0:d={fade},fade=t=out:st={scene.duration-fade}:d={fade}'
    return base

def render(job_id):
    with Session() as db:
        job = db.get(RenderJob, job_id)
        if job is None or job.status in {'cancelled', 'cancelling'}: return
        timeline = Timeline.model_validate(job.snapshot)
        settings, project_id = job.settings, job.project_id
        assets = {a.id: a for a in db.scalars(select(MediaAsset).where(MediaAsset.project_id == project_id))}
    directory = asset_dir(project_id)
    work = directory / ('render-' + job_id)
    work.mkdir(exist_ok=True)
    output = directory / (job_id + '.mp4')
    log = work / 'ffmpeg.log'
    try:
        # A queued cancellation can race the worker's initial read. Claim only
        # active records so a cancelled job can never be resurrected.
        with Session() as db:
            claimed = db.execute(sql_update(RenderJob).where(RenderJob.id==job_id, RenderJob.status.in_(['queued','running'])).values(status='running',progress=0,error=None))
            db.commit()
            if claimed.rowcount != 1: raise Cancelled()
        width, height = (1920, 1080) if settings['resolution'] == '1080p' else (1280, 720)
        fps = settings['fps']
        chunks = []
        for i, scene in enumerate(timeline.scenes):
            if cancelled(job_id): raise Cancelled()
            asset = assets[scene.media_id]
            source = directory / asset.filename
            if not source.is_file(): raise ValueError(f'Missing source: {asset.name}')
            chunk = work / f'scene-{i:04}.mp4'
            inputs = ['-loop', '1', '-framerate', str(fps)] if asset.kind == 'image' else ['-ss', str(scene.trim_in)]
            # Round cumulative boundaries, preventing per-scene rounding drift.
            frames = round((scene.start+scene.duration)*fps)-round(scene.start*fps)
            rendered_scene = scene.model_copy(update={'duration':frames/fps})
            command(['-protocol_whitelist', 'file,pipe', '-format_whitelist', FORMATS, *inputs, '-i', str(source), '-frames:v', str(frames), '-vf', scene_filter(rendered_scene, width, height, fps), '-an', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20', '-threads', '4', '-r', str(fps), str(chunk)], job_id, log)
            chunks.append(chunk)
            update(job_id, progress=round((i+1)/len(timeline.scenes)*.85, 3))
        manifest = work / 'concat.txt'
        # Only internally generated relative filenames appear in this manifest.
        manifest.write_text(''.join(f"file '{p.name}'\n" for p in chunks), encoding='utf-8')
        total = round(sum(s.duration for s in timeline.scenes)*fps)/fps
        args = ['-f', 'concat', '-safe', '1', '-i', str(manifest)]
        filters, labels = [], []
        active = [a for a in timeline.audio if a.start < total]
        for i, audio in enumerate(active, 1):
            asset = assets[audio.media_id]
            path = directory / asset.filename
            if not path.is_file(): raise ValueError(f'Missing audio: {asset.name}')
            args += ['-protocol_whitelist', 'file,pipe', '-format_whitelist', FORMATS, '-ss', str(audio.trim_in), '-t', str(audio.duration), '-i', str(path)]
            fade_in, fade_out = min(audio.fade_in, audio.duration), min(audio.fade_out, audio.duration)
            filters.append(f'[{i}:a]aresample=48000,asetpts=PTS-STARTPTS,volume={audio.volume},afade=t=in:d={fade_in},afade=t=out:st={audio.duration-fade_out}:d={fade_out},adelay={round(audio.start*1000)}:all=1[a{i}]')
            labels.append(f'[a{i}]')
        if active:
            filters.append(''.join(labels) + f'amix=inputs={len(active)}:normalize=0,apad[aout]')
            args += ['-filter_complex', ';'.join(filters), '-map', '0:v:0', '-map', '[aout]']
        else:
            args += ['-f', 'lavfi', '-i', 'anullsrc=r=48000:cl=stereo', '-map', '0:v:0', '-map', '1:a:0']
        temporary = work / 'final.mp4'
        command([*args, '-c:v', 'copy', '-c:a', 'aac', '-b:a', '192k', '-ar', '48000', '-t', str(total), '-movflags', '+faststart', str(temporary)], job_id, log)
        if cancelled(job_id): raise Cancelled()
        temporary.replace(output)
        update(job_id, status='completed', progress=1, output=output.name)
    except Cancelled:
        update(job_id, status='cancelled')
        output.unlink(missing_ok=True)
    except Interrupted:
        update(job_id, status='queued', progress=0)
    except Exception as exc:
        update(job_id, status='failed', error=str(exc)[-2000:])
        output.unlink(missing_ok=True)
    finally:
        shutil.rmtree(work, ignore_errors=True)

class Worker:
    def __init__(self):
        self.stop = threading.Event()
        self.thread = None

    def start(self):
        shutdown.clear()
        self.stop.clear()
        with Session() as db:
            for job in db.scalars(select(RenderJob).where(RenderJob.status == 'running')):
                job.status = 'queued'
                job.progress = 0
            for job in db.scalars(select(RenderJob).where(RenderJob.status == 'cancelling')):
                job.status = 'cancelled'
            db.commit()
        self.thread = threading.Thread(target=self.loop, name='render-worker', daemon=True)
        self.thread.start()

    def loop(self):
        while not self.stop.is_set():
            with Session() as db:
                job = db.scalar(select(RenderJob).where(RenderJob.status == 'queued').order_by(RenderJob.created_at).limit(1))
                job_id = job.id if job else None
            if job_id: render(job_id)
            else: self.stop.wait(.5)

    def close(self):
        self.stop.set()
        shutdown.set()
        if self.thread: self.thread.join(timeout=3)
