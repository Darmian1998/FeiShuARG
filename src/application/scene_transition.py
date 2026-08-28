from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path

from ..cards import build_scene_arrival_card
from ..config import Settings
from ..feishu import FeishuGateway
from ..presentation_assets import (
    LOCATION_SCENE_IMAGE_ASSETS,
)
from ..providers.image_generation import (
    ImageGenerationProvider,
)
from ..scene_language import normalize_scene_text, resolve_scene_name
from ..store import Store
from ..world_schema import ActionType, GamePlan, LocationPlan
from .runtime_affordances import RuntimeAffordanceService


LOGGER = logging.getLogger(__name__)
NEXT_SCENE_MARKERS = (
    "下一场景",
    "下一个场景",
    "继续前进",
    "继续剧情",
    "进入下一幕",
    "去下一个地方",
)
FOLLOWUP_ACTION_MARKERS = (
    "调查",
    "查看",
    "检查",
    "搜索",
    "读取",
    "调取",
    "核对",
    "比对",
    "分析",
    "播放",
    "定位",
    "回应",
    "看看",
    "公开",
    "分享",
    "选择",
    "决定",
)


@dataclass(frozen=True)
class SceneTransitionResult:
    handled: bool
    text: str | None = None
    card: dict | None = None
    scene_id: str | None = None
    scene_name: str | None = None
    image_generated: bool = False
    image_reused: bool = False
    image_bundled: bool = False
    followup_requested: bool = False


