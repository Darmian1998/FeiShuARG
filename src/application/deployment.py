from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from ..cards import (
    build_game_host_welcome_card,
    build_opening_choice_card,
    build_role_card,
)
from ..config import Settings
from ..feishu import FeishuGateway
from ..model_errors import friendly_usage_limit_message
from ..image_prompts import ImagePromptSpec, render_game_image_prompt
from ..npc import resolve_npc
from ..presentation_assets import (
    CLUE_IMAGE_ASSETS,
    FREE_WORLD_PRESET_ID,
    LOCATION_SCENE_IMAGE_ASSETS,
    SCENE_IMAGE_ASSETS,
)
from ..providers.image_generation import (
    GeneratedImage,
    ImageGenerationProvider,
    VolcengineImageGenerationProvider,
)
from ..providers.tts import TTSProvider
from ..store import Player, Store
from ..world_schema import GamePlan
from .voice_delivery import VoiceDeliveryService
from .runtime_affordances import RuntimeAffordanceService
from .resource_compiler import CompiledResourceBundle, GamePlanResourceCompiler


CLUE_IMAGE_ROOT = Path(__file__).resolve().parents[2] / "assets" / "images" / "clues"
LOGGER = logging.getLogger(__name__)


def role_card_world_name(plan: GamePlan) -> str:
    """Read explicit metadata first and keep historical plans presentable."""
    if plan.world_name:
        return plan.world_name
    title = plan.title.strip()
    for separator in ("：", ":", "——", "—"):
        if separator in title:
            candidate = title.split(separator, 1)[0].strip()
            if len(candidate) >= 2:
                return candidate
    return title


def build_game_chat_title(plan: GamePlan) -> str:
    play_mode = "单人游戏" if plan.player_count == 1 else "多人游戏"
    world_name = role_card_world_name(plan).strip()
    decorated_name = (
        world_name
        if world_name.startswith("《") and "》" in world_name
        else f"《{world_name}》"
    )
    return f"🎭 飞书剧本杀{play_mode}：{decorated_name}"


def build_clue_document_args(
    clue,
    *,
    image_enabled: bool,
    private_clue: bool = True,
    fallback_image_asset: str | None = None,
    generated_image_path: Path | None = None,
) -> dict:
    document = clue.document
    args = {
        "title": clue.title,
        "content": clue.content,
        "source": "私人线索记录" if private_clue else "调查记录",
        "sections": [
            {"heading": "发现内容", "body": clue.content},
            {
                "heading": "调查提醒",
                "body": (
                    "把这份记录与你的角色目标和当前场景对照，"
                    "留意能够验证它的对象、地点或行动。"
                ),
            },
        ],
        "closing_note": (
            "这份线索目前只对你开放。"
            if private_clue
            else "这份记录已经进入当前单人世界。"
        ),
        "image_path": None,
    }
    if document is not None:
        args.update(
            source=document.source,
            sections=[section.model_dump() for section in document.sections],
            closing_note=document.closing_note,
        )
    image_asset = (
        document.image_asset
        if document is not None and document.image_asset
        else fallback_image_asset
    )
    if image_enabled and generated_image_path is not None:
        if not generated_image_path.is_file():
            raise RuntimeError("动态线索图片不存在")
        args["image_path"] = generated_image_path
    elif image_enabled and image_asset:
        image_path = CLUE_IMAGE_ROOT / image_asset
        if not image_path.is_file():
            raise RuntimeError(f"线索图片不存在：{image_asset}")
        args["image_path"] = image_path
    return args


def build_clue_card_summary(clue) -> str:
    """Keep chat cards as compact entry points; the document owns evidence details."""
    if clue.id == "C00":
        return "这份行动记录已经交到你手里。打开档案，先看清自己能查什么。"
    source = clue.document.source if clue.document is not None else "当前场景"
    return (
        f"你从「{source}」拿到了这份记录。"
        "证据画面和完整细节已经整理进档案。"
    )


