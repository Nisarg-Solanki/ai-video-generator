"""Request bodies (validated by Pydantic)."""
from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from backend.services.animation.presets import (ACTIONS, ART_STYLES, CAMERAS, EFFECTS, INTENSITY, MAX_EFFECTS,
                                                MAX_ON_SCREEN, MOODS, SHOTS, TIMES)
from backend.services.renderer.styles import MOTIONS, STYLES, TRANSITIONS


class AnimationSettingsIn(BaseModel):
    art_style: str = "painterly"
    intensity: str = "balanced"

    @field_validator("art_style")
    @classmethod
    def _art(cls, v: str) -> str:
        if v not in ART_STYLES:
            raise ValueError(f"art_style must be one of {', '.join(ART_STYLES)}")
        return v

    @field_validator("intensity")
    @classmethod
    def _int(cls, v: str) -> str:
        if v not in INTENSITY:
            raise ValueError(f"intensity must be one of {', '.join(INTENSITY)}")
        return v


class CharacterOnScreen(BaseModel):
    id: str
    action: str = "idle"

    @field_validator("action")
    @classmethod
    def _act(cls, v: str) -> str:
        if v not in ACTIONS:
            raise ValueError("unknown action")
        return v


class DirectionIn(BaseModel):
    """A scene's animation direction as edited on the Scenes page."""
    characters: list[CharacterOnScreen] = Field(default_factory=list, max_length=MAX_ON_SCREEN)
    place: str = ""
    time: str = "day"
    mood: str = "calm"
    effects: list[str] = Field(default_factory=list, max_length=MAX_EFFECTS)
    camera: str = "push_in"
    shot: str = "wide"

    @model_validator(mode="after")
    def _check(self) -> "DirectionIn":
        for name, value, allowed in (("time", self.time, TIMES), ("mood", self.mood, MOODS),
                                     ("camera", self.camera, CAMERAS), ("shot", self.shot, SHOTS)):
            if value not in allowed:
                raise ValueError(f"unknown {name} '{value}'")
        bad = [e for e in self.effects if e not in EFFECTS]
        if bad:
            raise ValueError(f"unknown effect '{bad[0]}'")
        ids = [c.id for c in self.characters]
        if len(ids) != len(set(ids)):
            raise ValueError("a character can only appear once per scene")
        return self


class ArtUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=120)
    look: Optional[str] = Field(None, min_length=3, max_length=600)


class CharacterCreate(BaseModel):
    kind: Literal["character", "place"] = "character"
    name: str = Field(min_length=1, max_length=120)
    look: str = Field(min_length=3, max_length=600)


class CaptionStyleIn(BaseModel):
    mode: Literal["phrase", "word"] = "phrase"
    position: Literal["bottom", "center", "top"] = "bottom"
    font: str = ""
    size: float = Field(1.0, ge=0.5, le=2.0)
    color: str = ""
    highlight: str = ""
    box: Optional[bool] = None
    uppercase: Optional[bool] = None


class ProjectCreate(BaseModel):
    topic: str = Field("", max_length=500)
    title: str = Field("", max_length=200)
    description: str = Field("", max_length=4000)
    reference_text: str = Field("", max_length=20000)
    input_mode: Literal["topic", "script"] = "topic"
    user_script: str = Field("", max_length=20000)
    duration_target: Literal[60, 120] = 60
    aspect_ratio: Literal["9:16", "16:9", "1:1"] = "16:9"
    style: str = "cinematic"
    language: str = "en"
    voice_id: str = "en_US-lessac-medium"
    speech_rate: float = Field(0.95, ge=0.6, le=1.6)
    music_track: Optional[str] = "auto"
    music_volume: float = Field(0.22, ge=0.0, le=1.0)
    captions_enabled: bool = True
    caption_style: CaptionStyleIn = CaptionStyleIn()
    call_to_action: str = Field("", max_length=200)
    include_intro: bool = True
    include_outro: bool = True
    auto_render: bool = False
    resolution: Optional[Literal[480, 720, 1080]] = None
    fps: Optional[Literal[24, 25, 30]] = None
    video_mode: Literal["traditional", "animated"] = "traditional"
    animation: AnimationSettingsIn = AnimationSettingsIn()
    start: bool = True

    @field_validator("style")
    @classmethod
    def _style(cls, v: str) -> str:
        if v not in STYLES:
            raise ValueError(f"style must be one of {', '.join(STYLES)}")
        return v

    @model_validator(mode="after")
    def _check_input(self) -> "ProjectCreate":
        if self.input_mode == "topic" and not self.topic.strip():
            raise ValueError("Enter a topic or switch to 'I have a script'")
        if self.input_mode == "script" and len(self.user_script.split()) < 15:
            raise ValueError("The script is too short (at least 15 words)")
        return self


