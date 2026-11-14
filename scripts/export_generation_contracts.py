"""Regenerate local JSON contracts. Does not connect to providers."""
import json
import sys
from pathlib import Path
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'apps/api'))
from studio.director_schema import DirectorReply
from studio.generation.schema import GenerationRequest
from studio.generation.workflow import GRAPH,MODERN_GRAPH,PROFILES,workflow_profile
for name,value in [('director.schema.json',DirectorReply.model_json_schema()),('generation.schema.json',GenerationRequest.model_json_schema())]:
    (root/'packages/timeline-schema'/name).write_text(json.dumps(value,indent=2)+'\n',encoding='utf-8')
for name,graph in [('wan22-ti2v-v1.api.json',GRAPH),('wan22-ti2v-comfy044-v1.api.json',MODERN_GRAPH)]:
    (root/'resources/generation'/name).write_text(json.dumps(graph,indent=2)+'\n',encoding='utf-8')
profiles=[{k:v for k,v in workflow_profile(p).items() if k!='graph'} for p in PROFILES]
(root/'resources/generation/workflow-profiles.json').write_text(json.dumps(profiles,indent=2)+'\n',encoding='utf-8')
