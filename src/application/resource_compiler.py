from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
import logging
import time

from ..config import Settings
from ..model_errors import is_model_usage_limit_error
from ..npc import NPC_EVENT_BEATS, NPC_PROFILES, NpcProfile, resolve_npc
from ..presentation_assets import FREE_WORLD_PRESET_ID
from ..providers.image_generation import (
    GeneratedImage,
    ImageGenerationProvider,
    VolcengineImageGenerationProvider,
)
from ..providers.tts import AudioClip, TTSProvider, create_tts_provider
from ..store import Store
from ..world_schema import GamePlan
from .voice_delivery import voice_asset_cache_key


LOGGER = logging.getLogger(__name__)
MAX_COMPILED_SCENE_IMAGES = 6
MAX_COMPILED_CLUE_IMAGES = 12


@dataclass(frozen=True)
class SpeechAssetSpec:
    cache_key: str
    profile: NpcProfile
    dialogue: str


@dataclass
class CompiledResourceBundle:
    """Temporary generated files awaiting serialized Feishu materialization."""

    scene_images: dict[str, GeneratedImage] = field(default_factory=dict)
    clue_images: dict[str, GeneratedImage] = field(default_factory=dict)
    speech_clips: dict[str, tuple[SpeechAssetSpec, AudioClip]] = field(
        default_factory=dict
    )
    failures: list[str] = field(default_factory=list)
    image_failure_codes: set[str] = field(default_factory=set)
    usage_limited_kinds: set[str] = field(default_factory=set)

    def cleanup(self) -> None:
        for image in [*self.scene_images.values(), *self.clue_images.values()]:
            image.cleanup()
        for _, clip in self.speech_clips.values():
            clip.cleanup()


