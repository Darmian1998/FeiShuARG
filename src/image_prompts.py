from __future__ import annotations

from dataclasses import dataclass


GAME_CONCEPT_STYLE = (
    "polished cinematic game concept art, realistic environmental materials, "
    "cohesive production design, high-detail but not visually cluttered"
)
GAME_IMAGE_CONSTRAINTS = (
    "wide landscape image for Feishu, no readable text, no letters, no logo, "
    "no watermark; when the scene describes people, show the required cast and "
    "preserve named roles, group scale, relative positions, and key props; safe "
    "for all-ages experience and workplace display"
)
GAME_IMAGE_AVOID = (
    "generic stock imagery, busy user-interface overlays, unrelated genre motifs, "
    "empty environments when the story describes an occupied scene, cloned faces, "
    "duplicated limbs, missing key objects, branded symbols, or copied poster layouts"
)


@dataclass(frozen=True)
class ImagePromptSpec:
    asset_type: str
    primary_request: str
    scene_backdrop: str
    subject: str
    composition: str
    lighting_mood: str
    color_palette: str
    materials_textures: str


def render_game_image_prompt(spec: ImagePromptSpec) -> str:
    fields = (
        ("Use case", "stylized-concept"),
        ("Asset type", spec.asset_type),
        ("Primary request", spec.primary_request),
        ("Scene/backdrop", spec.scene_backdrop),
        ("Subject", spec.subject),
        ("Style/medium", GAME_CONCEPT_STYLE),
        ("Composition/framing", spec.composition),
        ("Lighting/mood", spec.lighting_mood),
        ("Color palette", spec.color_palette),
        ("Materials/textures", spec.materials_textures),
        ("Constraints", GAME_IMAGE_CONSTRAINTS),
        ("Avoid", GAME_IMAGE_AVOID),
    )
    return "\n".join(f"{label}: {value.strip()}" for label, value in fields)
