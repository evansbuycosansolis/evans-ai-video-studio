from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator

class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False, strict=True)

class Transform(Strict):
    fit: Literal['contain', 'cover'] = 'contain'
    zoom: float = Field(1, ge=1, le=2)

class Transition(Strict):
    type: Literal['none', 'fade'] = 'none'
    duration: float = Field(.4, ge=0, le=3)

class Scene(Strict):
    id: str = Field(min_length=1, max_length=100)
    media_id: str
    start: float = Field(0, ge=0)
    duration: float = Field(4, ge=.1, le=3600)
    trim_in: float = Field(0, ge=0, le=3600)
    animation: Literal['none', 'zoom_in', 'zoom_out', 'pan_left', 'pan_right'] = 'none'
    transform: Transform = Field(default_factory=Transform)
    transition: Transition = Field(default_factory=Transition)

class AudioClip(Strict):
    id: str
    media_id: str
    start: float = Field(0, ge=0, le=3600)
    trim_in: float = Field(0, ge=0, le=3600)
    duration: float = Field(gt=0, le=3600)
    volume: float = Field(1, ge=0, le=1)
    fade_in: float = Field(0, ge=0, le=10)
    fade_out: float = Field(0, ge=0, le=10)

class Timeline(Strict):
    version: Literal[1] = 1
    aspect: Literal['16:9'] = '16:9'
    scenes: list[Scene] = Field(default_factory=list, max_length=500)
    audio: list[AudioClip] = Field(default_factory=list, max_length=16)

    @model_validator(mode='after')
    def canonical(self):
        ids = [x.id for x in [*self.scenes, *self.audio]]
        if len(ids) != len(set(ids)): raise ValueError('Clip IDs must be unique')
        position = 0.
        for scene in self.scenes:
            scene.start = position
            position += scene.duration
        if position > 3600: raise ValueError('Timeline maximum is one hour')
        if any(a.start + a.duration > 3600 for a in self.audio): raise ValueError('Audio maximum is one hour')
        return self

class SaveTimeline(Strict):
    revision: int = Field(ge=0)
    timeline: Timeline
    description: str = Field(default='Manual edit', min_length=1, max_length=500)
    plan_id: str | None = Field(default=None, max_length=100)

class ProjectInput(Strict):
    name: str = Field(min_length=1, max_length=120)

class ExportSettings(Strict):
    resolution: Literal['720p', '1080p'] = '720p'
    fps: Literal[24, 25, 30, 60] = 30