class ProjectUpdate(BaseModel):
    title: Optional[str] = Field(None, max_length=200)
    topic: Optional[str] = None
    description: Optional[str] = None
    reference_text: Optional[str] = None
    duration_target: Optional[Literal[60, 120]] = None
    aspect_ratio: Optional[Literal["9:16", "16:9", "1:1"]] = None
    style: Optional[str] = None
    language: Optional[str] = None
    voice_id: Optional[str] = None
    speech_rate: Optional[float] = Field(None, ge=0.6, le=1.6)
    auto_fit_duration: Optional[bool] = None
    music_track: Optional[str] = None
    music_volume: Optional[float] = Field(None, ge=0.0, le=1.0)
    captions_enabled: Optional[bool] = None
    caption_style: Optional[CaptionStyleIn] = None
    call_to_action: Optional[str] = None
    include_intro: Optional[bool] = None
    include_outro: Optional[bool] = None
    resolution: Optional[Literal[480, 720, 1080]] = None
    fps: Optional[Literal[24, 25, 30]] = None
    video_mode: Optional[Literal["traditional", "animated"]] = None
    animation: Optional[AnimationSettingsIn] = None

    @field_validator("style")
    @classmethod
    def _style(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and v not in STYLES:
            raise ValueError(f"style must be one of {', '.join(STYLES)}")
        return v


class ScriptSceneEdit(BaseModel):
    id: str
    narration: str = Field(min_length=1, max_length=3000)


class ScriptUpdate(BaseModel):
    title: Optional[str] = Field(None, max_length=200)
    call_to_action: Optional[str] = None
    scenes: list[ScriptSceneEdit] = []


class SceneUpdate(BaseModel):
    title: Optional[str] = Field(None, max_length=200)
    narration: Optional[str] = Field(None, min_length=1, max_length=3000)
    visual_description: Optional[str] = None
    keywords: Optional[list[str]] = None
    media_type: Optional[Literal["image", "video"]] = None
    text_overlay: Optional[str] = Field(None, max_length=120)
    transition: Optional[str] = None
    transition_duration: Optional[float] = Field(None, ge=0.2, le=1.5)
    motion: Optional[str] = None
    duration_override: Optional[float] = Field(None, ge=0, le=60)
    animation: Optional[DirectionIn] = None

    @field_validator("transition")
    @classmethod
    def _tr(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and v not in TRANSITIONS:
            raise ValueError("unknown transition")
        return v

    @field_validator("motion")
    @classmethod
    def _mo(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and v not in MOTIONS:
            raise ValueError("unknown motion")
        return v


class SceneCreate(BaseModel):
    narration: str = Field(min_length=1, max_length=3000)
    after_scene_id: Optional[str] = None
    title: str = ""
    keywords: list[str] = []


class ReorderIn(BaseModel):
    scene_ids: list[str]


class RegenerateSceneIn(BaseModel):
    rewrite_narration: bool = False
    new_media: bool = True
    rerender: bool = False


class GenerateIn(BaseModel):
    force_script: bool = False
    replan: bool = False


class CandidateIn(BaseModel):
    candidate: dict[str, Any]


class VoicePreviewIn(BaseModel):
    voice_id: str
    text: str = ""
    rate: float = Field(1.0, ge=0.6, le=1.6)


class VoiceInstallIn(BaseModel):
    voice_id: str = Field(pattern=r"^[A-Za-z]{2,3}_[A-Za-z]{2}-[\w]+-(x_low|low|medium|high)$")


class SettingsUpdate(BaseModel):
    values: dict[str, Any]