class SceneTransitionService:
    def __init__(
        self,
        settings: Settings,
        store: Store,
        gateway: FeishuGateway,
        *,
        image_provider: ImageGenerationProvider | None = None,
    ) -> None:
        self.settings = settings
        self.store = store
        self.gateway = gateway
        # Kept as an injectable compatibility seam for callers/tests. Runtime scene
        # transitions no longer invoke image generation; assets come from deployment.
        self.image_provider = image_provider

    def try_transition(
        self,
        open_id: str,
        user_message: str,
        *,
        image_receive_id_type: str = "open_id",
        image_receive_id: str | None = None,
    ) -> SceneTransitionResult:
        context = self.store.private_scene_context(open_id)
        if context is None:
            return SceneTransitionResult(handled=False)
        plan = GamePlan.model_validate(context["game_plan"])

        target = self._resolve_target(
            user_message,
            plan.locations,
            current_scene=context["current_scene"],
        )
        if target is None:
            return SceneTransitionResult(handled=False)
        if target.id == context["current_scene"]:
            description, guidance, next_steps = self._arrival_parts(
                plan, target, context
            )
            guidance_text = guidance + (
                "\n" + "\n".join(f"• {step}" for step in next_steps)
                if next_steps
                else ""
            )
            return SceneTransitionResult(
                handled=True,
                text=(
                    f"你已经在「{target.name}」。\n\n"
                    f"{description}\n\n{guidance_text}"
                ),
                card=build_scene_arrival_card(
                    scene_name=target.name,
                    description=description,
                    guidance=guidance,
                    next_steps=next_steps,
                    action_context={
                        "session_id": context["session_id"],
                        "runtime_version": int(context.get("runtime_version", 0)),
                        "scene_id": target.id,
                    },
                ),
                scene_id=target.id,
                scene_name=target.name,
            )

        action = next(
            (
                item
                for item in plan.actions
                if item.action == ActionType.ENTER and item.target == target.id
            ),
            None,
        )
        if action is None:
            return SceneTransitionResult(
                handled=True,
                text=f"现在还没有通往「{target.name}」的可执行路径。",
            )
        required_clue = action.bindings.get("clue_id")
        if required_clue and required_clue not in self._known_clue_ids(
            plan,
            context["role_id"],
            context.get("runtime"),
        ):
            return SceneTransitionResult(
                handled=True,
                text=f"通往「{target.name}」的条件还没有满足，先继续调查当前线索。",
            )

        self.store.update_player_scene(
            context["session_id"],
            open_id,
            target.id,
        )
        # The scene row is authoritative.  Reload it before deriving the next
        # card so the displayed scene and button context cannot use the old row.
        context = self.store.private_scene_context(open_id) or {
            **context,
            "current_scene": target.id,
        }
        image_key, image_source = self._scene_image(
            plan,
            target,
            session_id=context["session_id"],
        )
        generated = image_source == "ark_generated"
        reused = image_source == "cache"
        bundled = image_source == "bundled_asset"
        if image_key:
            target_receive_id = image_receive_id or open_id
            message_id = self.gateway.send_image_card(
                image_receive_id_type,
                target_receive_id,
                image_key,
                title=f"🎬 {target.name}",
                caption=f"你已抵达「{target.name}」。",
                alt_text=f"{plan.title} 中的{target.name}",
            )
            self.store.record_resource(
                context["session_id"],
                (
                    "single_group_scene_image_message"
                    if image_receive_id_type == "chat_id"
                    else "private_scene_image_message"
                ),
                message_id,
                {
                    "image_key": image_key,
                    "scene_id": target.id,
                    "source": image_source,
                    "recipient": target_receive_id,
                    "visibility": (
                        "single_group"
                        if image_receive_id_type == "chat_id"
                        else "private"
                    ),
                },
            )
        description, guidance, next_steps = self._arrival_parts(
            plan, target, context
        )
        guidance_text = guidance + (
            "\n" + "\n".join(f"• {step}" for step in next_steps)
            if next_steps
            else ""
        )
        arrival_text = (
            f"你进入了「{target.name}」。\n\n{description}\n\n{guidance_text}"
        )
        return SceneTransitionResult(
            handled=True,
            text=arrival_text,
            card=build_scene_arrival_card(
                scene_name=target.name,
                description=description,
                guidance=guidance,
                next_steps=next_steps,
                action_context={
                    "session_id": context["session_id"],
                    "runtime_version": int(context.get("runtime_version", 0)),
                    "scene_id": target.id,
                },
            ),
            scene_id=target.id,
            scene_name=target.name,
            image_generated=generated,
            image_reused=reused,
            image_bundled=bundled,
            followup_requested=self._has_followup_action(user_message),
        )

    @classmethod
    def _has_followup_action(cls, user_message: str) -> bool:
        normalized = normalize_scene_text(user_message)
        return any(marker in normalized for marker in FOLLOWUP_ACTION_MARKERS)

    def _arrival_parts(
        self,
        plan: GamePlan,
        target: LocationPlan,
        context: dict,
    ) -> tuple[str, str, list[str]]:
        description = target.visual_brief.strip() or "新的空间在你面前展开。"
        known = self._known_clue_ids(
            plan,
            context["role_id"],
            context.get("runtime"),
        )
        runtime = context.get("runtime") or {}
        phase = str((runtime.get("state_variables") or {}).get("phase", "act_1"))
        completed_events = set(runtime.get("completed_timed_events") or [])
        investigation = next(
            (
                action
                for action in plan.actions
                if action.action == ActionType.INVESTIGATE
                and action.bindings.get("requires_scene") == target.id
                and action.bindings.get("clue_id") not in known
                and (
                    not action.bindings.get("requires_phase")
                    or action.bindings.get("requires_phase") == phase
                )
                and (
                    not action.bindings.get("requires_clue")
                    or action.bindings.get("requires_clue") in known
                )
                and (
                    not action.bindings.get("requires_event")
                    or action.bindings.get("requires_event") in completed_events
                )
            ),
            None,
        )
        if investigation is not None:
            clue_id = str(investigation.bindings.get("clue_id") or "")
            clue = next((item for item in plan.clues if item.id == clue_id), None)
            next_steps = (
                [
                    str(
                        investigation.bindings.get("player_label")
                        or f"调查《{clue.title}》"
                    )
                ]
                if clue is not None
                else []
            )
            guidance = (
                "这里出现了一项新的调查。"
                if next_steps
                else "可以先从这里最反常的痕迹开始调查。"
            )
        else:
            next_steps = RuntimeAffordanceService().next_steps(
                plan,
                context.get("runtime") or {},
                context["role_id"],
                current_scene=target.id,
            )
            if next_steps:
                guidance = "这里的调查已经完成，可以选择下一步。"
            else:
                guidance = "这里没有遗漏的新线索，先查看上一张行动卡中的当前目标。"
        return description, guidance, next_steps[:4]

    @staticmethod
    def _resolve_target(
        user_message: str,
        locations: list[LocationPlan],
        *,
        current_scene: str,
    ) -> LocationPlan | None:
        normalized = re.sub(r"[\s，,。！？!?、：:]+", "", user_message.lower())
        if any(marker in normalized for marker in NEXT_SCENE_MARKERS):
            current_index = next(
                (
                    index
                    for index, location in enumerate(locations)
                    if location.id == current_scene
                ),
                -1,
            )
            if 0 <= current_index < len(locations) - 1:
                return locations[current_index + 1]
            return None
        id_match = next(
            (
                location
                for location in locations
                if location.id.lower() in normalized
            ),
            None,
        )
        if id_match is not None:
            return id_match
        resolved_name = resolve_scene_name(
            user_message,
            [location.name for location in locations],
        )
        return next(
            (location for location in locations if location.name == resolved_name),
            None,
        )

    @staticmethod
    def _known_clue_ids(
        plan: GamePlan,
        role_id: str,
        runtime: dict | None = None,
    ) -> set[str]:
        if runtime is not None:
            return (
                set(runtime.get("committed_clue_ids") or [])
                | set(runtime.get("public_clue_ids") or [])
                | set(
                    (runtime.get("known_clues_by_role") or {}).get(role_id) or []
                )
            )
        return {
            clue.id
            for clue in plan.clues
            if clue.public or clue.initial_owner_role == role_id
        }

    def _scene_image(
        self,
        plan: GamePlan,
        location: LocationPlan,
        *,
        session_id: str,
    ) -> tuple[str | None, str]:
        if not getattr(self.settings, "image_enabled", True) or not plan.image_enabled:
            return None, "none"
        cached = self._cached_scene_image(session_id, location.id)
        if cached:
            return cached, "cache"

        bundled_path = LOCATION_SCENE_IMAGE_ASSETS.get(plan.preset_id, {}).get(
            location.id
        )
        if bundled_path:
            image_path = Path(__file__).resolve().parents[2] / bundled_path
            if not image_path.is_file():
                LOGGER.error(
                    "固定模板场景图片不存在：preset_id=%s scene_id=%s",
                    plan.preset_id,
                    location.id,
                )
                return None, "none"
            try:
                image_key = self.gateway.upload_message_image(image_path)
                self.store.record_resource(
                    session_id,
                    "scene_image_asset",
                    image_key,
                    {
                        "scene_id": location.id,
                        "source": "bundled_asset",
                        "path": bundled_path,
                    },
                )
                return image_key, "bundled_asset"
            except Exception as exc:
                LOGGER.warning(
                    "固定模板场景图片发送失败：scene_id=%s error=%s",
                    location.id,
                    exc,
                )
                return None, "none"

        # Free-world scene images are compiled immediately after GamePlan validation.
        # A missing cache means that one presentation asset degraded during deployment;
        # gameplay must not block here to retry Seedream synchronously.
        return None, "none"

    def _cached_scene_image(self, session_id: str, scene_id: str) -> str | None:
        for resource in self.store.session_resources(session_id):
            if resource.get("resource_type") != "scene_image_asset":
                continue
            metadata = resource.get("metadata") or {}
            if isinstance(metadata, str):
                try:
                    metadata = json.loads(metadata)
                except ValueError:
                    continue
            if metadata.get("scene_id") == scene_id:
                return resource.get("resource_id")
        return None
