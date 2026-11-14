"""An allowlist of editing data. There are no code, path, or command fields."""
from typing import Annotated, Literal
from pydantic import Field, model_validator
from .schema import Strict, Transform
from .generation.schema import GenerationProposal,UseGeneratedClip

SceneIDs = Annotated[list[Annotated[str, Field(min_length=1, max_length=100)]], Field(min_length=1, max_length=500)]
Seconds = Annotated[float, Field(ge=.1, le=3600)]


class Targets(Strict):
    # Keep the discriminator first in every operation. Ollama's constrained JSON
    # grammar emits properties in schema order, unlike ordinary JSON parsing.
    type: str
    scene_ids: SceneIDs

    @model_validator(mode='after')
    def unique(self):
        if len(set(self.scene_ids)) != len(self.scene_ids):
            raise ValueError('Scene references must be unique')
        return self


class SetDuration(Targets):
    type: Literal['set_scene_duration']
    duration_seconds: Seconds


class SetMotion(Targets):
    type: Literal['set_smart_motion']
    effect: Literal['none', 'zoom_in', 'zoom_out', 'pan_left', 'pan_right']


class SetTransition(Targets):
    type: Literal['set_transition']
    transition: Literal['none', 'fade']
    duration_seconds: float = Field(default=.4, ge=0, le=3)


class DeleteScenes(Targets):
    type: Literal['delete_scenes']


class DuplicateScenes(Targets):
    type: Literal['duplicate_scenes']


class ReorderScenes(Targets):
    type: Literal['reorder_scenes']


class ReplaceSource(Strict):
    type: Literal['replace_source']
    scene_id: str
    media_id: str


class SetProperties(Targets):
    type: Literal['set_scene_properties']
    transform: Transform


class TrimScene(Strict):
    type: Literal['trim_scene']
    scene_id: str
    trim_in: float = Field(ge=0, le=3600)
    duration_seconds: Seconds


class AudioSettings(Strict):
    start: float | None = Field(default=None, ge=0, le=3600)
    trim_in: float | None = Field(default=None, ge=0, le=3600)
    duration: float | None = Field(default=None, gt=0, le=3600)
    volume: float | None = Field(default=None, ge=0, le=1)
    fade_in: float | None = Field(default=None, ge=0, le=10)
    fade_out: float | None = Field(default=None, ge=0, le=10)


class SetAudio(Strict):
    type: Literal['set_audio_settings']
    clip_id: str
    settings: AudioSettings


class MatchMusic(Strict):
    type: Literal['match_music_duration']


class AddScene(Strict):
    type: Literal['add_scene']
    media_id: str
    duration_seconds: Seconds = 4


class AddAudio(Strict):
    type: Literal['add_audio']
    media_id: str


class UndoAI(Strict):
    type: Literal['undo_last_ai_edit']


Operation = Annotated[
    SetDuration | SetMotion | SetTransition | DeleteScenes | DuplicateScenes |
    ReorderScenes | ReplaceSource | SetProperties | TrimScene | SetAudio |
    MatchMusic | AddScene | AddAudio | UndoAI | GenerationProposal | UseGeneratedClip,
    Field(discriminator='type'),
]


class DirectorReply(Strict):
    kind: Literal['plan', 'clarification', 'unsupported', 'generation']
    message: str = Field(min_length=1, max_length=2000)
    operations: list[Operation] = Field(default_factory=list, max_length=100)

    @model_validator(mode='after')
    def plan_shape(self):
        if (self.kind in {'plan','generation'}) != bool(self.operations):
            raise ValueError('Only a plan can contain operations; a plan must contain at least one')
        if any(isinstance(op, UndoAI) for op in self.operations) and len(self.operations) != 1:
            raise ValueError('Undo must be the only operation in a plan')
        generation_ops=[op for op in self.operations if isinstance(op,GenerationProposal)]
        if (self.kind=='generation') != bool(generation_ops) or (generation_ops and len(self.operations)!=1):
            raise ValueError('A generation proposal must be the only operation and use kind=generation')
        return self


class DirectorInstruction(Strict):
    instruction: str = Field(min_length=1, max_length=4000)
    revision: int = Field(ge=0)
    selected_scene_id: str | None = Field(default=None, max_length=100)
    allow_remote: bool = False
    max_cost_usd: float | None = Field(default=None, gt=0, le=100)
    request_id: str | None = Field(default=None,min_length=1,max_length=100)


class ApprovePlan(Strict):
    revision: int = Field(ge=0)
    confirm_destructive: bool = False
