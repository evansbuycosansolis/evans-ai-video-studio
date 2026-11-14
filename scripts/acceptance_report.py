"""Collect the latest completed browser acceptance export for local review."""
import json
import shutil
import sys
from pathlib import Path
import httpx

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'apps/api'))
from studio.config import DATA, asset_dir
from studio.media import probe
from studio.db import Session, RenderJob

def main():
    api='http://127.0.0.1:8765/api'
    projects=httpx.get(api+'/projects').raise_for_status().json()
    for project in projects:
        if not project['name'].startswith('Browser acceptance '):continue
        jobs=httpx.get(f"{api}/projects/{project['id']}/jobs").raise_for_status().json()
        complete=next((j for j in jobs if j['status']=='completed'),None)
        if not complete:continue
        with Session() as db: job=db.get(RenderJob,complete['id']);source=asset_dir(project['id'])/job.output
        destination=DATA/'acceptance.mp4';shutil.copyfile(source,destination)
        metadata=probe(destination)
        report={'project_id':project['id'],'project_name':project['name'],'revision':project['revision'],'scenes':len(project['timeline']['scenes']),'audio_clips':len(project['timeline']['audio']),'timeline_duration':sum(s['duration'] for s in project['timeline']['scenes']),'export':str(destination),'streams':[{k:s.get(k) for k in ['codec_type','codec_name','width','height','duration','r_frame_rate']} for s in metadata['streams']]}
        (DATA/'acceptance-report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
        print(json.dumps(report,indent=2));return
    sys.exit('No completed browser acceptance export found. Run the browser test first.')

if __name__=='__main__':main()
