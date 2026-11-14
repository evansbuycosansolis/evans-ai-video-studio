"""Explicit real-worker acceptance helper. No paid submission without both flags."""
import argparse
import json
import time
from pathlib import Path
import httpx

parser=argparse.ArgumentParser()
parser.add_argument('--project-id')
parser.add_argument('--preflight-only',action='store_true',help='Read-only worker readiness; no photo upload or prompt submission')
parser.add_argument('--source-id')
parser.add_argument('--motion-prompt',default='Ocean waves roll naturally; palm leaves sway in the wind; clouds drift. Preserve the source scene.')
parser.add_argument('--job-id')
parser.add_argument('--resolution',choices=['640x352','1280x704','704x1280'],default='640x352')
parser.add_argument('--frames',type=int,choices=[49,81,121],default=49)
parser.add_argument('--seed',type=int,default=0)
parser.add_argument('--approve-generation',action='store_true')
parser.add_argument('--approve-source-upload',action='store_true')
parser.add_argument('--max-cost-usd',type=float,default=.5)
parser.add_argument('--confirm-generated-motion',action='store_true')
parser.add_argument('--insert-and-export',action='store_true')
args=parser.parse_args()
if not args.preflight_only:
    if not args.project_id:parser.error('--project-id is required')
    if (args.approve_generation or args.approve_source_upload) and not args.job_id:
        parser.error('Create and review a proposal first; approval requires its --job-id')
    if args.insert_and_export and not args.confirm_generated_motion:
        parser.error('--insert-and-export requires --confirm-generated-motion after preview review')
client=httpx.Client(base_url='http://127.0.0.1:8765/api',timeout=60)
base=f'/projects/{args.project_id}/generations'
def call(method,path,**kw):
    r=client.request(method,path,**kw);r.raise_for_status();return r.json()
if args.preflight_only:
    print(json.dumps({'settings':call('GET','/generation/status'),'readiness':call('POST','/generation/test-worker')},indent=2),flush=True)
    print('Preflight only: no photo upload, no prompt submission, no generation.')
    raise SystemExit(0)
if args.job_id:job=call('GET',base+'/'+args.job_id)
else:
    if not args.source_id:parser.error('--source-id is required to create a proposal')
    job=call('POST',base,json={'source_asset_id':args.source_id,'motion_prompt':args.motion_prompt,
        'resolution':args.resolution,'frames':args.frames,'seed':args.seed,'steps':20,'guidance':5,'fps':24})
print(json.dumps(job,indent=2),flush=True)
if not (args.approve_generation and args.approve_source_upload):
    print('No submission made. Review quote/settings; rerun with --job-id and both explicit approval flags to authorize a real generation.')
    raise SystemExit(0)
if job['status']=='awaiting_approval':
    job=call('POST',base+'/'+job['id']+'/approve',json={'quote_token':job['quote_token'],'approve_cost':True,'approve_source_upload':True,'max_cost_usd':args.max_cost_usd})
deadline=time.monotonic()+7300
while job['status'] in {'queued','running','downloading','validating'} and time.monotonic()<deadline:
    print(job['status'],job['progress'],flush=True);time.sleep(3);job=call('GET',base+'/'+job['id'])
if job['status']!='completed':raise SystemExit('Generation stopped: '+json.dumps(job))
if job['provider']=='mock' or job['output_metadata'].get('test_only'):raise SystemExit('Mock output cannot verify genuine generation.')
report=Path('data/phase3-real-acceptance.json');report.parent.mkdir(exist_ok=True)
record={'job':job,'real_worker_response':True,'human_motion_reviewed':args.confirm_generated_motion,'export_verified':False}
report.write_text(json.dumps(record,indent=2),encoding='utf-8')
print('Preview /api/assets/'+job['output_asset_id']+'/file in the app. Frame differences alone do not prove genuine object motion.',flush=True)
if not args.confirm_generated_motion:raise SystemExit('Stop for manual comparison with the source image. Rerun only after verifying real object motion.')
call('POST',base+'/'+job['id']+'/review',json={'decision':'accepted','confirm_generated_motion':True})
if not args.insert_and_export:raise SystemExit('Accepted. Use the editor to insert/replace and export, or explicitly request --insert-and-export.')
p=call('GET','/projects/'+args.project_id)
music=p['timeline']['audio']
if not music:raise SystemExit('Real acceptance requires an explicit music track. Add music in the editor before insertion/export.')
if not any(s['media_id']==job['output_asset_id'] for s in p['timeline']['scenes']):
    call('POST',base+'/'+job['id']+'/use',json={'revision':p['revision'],'mode':'insert'})
reopened=call('GET','/projects/'+args.project_id)
assert reopened['timeline']['audio']==music,'Original music settings changed'
assert any(s['media_id']==job['output_asset_id'] for s in reopened['timeline']['scenes'])
export=call('POST','/projects/'+args.project_id+'/exports',json={'resolution':'720p','fps':24})
render_deadline=time.monotonic()+1800
while export['status'] in {'queued','running'} and time.monotonic()<render_deadline:
    time.sleep(2);export=call('GET','/jobs/'+export['id'])
if export['status']!='completed':raise SystemExit('Export failed: '+json.dumps(export))
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'apps/api'))
from studio.media import probe,run
from studio.config import FFMPEG
output=Path('data/phase3-real-export.mp4')
response=client.get(export['download_url'].removeprefix('/api'));response.raise_for_status();output.write_bytes(response.content)
streams=probe(output)['streams'];video=next(s for s in streams if s['codec_type']=='video');audio=next(s for s in streams if s['codec_type']=='audio')
run([FFMPEG,'-v','error','-i',str(output),'-f','null','-'],120)
assert abs(float(video['duration'])-float(audio['duration']))<.1
record.update(export_verified=True,export_file=str(output),export_job=export,project_reopened=reopened,
    music_preserved=True,browser_preview_and_undo_verified=False,
    acceptance_note='CLI evidence only. Verify browser preview/playback, undo/redo, and audible music manually before full Phase 3 signoff.')
report.write_text(json.dumps(record,indent=2),encoding='utf-8')
print('Real worker output reviewed, inserted, persisted and exported. Report: '+str(report))