class GamePlanResourceCompiler:
    """Compile deterministic presentation assets after a GamePlan is validated.

    Model/media requests are independent and run concurrently. Store writes and
    Feishu mutations intentionally remain outside this class so callers can apply
    them in a deterministic serial order.
    """

    def __init__(
        self,
        settings: Settings,
        store: Store,
        *,
        image_provider: ImageGenerationProvider | None = None,
        tts_provider: TTSProvider | None = None,
    ) -> None:
        self.settings = settings
        self.store = store
        self.image_provider = image_provider
        if (
            self.image_provider is None
            and getattr(settings, "ark_image_generation_enabled", False)
        ):
            self.image_provider = VolcengineImageGenerationProvider(settings)
        self.tts_provider = tts_provider
        if self.tts_provider is None and getattr(settings, "tts_enabled", False):
            self.tts_provider = create_tts_provider(settings)

    def compile(
        self,
        plan: GamePlan,
        *,
        owner_open_id: str,
        scene_prompt_builder,
        clue_prompt_builder,
    ) -> CompiledResourceBundle:
        bundle = CompiledResourceBundle()
        tasks: dict[Future, tuple[str, str, object | None]] = {}
        worker_limit = max(
            1,
            min(8, int(getattr(self.settings, "resource_compile_max_workers", 6))),
        )

        image_generation_enabled = (
            plan.preset_id == FREE_WORLD_PRESET_ID
            and getattr(self.settings, "image_enabled", True)
            and plan.image_enabled
            and self.image_provider is not None
        )
        if image_generation_enabled:
            if len(plan.locations) > MAX_COMPILED_SCENE_IMAGES:
                raise RuntimeError("GamePlan 场景图片数量超过资源编译预算")
            if len(plan.clues) > MAX_COMPILED_CLUE_IMAGES:
                raise RuntimeError("GamePlan 线索图片数量超过资源编译预算")

        speech_specs = self._speech_specs(plan)
        task_count = (
            (len(plan.locations) + len(plan.clues) if image_generation_enabled else 0)
            + (len(speech_specs) if self.tts_provider is not None else 0)
        )
        if task_count == 0:
            return bundle

        started_at = time.monotonic()
        active_workers = min(worker_limit, task_count)
        LOGGER.info(
            "resource_compile.start title=%s tasks=%s workers=%s scenes=%s clues=%s speech=%s",
            plan.title,
            task_count,
            active_workers,
            len(plan.locations) if image_generation_enabled else 0,
            len(plan.clues) if image_generation_enabled else 0,
            len(speech_specs) if self.tts_provider is not None else 0,
        )

        with ThreadPoolExecutor(
            max_workers=active_workers,
            thread_name_prefix="feishuarg-assets",
        ) as executor:
            if image_generation_enabled:
                for location in plan.locations:
                    future = executor.submit(
                        self.image_provider.generate,
                        scene_prompt_builder(plan, location),
                        purpose=f"scene-{location.id}",
                    )
                    tasks[future] = ("scene", location.id, None)
                for clue in plan.clues:
                    future = executor.submit(
                        self.image_provider.generate,
                        clue_prompt_builder(plan, clue),
                        purpose=f"clue-{clue.id.lower()}",
                    )
                    tasks[future] = ("clue", clue.id, None)
            if self.tts_provider is not None:
                for spec in speech_specs:
                    future = executor.submit(
                        self.tts_provider.synthesize,
                        spec.profile,
                        spec.dialogue,
                    )
                    tasks[future] = ("speech", spec.cache_key, spec)

            for future in as_completed(tasks):
                kind, asset_id, speech_spec = tasks[future]
                try:
                    result = future.result()
                except Exception as exc:
                    failure = f"{kind}:{asset_id}:{exc}"
                    bundle.failures.append(failure)
                    if kind in {"scene", "clue"}:
                        error_code = getattr(exc, "code", None)
                        if error_code:
                            bundle.image_failure_codes.add(str(error_code))
                    if is_model_usage_limit_error(exc):
                        bundle.usage_limited_kinds.add(kind)
                    LOGGER.warning(
                        "GamePlan 资源编译任务失败，当前资源将独立降级：kind=%s asset_id=%s error=%s",
                        kind,
                        asset_id,
                        exc,
                    )
                    continue
                if kind == "scene":
                    bundle.scene_images[asset_id] = result
                    self._record_image_usage(
                        owner_open_id, result, purpose=f"precompile_scene_{asset_id}"
                    )
                elif kind == "clue":
                    bundle.clue_images[asset_id] = result
                    self._record_image_usage(
                        owner_open_id, result, purpose=f"precompile_clue_{asset_id.lower()}"
                    )
                else:
                    bundle.speech_clips[asset_id] = (speech_spec, result)
        LOGGER.info(
            "resource_compile.complete title=%s scenes=%s clues=%s speech=%s failures=%s elapsed_ms=%s",
            plan.title,
            len(bundle.scene_images),
            len(bundle.clue_images),
            len(bundle.speech_clips),
            len(bundle.failures),
            int((time.monotonic() - started_at) * 1000),
        )
        return bundle

    def _record_image_usage(
        self,
        owner_open_id: str,
        image: GeneratedImage,
        *,
        purpose: str,
    ) -> None:
        try:
            self.store.record_llm_usage(
                owner_open_id=owner_open_id,
                draft_id=None,
                agent_name="ImageGenerationProvider",
                purpose=purpose,
                model_name=image.model,
                input_tokens=0,
                output_tokens=image.output_tokens,
                total_tokens=image.total_tokens,
            )
        except Exception:
            # Usage accounting must not discard an otherwise valid generated asset.
            LOGGER.exception("记录资源编译用量失败：purpose=%s", purpose)

    def _speech_specs(self, plan: GamePlan) -> list[SpeechAssetSpec]:
        if (
            not getattr(self.settings, "tts_enabled", False)
            or not plan.voice_enabled
        ):
            return []
        presentation = plan.presentation
        opening_profile = resolve_npc(
            presentation.opening_speaker_id,
            scene_id=presentation.scene_id,
            visibility="public",
            available_knowledge={"public_state"},
        )
        opening_dialogue = (
            f"{plan.public_intro}\n\n{plan.group_broadcast}"
            if plan.player_count == 1
            else plan.public_intro
        )
        pairs: list[tuple[NpcProfile, str]] = [(opening_profile, opening_dialogue)]
        if plan.player_count > 1:
            broadcast_profile = resolve_npc(
                presentation.broadcast_speaker_id,
                scene_id=presentation.scene_id,
                visibility="public",
                available_knowledge={"public_state"},
            )
            pairs.append((broadcast_profile, plan.group_broadcast))

        for beat in NPC_EVENT_BEATS.get(plan.preset_id, {}).values():
            speaker_id = {
                "opening": presentation.opening_speaker_id,
                "broadcast": presentation.broadcast_speaker_id,
            }.get(beat["speaker"], beat["speaker"])
            profile = NPC_PROFILES.get(speaker_id)
            if profile is not None:
                pairs.append((profile, beat["text"]))

        unique: dict[str, SpeechAssetSpec] = {}
        for profile, dialogue in pairs:
            cache_key = voice_asset_cache_key(self.settings, profile, dialogue)
            unique.setdefault(
                cache_key,
                SpeechAssetSpec(
                    cache_key=cache_key,
                    profile=profile,
                    dialogue=dialogue,
                ),
            )
        return list(unique.values())