def build_scene_image_prompt(plan: GamePlan, location=None) -> str:
    opening = plan.acts[0].entry_beat if plan.acts else plan.public_intro
    target_location = location or next(
        (
            item
            for item in plan.locations
            if item.id == plan.presentation.scene_id
        ),
        None,
    )
    location_name = target_location.name if target_location else plan.presentation.scene_name
    visual_brief = (
        target_location.visual_brief
        if target_location and target_location.visual_brief
        else opening
    )
    role_context = "; ".join(
        f"{role.name}: {role.public_identity[:180]}" for role in plan.roles
    )
    visible_characters = "; ".join(
        target_location.visible_characters
        if target_location is not None
        else []
    ) or (
        "all named characters and groups explicitly visible in the scene backdrop "
        "or opening context"
    )
    key_objects = "; ".join(
        target_location.key_objects if target_location is not None else []
    ) or "every plot-relevant object explicitly named in the scene or opening"
    return render_game_image_prompt(
        ImagePromptSpec(
            asset_type="populated cinematic game scene for a Feishu alternate-reality game",
            primary_request=(
                f"Create the complete story moment for scene '{location_name}', not an "
                f"empty environment. "
                f"World: {plan.title}. Premise: {plan.premise[:420]}."
            ),
            scene_backdrop=f"{visual_brief[:500]}; opening context: {opening[:360]}",
            subject=(
                f"Required visible cast: {visible_characters}. Player-role reference: "
                f"{role_context}. Required key objects: {key_objects}. Render every "
                "explicitly mentioned person or group; preserve singular/plural counts, "
                "social hierarchy, relative positions, clothing distinctions, expressions, "
                "and interaction with the key objects. Do not replace a populated scene "
                "with architecture alone"
            ),
            composition=(
                "wide 16:9 ensemble story shot, readable foreground, midground, and "
                "background groups; keep the protagonist and named NPCs visually distinct, "
                "with enough full or half figures to make the stated attendance obvious"
            ),
            lighting_mood=(
                "derive lighting from the world and scene description; mysterious, "
                "investigative, inviting, and restrained"
            ),
            color_palette=(
                "derive a deliberate palette from the scene setting and preserve visual "
                "continuity with the same game world"
            ),
            materials_textures=(
                "make the era and location legible through specific surfaces, weathering, "
                "atmosphere, and physical evidence"
            ),
        )
    )


def build_clue_image_prompt(plan: GamePlan, clue) -> str:
    return render_game_image_prompt(
        ImagePromptSpec(
            asset_type="landscape evidence image for a private Feishu clue document",
            primary_request=(
                f"Visualize clue '{clue.title}' from world '{plan.title}'. "
                f"Clue meaning: {clue.content[:700]}."
            ),
            scene_backdrop=f"World premise: {plan.premise[:420]}",
            subject=(
                "investigable objects, traces, map fragments, records, or environmental "
                "evidence that communicates the clue without written exposition"
            ),
            composition=(
                "wide 16:9 evidence tableau or environmental close shot, one clear focal "
                "clue, supporting details, suitable for embedding in a document"
            ),
            lighting_mood=(
                "secretive investigative lighting, intriguing and restrained; match the "
                "same world's atmosphere"
            ),
            color_palette=(
                "reuse the world scene's dominant colors with one controlled accent on "
                "the important evidence"
            ),
            materials_textures=(
                "use era-appropriate physical materials and tactile evidence surfaces; "
                "avoid abstract empty decoration"
            ),
        )
    )


@dataclass(frozen=True)
class DeploymentResult:
    session_id: str
    chat_id: str
    document_id: str
    document_url: str
    media_notice: str | None = None


@dataclass(frozen=True)
class PreparedSceneAsset:
    image_key: str
    source: str
    model: str | None = None


@dataclass(frozen=True)
class PreparedClueDocument:
    document_id: str
    document_url: str


def build_media_notice(bundle: CompiledResourceBundle) -> str | None:
    notices: list[str] = []
    if bundle.usage_limited_kinds.intersection({"scene", "clue"}):
        notices.append(friendly_usage_limit_message("image"))
    if "speech" in bundle.usage_limited_kinds:
        notices.append(friendly_usage_limit_message("voice"))
    return "\n\n".join(notices) or None


