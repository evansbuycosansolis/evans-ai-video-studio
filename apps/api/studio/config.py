import os
from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[3]
load_dotenv(ROOT / '.env', override=False)
DATA = Path(os.getenv('EVANS_DATA_DIR', ROOT / 'data')).resolve()
DATA.mkdir(parents=True, exist_ok=True)
DATABASE_URL = os.getenv('EVANS_DATABASE_URL', 'sqlite:///' + (DATA / 'studio.db').as_posix())
MAX_UPLOAD = int(os.getenv('EVANS_MAX_UPLOAD_MB', '500')) * 1024 * 1024
FFMPEG = os.getenv('EVANS_FFMPEG', 'ffmpeg')
FFPROBE = os.getenv('EVANS_FFPROBE', 'ffprobe')

def asset_dir(project_id: str) -> Path:
    path = (DATA / 'projects' / project_id).resolve()
    if not path.is_relative_to(DATA / 'projects'):
        raise ValueError('Unsafe project path')
    path.mkdir(parents=True, exist_ok=True)
    return path
