import json
import subprocess
from pathlib import Path
from array import array
from PIL import Image
from .config import FFMPEG, FFPROBE

IMAGE_EXT = {'.jpg', '.jpeg', '.png', '.webp'}
VIDEO_EXT = {'.mp4', '.mov', '.webm'}
AUDIO_EXT = {'.mp3', '.wav', '.m4a'}
ALLOWED = IMAGE_EXT | VIDEO_EXT | AUDIO_EXT
FORMATS = 'mov,matroska,webm,mp3,wav,image2,jpeg_pipe,png_pipe,webp_pipe'

def run(args: list[str], timeout=120) -> bytes:
    result = subprocess.run(args, capture_output=True, timeout=timeout, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if result.returncode:
        raise ValueError(result.stderr.decode(errors='replace')[-1800:])
    return result.stdout

def probe(path: Path) -> dict:
    return json.loads(run([FFPROBE, '-v', 'error', '-protocol_whitelist', 'file,pipe', '-format_whitelist', FORMATS, '-show_format', '-show_streams', '-of', 'json', str(path)], 30))

def inspect_media(path: Path) -> dict:
    ext = path.suffix.lower()
    if ext in IMAGE_EXT:
        with Image.open(path) as im:
            if im.format not in {'JPEG', 'PNG', 'WEBP'}: raise ValueError('Unsupported image content')
            if getattr(im, 'n_frames', 1) > 1: raise ValueError('Animated images are not supported; upload a video')
            if im.width * im.height > 40_000_000: raise ValueError('Image exceeds 40 megapixels')
            im.verify()
    info = probe(path)
    streams = info.get('streams', [])
    video = next((s for s in streams if s['codec_type'] == 'video' and not s.get('disposition', {}).get('attached_pic')), None)
    audio = next((s for s in streams if s['codec_type'] == 'audio'), None)
    kind = 'image' if ext in IMAGE_EXT else 'video' if ext in VIDEO_EXT else 'audio'
    if (kind != 'audio' and not video) or (kind == 'audio' and not audio):
        raise ValueError('File content does not match an allowed media type')
    duration = float(info.get('format', {}).get('duration', 0)) if kind != 'image' else 0
    if kind != 'image' and not 0 < duration <= 3600: raise ValueError('Media must be between zero and 3600 seconds')
    if video and (video['width'] > 8192 or video['height'] > 8192): raise ValueError('Video resolution exceeds 8192 pixels')
    result = dict(kind=kind, duration=duration, width=video['width'] if video else 0, height=video['height'] if video else 0, thumbnail=None, waveform=[])
    if kind != 'audio':
        thumb = path.with_name(path.stem + '-thumb.jpg')
        run([FFMPEG, '-v', 'error', '-protocol_whitelist', 'file,pipe', '-format_whitelist', FORMATS, '-i', str(path), '-vf', 'scale=320:180:force_original_aspect_ratio=decrease,pad=320:180:(ow-iw)/2:(oh-ih)/2', '-frames:v', '1', '-y', str(thumb)], 60)
        result['thumbnail'] = thumb.name
    else:
        # Keep audible-band energy before reducing to display peaks. Resampling
        # directly to the display-bin rate would erase most music frequencies.
        raw = run([FFMPEG, '-v', 'error', '-protocol_whitelist', 'file,pipe', '-format_whitelist', FORMATS, '-i', str(path), '-vn', '-ac', '1', '-ar', '8000', '-f', 's16le', 'pipe:1'], 120)
        samples = array('h', raw)
        step = max(1, len(samples) // 160)
        result['waveform'] = [round(max((abs(v) for v in samples[i:i+step]), default=0) / 32768, 4) for i in range(0, len(samples), step)][:161]
    return result