class WorldDeploymentService:
    def __init__(
        self,
        settings: Settings,
        store: Store,
        gateway: FeishuGateway | None = None,
        tts_provider: TTSProvider | None = None,
        image_provider: ImageGenerationProvider | None = None,
    ) -> None:
        self.settings = settings
        self.store = store
        self.gateway = gateway or FeishuGateway(settings)
        self.tts_provider = tts_provider
        self.image_provider = image_provider
        if (
            self.image_provider is None
            and getattr(settings, "ark_image_generation_enabled", False)
        ):
            self.image_provider = VolcengineImageGenerationProvider(settings)
        self.voice_delivery = VoiceDeliveryService(
            settings,
            store,
            self.gateway,
            provider=tts_provider,
        )
        self.resource_compiler = GamePlanResourceCompiler(
            settings,
            store,
            image_provider=self.image_provider,
            tts_provider=tts_provider,
        )

    def _attach_npc_voice(
        self,
        session_id: str,
        card_message_id: str,
        profile,
        dialogue: str,
    ) -> None:
        self.voice_delivery.attach(
            session_id=session_id,
            card_message_id=card_message_id,
            profile=profile,
            dialogue=dialogue,
        )

    def _send_npc_moment(
        self,
        *,
        session_id: str,
        chat_id: str,
        profile,
        dialogue: str,
        scene_id: str,
        scene_name: str,
        message_type: str,
    ) -> None:
        message_id = self.gateway.send_npc_card(
            "chat_id",
            chat_id,
            profile,
            dialogue=dialogue,
            scene_name=scene_name,
            visibility="public",
            message_type=message_type,
        )
        self.store.record_resource(
            session_id,
            "npc_card_message",
            message_id,
            {"speaker_id": profile.id, "scene_id": scene_id},
        )
        self._attach_npc_voice(
            session_id,
            message_id,
            profile,
            dialogue,
        )

    def _send_opening_choices(
        self,
        *,
        session_id: str,
        receive_id_type: str,
        receive_id: str,
        plan: GamePlan,
        runtime: dict,
        runtime_version: int,
        role_id: str,
        scene_id: str,
    ) -> None:
        next_steps = RuntimeAffordanceService().next_steps(
            plan,
            runtime,
            role_id,
            current_scene=scene_id,
        )
        if not next_steps:
            return
        message_id = self.gateway.send_card(
            receive_id_type,
            receive_id,
            build_opening_choice_card(
                next_steps=next_steps,
                action_context={
                    "session_id": session_id,
                    "runtime_version": runtime_version,
                    "scene_id": scene_id,
                },
            ),
        )
        self.store.record_resource(
            session_id,
            "opening_choice_card_message",
            message_id,
            {
                "recipient": receive_id,
                "visibility": (
                    "single_group" if receive_id_type == "chat_id" else "private"
                ),
                "role_id": role_id,
            },
        )

    @staticmethod
    def _resource_metadata(resource: dict) -> dict:
        metadata = resource.get("metadata") or {}
        if isinstance(metadata, str):
            try:
                metadata = json.loads(metadata)
            except ValueError:
                return {}
        return dict(metadata)

    def can_replay(self, session_id: str, plan: GamePlan) -> bool:
        resources = [
            item
            for item in self.store.session_resources(session_id)
            if item.get("cleanup_status") == "pending"
        ]
        document_clues = {
            str(self._resource_metadata(item).get("clue_id") or "")
            for item in resources
            if item.get("resource_type") == "docx"
        }
        return {clue.id for clue in plan.clues} <= document_clues

    def _replay_in_place_legacy(
        self,
        session_id: str,
        plan_data: dict,
        player: Player,
        *,
        organizer_open_id: str,
    ) -> DeploymentResult:
        """Replay one single-player session without compiling or recreating assets."""
        plan = GamePlan.model_validate(plan_data)
        if plan.player_count != 1 or player.open_id != organizer_open_id:
            raise RuntimeError("当前资源复用重开只支持单人游戏发起人")
        resources = [
            item
            for item in self.store.session_resources(session_id)
            if item.get("cleanup_status") == "pending"
        ]
        chat = next(
            (item for item in resources if item.get("resource_type") == "chat"),
            None,
        )
        if chat is None:
            raise RuntimeError("原游戏群已经清理，无法直接复用资源")
        chat_id = str(chat["resource_id"])
        if self.gateway.get_chat_user_count(chat_id) != 1:
            raise RuntimeError("单人游戏群成员已经变化，无法原样重开")

        documents: dict[str, str] = {}
        for resource in resources:
            if resource.get("resource_type") != "docx":
                continue
            clue_id = str(self._resource_metadata(resource).get("clue_id") or "")
            if clue_id:
                documents[clue_id] = str(resource["resource_id"])
        initial_clue = next(
            (
                clue
                for clue in plan.clues
                if clue.initial_owner_role == plan.roles[0].id and not clue.public
            ),
            None,
        )
        if initial_clue is None or initial_clue.id not in documents:
            raise RuntimeError("初始线索文档已经清理，无法直接复用资源")

        snapshot = self.store.reset_session_for_replay(
            session_id,
            organizer_open_id,
        )
        runtime = snapshot["runtime_json"]
        runtime_version = int(snapshot["version"])
        for clue_id, document_id in documents.items():
            if clue_id == initial_clue.id:
                continue
            try:
                self.gateway.revoke_document_access(document_id, player.open_id)
            except RuntimeError:
                LOGGER.info(
                    "重开时线索权限已经处于关闭状态：session_id=%s clue_id=%s",
                    session_id,
                    clue_id,
                )

        self.gateway.send_card(
            "chat_id",
            chat_id,
            build_game_host_welcome_card(
                world_title=plan.title,
                single_player=True,
            ),
        )
        opening_asset = next(
            (
                item
                for item in resources
                if item.get("resource_type") == "scene_image_asset"
                and self._resource_metadata(item).get("scene_id")
                == plan.presentation.scene_id
            ),
            None,
        )
        if (
            opening_asset is not None
            and getattr(self.settings, "image_enabled", True)
            and plan.image_enabled
        ):
            metadata = self._resource_metadata(opening_asset)
            message_id = self.gateway.send_image_card(
                "chat_id",
                chat_id,
                str(opening_asset["resource_id"]),
                title=f"🎬 {plan.title} 重新开场",
                caption="沿用上一局已经准备好的场景画面。",
                alt_text=f"{plan.title} 的开场场景图",
            )
            self.store.record_resource(
                session_id,
                "scene_image_message",
                message_id,
                {
                    "image_key": str(opening_asset["resource_id"]),
                    "scene_id": plan.presentation.scene_id,
                    "source": metadata.get("source") or "reused",
                    "model": metadata.get("model"),
                    "replayed": True,
                },
            )

        opening_speaker = resolve_npc(
            plan.presentation.opening_speaker_id,
            scene_id=plan.presentation.scene_id,
            visibility="public",
            available_knowledge={"public_state"},
        )
        self._send_npc_moment(
            session_id=session_id,
            chat_id=chat_id,
            profile=opening_speaker,
            dialogue=f"{plan.public_intro}\n\n{plan.group_broadcast}",
            scene_id=plan.presentation.scene_id,
            scene_name=plan.presentation.scene_name,
            message_type="game_opening",
        )
        role = plan.roles[0]
        self.gateway.send_card(
            "chat_id",
            chat_id,
            build_role_card(
                world_title=role_card_world_name(plan),
                role_name=role.name,
                public_identity=role.public_identity,
                secret=role.secret,
                goal=role.goal,
                starting_scene=plan.acts[0].entry_beat,
                private_role=False,
            ),
        )
        initial_document_id = documents[initial_clue.id]
        initial_document_url = self.gateway.get_document_url(initial_document_id)
        clue_message_id = self.gateway.send_document_clue_card(
            "chat_id",
            chat_id,
            title=initial_clue.title,
            document_url=initial_document_url,
            summary=build_clue_card_summary(initial_clue),
            private_clue=False,
        )
        self.store.record_resource(
            session_id,
            "clue_card_message",
            clue_message_id,
            {
                "clue_id": initial_clue.id,
                "document_id": initial_document_id,
                "recipient": chat_id,
                "visibility": "single_group",
                "replayed": True,
            },
        )
        self._send_opening_choices(
            session_id=session_id,
            receive_id_type="chat_id",
            receive_id=chat_id,
            plan=plan,
            runtime=runtime,
            runtime_version=runtime_version,
            role_id=role.id,
            scene_id=plan.presentation.scene_id,
        )
        return DeploymentResult(
            session_id=session_id,
            chat_id=chat_id,
            document_id=initial_document_id,
            document_url=initial_document_url,
        )

    def replay(
        self,
        source_session_id: str,
        plan_data: dict,
        player: Player,
        *,
        organizer_open_id: str,
    ) -> DeploymentResult:
        """Create a fresh game group while reusing compiled media and documents."""
        plan = GamePlan.model_validate(plan_data)
        if plan.player_count != 1 or player.open_id != organizer_open_id:
            raise RuntimeError("当前资源复用重开只支持单人游戏发起人")
        source_resources = [
            item
            for item in self.store.session_resources(source_session_id)
            if item.get("cleanup_status") == "pending"
        ]
        documents: dict[str, str] = {}
        for resource in source_resources:
            if resource.get("resource_type") != "docx":
                continue
            clue_id = str(self._resource_metadata(resource).get("clue_id") or "")
            if clue_id:
                documents[clue_id] = str(resource["resource_id"])
        if not {clue.id for clue in plan.clues} <= set(documents):
            raise RuntimeError("上一局的线索文档不完整，不能无损复用")

        initial_clue = next(
            (
                clue
                for clue in plan.clues
                if clue.initial_owner_role == plan.roles[0].id and not clue.public
            ),
            None,
        )
        if initial_clue is None:
            raise RuntimeError("GamePlan 缺少初始行动线索")
        source_chat = next(
            (
                item
                for item in source_resources
                if item.get("resource_type") == "chat"
            ),
            None,
        )
        target_session_id = uuid4().hex
        target_chat_id = ""
        self.store.create_session(
            target_session_id,
            organizer_open_id,
            plan.title,
            plan.model_dump(mode="json"),
        )
        try:
            self.store.assign_session_player(
                target_session_id,
                player.open_id,
                plan.roles[0].id,
                plan.presentation.scene_id,
            )
            target_chat_id = self.gateway.create_chat(
                build_game_chat_title(plan),
                [player.open_id],
                single_player=True,
            )
            self.store.record_resource(
                target_session_id,
                "chat",
                target_chat_id,
                {"temporary": True, "replayed_from": source_session_id},
            )
            self.store.transfer_replay_resources(
                source_session_id,
                target_session_id,
            )
            snapshot = self.store.session_runtime_snapshot(target_session_id)
            runtime = snapshot["runtime_json"]
            runtime_version = int(snapshot["version"])

            for clue_id, document_id in documents.items():
                if clue_id == initial_clue.id:
                    continue
                try:
                    self.gateway.revoke_document_access(document_id, player.open_id)
                except RuntimeError:
                    LOGGER.info(
                        "重开时线索权限已经关闭：source_session_id=%s clue_id=%s",
                        source_session_id,
                        clue_id,
                    )

            host_message_id = self.gateway.send_card(
                "chat_id",
                target_chat_id,
                build_game_host_welcome_card(
                    world_title=plan.title,
                    single_player=True,
                ),
            )
            self.store.record_resource(
                target_session_id,
                "host_card_message",
                host_message_id,
                {
                    "visibility": "public",
                    "speaker": "ai_host",
                    "replayed": True,
                },
            )
            opening_asset = next(
                (
                    item
                    for item in source_resources
                    if item.get("resource_type") == "scene_image_asset"
                    and self._resource_metadata(item).get("scene_id")
                    == plan.presentation.scene_id
                ),
                None,
            )
            if (
                opening_asset is not None
                and getattr(self.settings, "image_enabled", True)
                and plan.image_enabled
            ):
                metadata = self._resource_metadata(opening_asset)
                image_message_id = self.gateway.send_image_card(
                    "chat_id",
                    target_chat_id,
                    str(opening_asset["resource_id"]),
                    title=f"🎬 {plan.title} 场景画面",
                    caption="沿用已经准备好的场景画面。",
                    alt_text=f"{plan.title} 的开场场景图",
                )
                self.store.record_resource(
                    target_session_id,
                    "scene_image_message",
                    image_message_id,
                    {
                        "image_key": str(opening_asset["resource_id"]),
                        "scene_id": plan.presentation.scene_id,
                        "source": metadata.get("source") or "reused",
                        "model": metadata.get("model"),
                        "replayed": True,
                    },
                )

            opening_speaker = resolve_npc(
                plan.presentation.opening_speaker_id,
                scene_id=plan.presentation.scene_id,
                visibility="public",
                available_knowledge={"public_state"},
            )
            self._send_npc_moment(
                session_id=target_session_id,
                chat_id=target_chat_id,
                profile=opening_speaker,
                dialogue=f"{plan.public_intro}\n\n{plan.group_broadcast}",
                scene_id=plan.presentation.scene_id,
                scene_name=plan.presentation.scene_name,
                message_type="game_opening",
            )
            role = plan.roles[0]
            self.gateway.send_card(
                "chat_id",
                target_chat_id,
                build_role_card(
                    world_title=role_card_world_name(plan),
                    role_name=role.name,
                    public_identity=role.public_identity,
                    secret=role.secret,
                    goal=role.goal,
                    starting_scene=plan.acts[0].entry_beat,
                    private_role=False,
                ),
            )
            initial_document_id = documents[initial_clue.id]
            initial_document_url = self.gateway.get_document_url(initial_document_id)
            clue_message_id = self.gateway.send_document_clue_card(
                "chat_id",
                target_chat_id,
                title=initial_clue.title,
                document_url=initial_document_url,
                summary=build_clue_card_summary(initial_clue),
                private_clue=False,
            )
            self.store.record_resource(
                target_session_id,
                "clue_card_message",
                clue_message_id,
                {
                    "clue_id": initial_clue.id,
                    "document_id": initial_document_id,
                    "recipient": target_chat_id,
                    "visibility": "single_group",
                    "replayed": True,
                },
            )
            self._send_opening_choices(
                session_id=target_session_id,
                receive_id_type="chat_id",
                receive_id=target_chat_id,
                plan=plan,
                runtime=runtime,
                runtime_version=runtime_version,
                role_id=role.id,
                scene_id=plan.presentation.scene_id,
            )
            self.store.set_session_status(target_session_id, "running")
            self.store.mark_session_restarted(source_session_id)

            if source_chat is not None:
                try:
                    self.gateway.delete_chat(str(source_chat["resource_id"]))
                    for resource in self.store.session_resources(source_session_id):
                        if resource.get("cleanup_status") == "pending":
                            self.store.mark_resource_cleaned(resource["id"], "cleaned")
                except RuntimeError:
                    LOGGER.exception(
                        "新群已经创建，但旧游戏群未能自动解散：session_id=%s",
                        source_session_id,
                    )
            return DeploymentResult(
                session_id=target_session_id,
                chat_id=target_chat_id,
                document_id=initial_document_id,
                document_url=initial_document_url,
            )
        except Exception:
            self.store.set_session_status(target_session_id, "cleanup_failed")
            raise

    def _materialize_scene_assets(
        self,
        session_id: str,
        plan: GamePlan,
        bundle: CompiledResourceBundle,
    ) -> dict[str, PreparedSceneAsset]:
        prepared: dict[str, PreparedSceneAsset] = {}
        for location in plan.locations:
            generated = bundle.scene_images.get(location.id)
            image_path: Path | None = None
            source = "none"
            model: str | None = None
            if generated is not None:
                image_path = generated.path
                source = "ark_generated"
                model = generated.model
            else:
                bundled_path = LOCATION_SCENE_IMAGE_ASSETS.get(
                    plan.preset_id, {}
                ).get(location.id)
                if bundled_path:
                    image_path = Path(__file__).resolve().parents[2] / bundled_path
                    source = "bundled_asset"
                elif (
                    plan.preset_id == FREE_WORLD_PRESET_ID
                    and location.id == plan.presentation.scene_id
                ):
                    image_path = Path(
                        SCENE_IMAGE_ASSETS[FREE_WORLD_PRESET_ID]
                    )
                    if not image_path.is_absolute():
                        image_path = Path(__file__).resolve().parents[2] / image_path
                    source = "neutral_fallback"
            if image_path is None or not image_path.is_file():
                continue
            try:
                image_key = self.gateway.upload_message_image(image_path)
                self.store.record_resource(
                    session_id,
                    "scene_image_asset",
                    image_key,
                    {
                        "scene_id": location.id,
                        "source": source,
                        "model": model,
                        "precompiled": True,
                    },
                )
                prepared[location.id] = PreparedSceneAsset(
                    image_key=image_key,
                    source=source,
                    model=model,
                )
            except Exception as exc:
                LOGGER.warning(
                    "预编译场景图上传失败，文字游戏仍可继续：scene_id=%s error=%s",
                    location.id,
                    exc,
                )
        return prepared

    def _materialize_audio_assets(
        self,
        session_id: str,
        bundle: CompiledResourceBundle,
    ) -> None:
        for cache_key, (spec, clip) in bundle.speech_clips.items():
            try:
                file_key = self.gateway.upload_audio(clip.path, clip.duration_ms)
                self.store.record_resource(
                    session_id,
                    "npc_audio_asset",
                    file_key,
                    {
                        "cache_key": cache_key,
                        "speaker_id": spec.profile.id,
                        "voice_key": spec.profile.voice.voice_key,
                        "tts_provider": getattr(self.settings, "tts_provider", "custom"),
                        "duration_ms": clip.duration_ms,
                        "source": "precompiled",
                    },
                )
            except Exception as exc:
                LOGGER.warning(
                    "预编译 NPC 语音上传失败，将在实际发言时降级重试：speaker_id=%s error=%s",
                    spec.profile.id,
                    exc,
                )

    def _create_clue_document(
        self,
        session_id: str,
        plan: GamePlan,
        clue,
        *,
        generated_image: GeneratedImage | None,
        precompiled: bool,
    ) -> PreparedClueDocument:
        clue_document_args = build_clue_document_args(
            clue,
            image_enabled=(self.settings.image_enabled and plan.image_enabled),
            private_clue=plan.player_count > 1,
            fallback_image_asset=CLUE_IMAGE_ASSETS.get(plan.preset_id),
            generated_image_path=(generated_image.path if generated_image else None),
        )
        image_source = (
            "ark_generated"
            if generated_image is not None
            else (
                "bundled_asset"
                if clue_document_args.get("image_path") is not None
                else "none"
            )
        )
        document_id = self.gateway.create_document(**clue_document_args)
        self.store.record_resource(
            session_id,
            "docx",
            document_id,
            {
                "temporary": True,
                "clue_id": clue.id,
                "precompiled": precompiled,
                "image_source": image_source,
                "image_model": generated_image.model if generated_image else None,
            },
        )
        return PreparedClueDocument(
            document_id=document_id,
            document_url=self.gateway.get_document_url(document_id),
        )

    def _precreate_clue_documents(
        self,
        session_id: str,
        plan: GamePlan,
        bundle: CompiledResourceBundle,
    ) -> dict[str, PreparedClueDocument]:
        prepared: dict[str, PreparedClueDocument] = {}
        for clue in plan.clues:
            try:
                prepared[clue.id] = self._create_clue_document(
                    session_id,
                    plan,
                    clue,
                    generated_image=bundle.clue_images.get(clue.id),
                    precompiled=True,
                )
            except Exception as exc:
                LOGGER.warning(
                    "预创建线索文档失败，将在首次交付时使用文字兜底：clue_id=%s error=%s",
                    clue.id,
                    exc,
                )
        return prepared

    def deploy(
        self,
        plan_data: dict,
        players: list[Player],
        *,
        organizer_open_id: str,
    ) -> DeploymentResult:
        plan = GamePlan.model_validate(plan_data)
        if len(players) < plan.player_count:
            raise RuntimeError(
                f"已报名玩家只有 {len(players)} 人，GamePlan 需要 {plan.player_count} 人"
            )
        selected_players = players[: plan.player_count]
        if organizer_open_id not in {player.open_id for player in selected_players}:
            raise RuntimeError("发起人必须作为玩家加入本局")
        session_id = uuid4().hex
        self.store.create_session(
            session_id,
            organizer_open_id,
            plan.title,
            plan.model_dump(mode="json"),
        )
        bundle = CompiledResourceBundle()
        try:
            bundle = self.resource_compiler.compile(
                plan,
                owner_open_id=organizer_open_id,
                scene_prompt_builder=build_scene_image_prompt,
                clue_prompt_builder=build_clue_image_prompt,
            )
            scene_assets = self._materialize_scene_assets(session_id, plan, bundle)
            self._materialize_audio_assets(session_id, bundle)
            clue_documents = self._precreate_clue_documents(
                session_id, plan, bundle
            )
            chat_id = self.gateway.create_chat(
                build_game_chat_title(plan),
                [player.open_id for player in selected_players],
                single_player=plan.player_count == 1,
            )
            self.store.record_resource(
                session_id, "chat", chat_id, {"temporary": True}
            )
            host_message_id = self.gateway.send_card(
                "chat_id",
                chat_id,
                build_game_host_welcome_card(
                    world_title=plan.title,
                    single_player=plan.player_count == 1,
                ),
            )
            self.store.record_resource(
                session_id,
                "host_card_message",
                host_message_id,
                {"visibility": "public", "speaker": "ai_host"},
            )
            presentation = plan.presentation
            single_group_mode = plan.player_count == 1
            opening_speaker = resolve_npc(
                presentation.opening_speaker_id,
                scene_id=presentation.scene_id,
                visibility="public",
                available_knowledge={"public_state"},
            )
            opening_dialogue = (
                f"{plan.public_intro}\n\n{plan.group_broadcast}"
                if single_group_mode
                else plan.public_intro
            )
            if self.settings.image_enabled and plan.image_enabled:
                prepared_scene = scene_assets.get(presentation.scene_id)
                if prepared_scene is not None:
                    image_key = prepared_scene.image_key
                    image_source = prepared_scene.source
                if prepared_scene is not None and image_source == "ark_generated":
                    image_title = f"🎬 {plan.title} 场景画面"
                    image_caption = "这张场景图由火山方舟根据本局世界设定动态生成。"
                    image_alt = f"{plan.title} 的动态开场场景图"
                elif prepared_scene is not None and plan.preset_id == FREE_WORLD_PRESET_ID:
                    image_title = f"🎬 {plan.title} 世界入口"
                    image_caption = (
                        "这是自由创建使用的中性氛围配图。"
                        "具体地点、人物和世界细节以本局文字设定为准。"
                    )
                    image_alt = f"{plan.title} 的中性世界入口配图"
                else:
                    image_title = f"🎬 {plan.title} 场景画面"
                    image_caption = "你现在看到的，就是这个世界刚刚上线时的现场。"
                    image_alt = f"{plan.title} 的开场场景图"
                if prepared_scene is not None:
                    message_id = self.gateway.send_image_card(
                        "chat_id",
                        chat_id,
                        image_key,
                        title=image_title,
                        caption=image_caption,
                        alt_text=image_alt,
                    )
                    self.store.record_resource(
                        session_id,
                        "scene_image_message",
                        message_id,
                        {
                            "image_key": image_key,
                            "scene_id": presentation.scene_id,
                            "source": image_source,
                            "model": prepared_scene.model,
                        },
                    )

            self._send_npc_moment(
                session_id=session_id,
                chat_id=chat_id,
                profile=opening_speaker,
                dialogue=opening_dialogue,
                scene_id=presentation.scene_id,
                scene_name=presentation.scene_name,
                message_type="game_opening",
            )

            role_players: dict[str, Player] = {}
            initial_known_clues = {
                role.id: [
                    clue.id
                    for clue in plan.clues
                    if clue.initial_owner_role == role.id
                ]
                for role in plan.roles
            }
            initial_runtime = {
                "state_variables": dict(plan.state_variables),
                "known_clues_by_role": initial_known_clues,
                "committed_clue_ids": [],
                "public_clue_ids": [],
                "completed_timed_events": [],
            }
            for role, player in zip(plan.roles, selected_players, strict=True):
                role_players[role.id] = player
                self.store.assign_session_player(
                    session_id, player.open_id, role.id, presentation.scene_id
                )
                self.gateway.send_card(
                    "chat_id" if single_group_mode else "open_id",
                    chat_id if single_group_mode else player.open_id,
                    build_role_card(
                        world_title=role_card_world_name(plan),
                        role_name=role.name,
                        public_identity=role.public_identity,
                        secret=role.secret,
                        goal=role.goal,
                        starting_scene=plan.acts[0].entry_beat,
                        private_role=not single_group_mode,
                    ),
                )

            initial_private_clues = [
                clue
                for clue in plan.clues
                if clue.initial_owner_role and not clue.public
            ]
            primary_document_id = ""
            primary_document_url = ""
            for clue in initial_private_clues:
                prepared_document = clue_documents.get(clue.id)
                if prepared_document is None:
                    prepared_document = self._create_clue_document(
                        session_id,
                        plan,
                        clue,
                        generated_image=None,
                        precompiled=False,
                    )
                document_id = prepared_document.document_id
                clue_owner = role_players[clue.initial_owner_role]
                self.gateway.grant_document_view(document_id, clue_owner.open_id)
                self.store.record_resource(
                    session_id,
                    "doc_permission",
                    f"{document_id}:{clue_owner.open_id}",
                    {"document_id": document_id, "open_id": clue_owner.open_id},
                )
                document_url = prepared_document.document_url
                clue_message_id = self.gateway.send_document_clue_card(
                    "chat_id" if single_group_mode else "open_id",
                    chat_id if single_group_mode else clue_owner.open_id,
                    title=clue.title,
                    document_url=document_url,
                    summary=build_clue_card_summary(clue),
                    private_clue=not single_group_mode,
                )
                self.store.record_resource(
                    session_id,
                    "clue_card_message",
                    clue_message_id,
                    {
                        "clue_id": clue.id,
                        "document_id": document_id,
                        "recipient": (
                            chat_id if single_group_mode else clue_owner.open_id
                        ),
                        "visibility": (
                            "single_group" if single_group_mode else "private"
                        ),
                    },
                )
                if not primary_document_id:
                    primary_document_id = document_id
                    primary_document_url = document_url
            if not single_group_mode:
                broadcast_speaker = resolve_npc(
                    presentation.broadcast_speaker_id,
                    scene_id=presentation.scene_id,
                    visibility="public",
                    available_knowledge={"public_state"},
                )
                self._send_npc_moment(
                    session_id=session_id,
                    chat_id=chat_id,
                    profile=broadcast_speaker,
                    dialogue=plan.group_broadcast,
                    scene_id=presentation.scene_id,
                    scene_name=presentation.scene_name,
                    message_type="story_broadcast",
                )
            for role, player in zip(plan.roles, selected_players, strict=True):
                self._send_opening_choices(
                    session_id=session_id,
                    receive_id_type=("chat_id" if single_group_mode else "open_id"),
                    receive_id=(chat_id if single_group_mode else player.open_id),
                    plan=plan,
                    runtime=initial_runtime,
                    runtime_version=0,
                    role_id=role.id,
                    scene_id=presentation.scene_id,
                )
            self.store.set_session_status(session_id, "running")
            return DeploymentResult(
                session_id=session_id,
                chat_id=chat_id,
                document_id=primary_document_id,
                document_url=primary_document_url,
                media_notice=build_media_notice(bundle),
            )
        except Exception:
            self.store.set_session_status(session_id, "cleanup_failed")
            raise
        finally:
            bundle.cleanup()
