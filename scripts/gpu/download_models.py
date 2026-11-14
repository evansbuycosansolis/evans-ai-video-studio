"""Run ON THE GPU WORKER, explicitly, to download the pinned public weights."""
import argparse
import hashlib
import json
from pathlib import Path
import urllib.request

parser=argparse.ArgumentParser(description='Download and verify ~18.15 GB of pinned Wan weights on an existing worker. Does not provision a GPU.')
parser.add_argument('--comfy-dir',type=Path,required=True)
parser.add_argument('--allow-large-downloads',action='store_true',required=True)
args=parser.parse_args()
root=args.comfy_dir.resolve()
manifest=json.loads((Path(__file__).resolve().parents[2]/'resources/generation/worker-lock.json').read_text())
for entry in manifest['models']:
    target=(root/entry['destination']).resolve()
    if not target.is_relative_to(root/'models'):raise SystemExit('Unsafe model destination')
    target.parent.mkdir(parents=True,exist_ok=True)
    if target.is_file():
        with target.open('rb') as f:digest=hashlib.file_digest(f,'sha256').hexdigest()
        if digest==entry['sha256']:
            print('Verified existing '+target.name,flush=True);continue
        raise SystemExit('Existing model hash differs: '+str(target)+'. Preserve/rename it and retry; nothing overwritten.')
    url=f"https://huggingface.co/{entry['repository']}/resolve/{entry['revision']}/{entry['path']}"
    partial=target.with_suffix(target.suffix+'.partial')
    digest=hashlib.sha256();size=0
    with urllib.request.urlopen(url,timeout=60) as response,partial.open('wb') as output:
        while chunk:=response.read(1024*1024):output.write(chunk);digest.update(chunk);size+=len(chunk)
    if size!=entry['bytes'] or digest.hexdigest()!=entry['sha256']:
        partial.unlink(missing_ok=True);raise SystemExit('Checksum/size failed for '+target.name)
    partial.replace(target);print('Downloaded and verified '+target.name,flush=True)
