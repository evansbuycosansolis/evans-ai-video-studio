from typing import Literal
from pydantic import Field, model_validator
from ..schema import Strict

MODEL_ID = 'wan2.2-ti2v-5b'
MODEL_VERSION = 'Comfy-Org/Wan_2.2_ComfyUI_Repackaged@ee6f4a40737a995bf5818954cfce6d59443b0f04'
WORKFLOW_VERSION = 'evans-wan22-ti2v-v1'


class GenerationRequest(Strict):
    source_asset_id: str = Field(min_length=1, max_length=100)
    source_scene_id: str | None = Field(default=None, max_length=100)
    model_id: Literal['wan2.2-ti2v-5b'] = MODEL_ID
    motion_prompt: str = Field(min_length=3, max_length=2000)
    negative_prompt: str = Field(default='static, blurry, distorted, low quality, subtitles, watermark', max_length=1000)
    resolution: Literal['640x352', '1280x704', '704x1280'] = '1280x704'
    frames: Literal[49, 81, 121] = 121
    fps: Literal[24] = 24
    seed: int = Field(default=0, ge=0, le=2**53-1)
    steps: int = Field(default=20, ge=10, le=40)
    guidance: float = Field(default=5, ge=1, le=8)
    parent_job_id: str | None = Field(default=None, max_length=100)

    @model_validator(mode='after')
    def prompt_not_blank(self):
        if not self.motion_prompt.strip(): raise ValueError('Motion prompt cannot be blank')
        return self


class ApproveGeneration(Strict):
    quote_token: str = Field(min_length=1, max_length=100)
    approve_cost: bool
    approve_source_upload: bool
    max_cost_usd: float = Field(gt=0, le=100)


class UseGeneration(Strict):
    revision: int = Field(ge=0)
    mode: Literal['insert', 'replace']
    scene_id: str | None = Field(default=None, max_length=100)
    confirm_replace: bool = False


class GenerationProposal(Strict):
    type: Literal['propose_video_generation']
    scene_id: str
    motion_prompt: str = Field(min_length=3, max_length=2000)
    model_id: Literal['wan2.2-ti2v-5b'] = MODEL_ID
    frames: Literal[49, 81, 121] = 121
    resolution: Literal['640x352', '1280x704', '704x1280'] = '1280x704'
    seed: int = Field(default=0, ge=0, le=2**53-1)


class UseGeneratedClip(Strict):
    type: Literal['use_generated_clip']
    job_id: str
    scene_id: str
