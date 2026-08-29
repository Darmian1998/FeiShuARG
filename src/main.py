from __future__ import annotations

import json
import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Lock, Thread
from time import monotonic, sleep

from lark_oapi.api.im.v1 import P2ImMessageReceiveV1
from lark_oapi.event.callback.model.p2_card_action_trigger import (
    CallBackCard,
    CallBackToast,
    P2CardActionTrigger,
    P2CardActionTriggerResponse,
)

from .cards import (
    CONTENT_SCALE_SELECT_ACTION,
    GAMEPLAY_STEP_ACTION,
    WORLD_EDIT_STORY_ACTION,
    WORLD_START_CONFIRM,
    PLAYER_MULTIPLAYER_ACTION,
    PLAYER_SELECTION_FIELD,
    PLAYER_SINGLE_ACTION,
    build_markdown_info_card,
    build_content_scale_card,
    build_player_selection_card,
    build_player_selection_confirmed_card,
    build_world_input_card,
    build_world_input_compacting_card,
    build_world_input_expired_card,
    build_world_deployment_failure_card,
    build_world_preview_card,
    build_world_input_submitted_card,
)
from .card_styles import prepare_card_for_delivery
from .commands import (
    CANCEL_CREATE_COMMAND,
    CONFIRM_CREATE_COMMAND,
    LifecycleRequest,
    LLM_TEST_COMMAND,
    SYSTEM_STATUS_COMMAND,
    demo_narrative,
    free_create_description_from_intent,
    is_admin_menu_query,
    is_help_query,
    is_immediate_start_request,
    is_model_identity_query,
    is_start_game_request,
    is_other_templates_query,
    is_reselect_template_request,
    is_restart_game_request,
    is_self_identity_query,
    is_template_catalog_query,
    looks_like_product_question,
    model_identity_reply,
    parse_lifecycle_request,
    parse_free_create_request,
    parse_join_command,
    parse_template_entry_request,
    product_help_reply,
    product_intent_label,
)
from .config import ConfigError, Settings
from .creation_slots import extract_creation_preference_slots
from .feishu import FeishuGateway
from .message_boundary import obvious_external_reply
from .model_errors import (
    friendly_usage_limit_message,
    is_model_usage_limit_error,
)
from .progress_copy import gameplay_progress_copy, intent_progress_copy, progress_copy
from .reset_cards import (
    HISTORICAL_CLEANUP_CANCEL_ACTION,
    HISTORICAL_CLEANUP_CONFIRM_ACTION,
    HISTORICAL_CLEANUP_MANY_CANCEL_ACTION,
    HISTORICAL_CLEANUP_MANY_CONFIRM_ACTION,
    HISTORICAL_CLEANUP_SELECT_ACTION,
    RESET_CANCEL_ACTION,
    RESET_CONFIRM_ACTION,
    RESET_SCOPE_SELECT_ACTION,
    build_reset_cancelled_card,
    build_reset_confirmation_card,
    build_reset_scope_card,
    build_historical_cleanup_confirmation_card,
    build_historical_cleanup_many_confirmation_card,
    build_historical_cleanup_selection_card,
)
from .store import Store
from .template_registry import bootstrap_template_registry

LOGGER = logging.getLogger(__name__)


def extract_text(raw_content: str) -> str:
    try:
        content = json.loads(raw_content)
    except (json.JSONDecodeError, TypeError):
        return ""
    text = content.get("text")
    return text.strip() if isinstance(text, str) else ""


def strip_message_mentions(text: str, mentions: object) -> str:
    cleaned = text
    for mention in mentions or []:
        key = getattr(mention, "key", None)
        if key:
            cleaned = cleaned.replace(str(key), " ")
    return " ".join(cleaned.split())


def resolve_card_action_name(action: object) -> str:
    """Resolve both form actions and ordinary interactive button actions."""
    explicit_name = str(getattr(action, "name", None) or "").strip()
    if explicit_name:
        return explicit_name.split("__", 1)[0]
    value = getattr(action, "value", None)
    if isinstance(value, dict):
        value_action = str(value.get("action") or "").strip()
        if value_action:
            return value_action
        # Preview cards sent before action routing was made explicit only carried
        # the ready draft id. Keep those already-delivered buttons usable.
        if value.get("draft_id"):
            return WORLD_START_CONFIRM
    return ""


def deployment_success_text(
    title: str,
    *,
    single_player: bool = True,
    media_notice: str | None = None,
) -> str:
    channel_copy = (
        "单人模式接下来直接在游戏群里游玩。"
        if single_player
        else "多人模式的个人行动在机器人私聊完成，共同结果会进入游戏群。"
    )
    text = (
        f"✅《{title}》已经开始。\n\n"
        "游戏群、角色设定和第一条线索都已经准备好了。"
        + channel_copy
    )
    if media_notice:
        text += f"\n\n{media_notice}"
    return text


def creation_ready_status(
    brief: dict,
    *,
    next_step: str = "players",
) -> str:
    if next_step == "players":
        return (
            "好，就按这个设定来。\n\n"
            "接下来选这局是你自己玩，还是叫上朋友一起。"
        )
    return (
        "好，和谁一起玩已经定了。\n\n"
        "再选一下这局想玩得轻一点、完整一点，还是更丰富。"
    )


def normalize_callback_toast(toast_type: str, content: str) -> tuple[str, str]:
    """Use Feishu Python callback types without showing success as a red error."""
    cleaned = content.strip()
    if toast_type == "error":
        return "error", cleaned
    if toast_type == "success":
        return "info", cleaned if cleaned.startswith("✅") else f"✅ {cleaned}"
    if toast_type == "warning":
        return "info", cleaned if cleaned.startswith("⚠️") else f"⚠️ {cleaned}"
    return "info", cleaned


def gameplay_button_context_matches(
    action_value: dict,
    current_context: dict | None,
) -> bool:
    """Reject stale gameplay cards before their natural-language label is routed."""
    expected_session_id = str(action_value.get("session_id") or "")
    if not expected_session_id:
        return True
    if current_context is None:
        return False
    expected_version = int(action_value.get("runtime_version", -1))
    expected_scene = str(action_value.get("scene_id") or "")
    return (
        str(current_context.get("session_id") or "") == expected_session_id
        and int(current_context.get("runtime_version", -1)) == expected_version
        and (
            not expected_scene
            or str(current_context.get("current_scene") or "") == expected_scene
        )
    )


def process_incoming_message(
    store: Store,
    data: P2ImMessageReceiveV1,
    handler: Callable[[P2ImMessageReceiveV1], None],
) -> bool:
    message_id = data.event.message.message_id
    sender = data.event.sender.sender_id.open_id
    ensure_connection = getattr(store, "ensure_connection", None)
    if ensure_connection is not None:
        ensure_connection()
    if not store.claim_incoming_message(message_id, sender):
        LOGGER.info("忽略重复消息：message_id=%s", message_id)
        return False
    try:
        handler(data)
    except Exception as exc:
        store.fail_incoming_message(message_id, str(exc))
        raise
    store.complete_incoming_message(message_id)
    return True


def run_long_connection_forever(
    gateway: FeishuGateway,
    handler: Callable[[P2ImMessageReceiveV1], None],
    *,
    card_action_handler: Callable[
        [P2CardActionTrigger], P2CardActionTriggerResponse
    ]
    | None = None,
    retry_delay_seconds: float = 3.0,
    sleep_fn: Callable[[float], None] = sleep,
) -> None:
    while True:
        try:
            if card_action_handler is None:
                gateway.start_long_connection(handler)
            else:
                gateway.start_long_connection(handler, card_action_handler)
        except KeyboardInterrupt:
            raise
        except Exception:
            LOGGER.exception("飞书长连接异常退出")
        LOGGER.warning(
            "飞书长连接已结束，%.1f 秒后重新连接",
            retry_delay_seconds,
        )
        sleep_fn(retry_delay_seconds)


def run() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    settings = Settings.load()
    gateway = FeishuGateway(settings)
    store = Store(settings)
    bootstrap_template_registry(store)
    from .application.capabilities import CapabilityService
    from .application.intent_fallback import (
        IntentFallbackService,
        render_intent_reply,
    )
    from .application.memory import MemoryManager
    from .application.routing_context import (
        clear_routing_context,
        load_routing_context,
        remember_routing_context,
    )
    from .application.social_reply import SocialReplyService
    from .application.identity import IdentityService
    from .application.game_runtime import (
        run_runtime_ticker,
    )
    from .application.creation_turn_orchestrator import CreationTurnOrchestrator
    from .application.historical_cleanup import resolve_finished_session_cleanup
    from .application.private_turn_orchestrator import PrivateTurnOrchestrator
    from .application.turn_context import TurnContext
    from .application.turn_plan import TurnActionKind, plan_lifecycle_actions
    from .application.world_orchestrator import (
        RunningSessionConflictError,
        WorldCreationOrchestrator,
        WorldDraftChangedError,
        load_creation_conflict,
    )
    from .application.lifecycle import (
        build_lifecycle_decision_context,
        execute_lifecycle_request,
        render_lifecycle_progress,
        render_lifecycle_result,
    )
    from .application.deployment_task import (
        WORLD_DEPLOYMENT_INTERACTION,
        DeploymentAttemptRegistry,
        build_deployment_pending,
        deployment_failure_text,
        matches_deployment_pending,
    )
    from .application.session_replacement import (
        REPLACE_RUNNING_SESSION_INTERACTION,
        build_replacement_pending,
        load_replacement_pending,
        parse_replacement_confirmation,
        render_replacement_question,
    )
    from .application.game_restart import (
        GameReconfigurePlan,
        GameRestartPlan,
        prepare_game_reconfigure,
        prepare_game_restart,
        reconfigure_single_game,
        restart_single_game,
    )
    from .application.reset_flow import (
        ResetIntent,
        ResetScope,
        available_reset_scopes,
        effective_reset_scope,
        load_reset_flow_context,
        parse_reset_intent,
        reset_scope_requires_confirmation,
    )
    from .application.reset_executor import ResetWorkflowExecutor
    from .application.reset_turn_orchestrator import ResetTurnOrchestrator
    from .application.reset_pending import (
        create_reset_confirmation,
        load_reset_confirmation,
        parse_reset_confirmation_reply,
        restore_previous_interaction,
    )
    from .application.turn_guard import InFlightTurnGuard

    capabilities = CapabilityService(settings, store)
    intent_fallback = IntentFallbackService(settings)
    social_reply_service = SocialReplyService(settings)
    message_lock = Lock()
    card_lock = Lock()
    gameplay_turn_guard = InFlightTurnGuard()
    llm_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="feishuarg-llm")
    deployment_executor = ThreadPoolExecutor(
        max_workers=2,
        thread_name_prefix="feishuarg-deploy",
    )
    maintenance_executor = ThreadPoolExecutor(
        max_workers=2,
        thread_name_prefix="feishuarg-maintenance",
    )
    deployment_attempts = DeploymentAttemptRegistry()
    restart_lock = Lock()
    active_restarts: set[str] = set()
    game_reset_lock = Lock()
    active_game_resets: set[str] = set()
    historical_cleanup_lock = Lock()
    active_historical_cleanups: set[str] = set()
    runtime_stop_event = Event()
    runtime_thread = Thread(
        target=run_runtime_ticker,
        args=(settings, runtime_stop_event),
        name="feishuarg-runtime-ticker",
        daemon=True,
    )
    runtime_thread.start()

    from .application.world_input_card import (
        StaleWorldInputCardError,
        WorldInputCollectionService,
        WorldInputContextLimitError,
        WorldInputError,
    )
    from .application.world_input_editor import WORLD_INPUT_EDITORS

    def world_input_collection(target_store: Store) -> WorldInputCollectionService:
        return WorldInputCollectionService(
            settings.app_id,
            target_store,
            token_soft_budget=settings.world_input_token_soft_budget,
        )

    def current_world_input_card(
        target_store: Store,
        open_id: str,
        *,
        error: str | None = None,
    ) -> dict:
        state = world_input_collection(target_store).current(open_id)
        return build_world_input_card(state, error=error)

    def present_world_input_card(
        target_store: Store,
        target_gateway: FeishuGateway,
        open_id: str,
        reply_to_message_id: str,
        card: dict,
        *,
        acknowledgement: str | None = None,
    ) -> str:
        collection = world_input_collection(target_store)
        state = collection.current(open_id)
        card_message_id = state.card_message_id
        updated_existing = False
        if card_message_id:
            try:
                target_gateway.update_card(card_message_id, card)
                updated_existing = True
            except Exception:
                LOGGER.exception(
                    "更新已有世界输入卡片失败，将回复一张新卡：message_id=%s",
                    card_message_id,
                )
                card_message_id = None
        if not card_message_id:
            card_message_id = target_gateway.reply_card(reply_to_message_id, card)
        collection.bind_card_message(
            open_id,
            card_message_id,
            collection_id=state.collection_id,
            replace_existing=not updated_existing,
        )
        if updated_existing and acknowledgement:
            target_gateway.reply_text(reply_to_message_id, acknowledgement)
        return card_message_id

    def current_player_selection_card(
        target_store: Store,
        open_id: str,
        *,
        error: str | None = None,
    ) -> dict:
        candidates = [
            player.open_id
            for player in target_store.consented_players(limit=50)
            if player.open_id != open_id
        ]
        return build_player_selection_card(
            candidate_open_ids=candidates,
            error=error,
        )

    def current_content_scale_card(
        target_store: Store,
        open_id: str,
        *,
        error: str | None = None,
    ) -> dict:
        draft = target_store.active_world_draft(open_id)
        if draft is None:
            raise ValueError("当前没有等待确认规格的世界。")
        brief = dict(draft.get("brief_json") or {})
        return build_content_scale_card(
            draft_id=str(draft["draft_id"]),
            play_mode=str(brief.get("_play_mode") or "single"),
            player_count=int(brief.get("player_count") or 1),
            selected_scale=(str(brief.get("content_scale")) if brief.get("content_scale") else None),
            image_enabled=bool(brief.get("image_enabled", True)),
            voice_enabled=bool(brief.get("voice_enabled", False)),
            forbidden_topics=list(brief.get("forbidden_topics") or []),
            error=error,
        )

    def _reset_scope_from_value(value: object):
        try:
            return ResetScope(str(value or ""))
        except ValueError:
            return ResetScope.UNCLEAR

    def _reset_target_is_current(context, value: dict) -> bool:
        expected_draft = str(value.get("draft_id") or "")
        expected_session = str(value.get("session_id") or "")
        expected_collection = str(value.get("collection_id") or "")
        return not (
            (expected_draft and expected_draft != (context.draft_id or ""))
            or (
                expected_session
                and expected_session
                != (context.session_id or context.reconfigurable_session_id or "")
            )
            or (
                expected_collection
                and expected_collection != (context.collection_id or "")
            )
        )

    def complete_game_reset(
        requester_open_id: str,
        target_owner_open_id: str,
        card_message_id: str,
        clear_conversation_after: bool = False,
        source_schema_v2: bool = False,
    ) -> None:
        worker_store = Store(settings)
        worker_gateway = FeishuGateway(settings)
        try:
            _, text = ResetWorkflowExecutor(
                settings,
                worker_store,
                gateway=worker_gateway,
            ).reset_entire_game(
                requester_open_id,
                target_owner_open_id,
                clear_conversation_after=clear_conversation_after,
            )
            worker_gateway.update_progress_card(
                card_message_id,
                text,
                streaming=False,
                schema_v2=source_schema_v2,
            )
        except Exception:
            LOGGER.exception("重置整个游戏失败：open_id=%s", requester_open_id)
            try:
                worker_gateway.update_progress_card(
                    card_message_id,
                    "这次没有完成整局重置，当前记录仍然保留，可以稍后重试。",
                    streaming=False,
                    schema_v2=source_schema_v2,
                )
            except Exception:
                LOGGER.exception("更新整局重置失败卡片失败")
        finally:
            with game_reset_lock:
                active_game_resets.discard(requester_open_id)
            worker_store.close()

    def complete_all_games_reset(
        requester_open_id: str,
        card_message_id: str,
        clear_conversation_after: bool = False,
        source_schema_v2: bool = False,
    ) -> None:
        worker_store = Store(settings)
        worker_gateway = FeishuGateway(settings)
        try:
            _, text = ResetWorkflowExecutor(
                settings,
                worker_store,
                gateway=worker_gateway,
            ).reset_all_games(
                requester_open_id,
                clear_conversation_after=clear_conversation_after,
            )
            worker_gateway.update_progress_card(
                card_message_id,
                text,
                streaming=False,
                schema_v2=source_schema_v2,
            )
        except Exception:
            LOGGER.exception("重置所有游戏失败：open_id=%s", requester_open_id)
            try:
                worker_gateway.update_progress_card(
                    card_message_id,
                    "这次没有完成所有游戏的重置，尚有记录保留，可以稍后重试。",
                    streaming=False,
                    schema_v2=source_schema_v2,
                )
            except Exception:
                LOGGER.exception("更新所有游戏重置失败卡片失败")
        finally:
            with game_reset_lock:
                active_game_resets.discard(requester_open_id)
            worker_store.close()

    def complete_game_reconfigure(
        open_id: str,
        reconfigure_plan: GameReconfigurePlan,
        card_message_id: str,
        clear_conversation_after: bool = False,
        source_schema_v2: bool = False,
    ) -> None:
        worker_store = Store(settings)
        worker_gateway = FeishuGateway(settings)
        try:
            reconfigure_single_game(
                settings,
                worker_store,
                worker_gateway,
                open_id,
                reconfigure_plan,
            )
            if clear_conversation_after:
                worker_store.clear_dialog_memory(settings.app_id, open_id)
            worker_gateway.update_progress_card(
                card_message_id,
                (
                    f"✅ **《{reconfigure_plan.title}》的世界设定已经保留**\n\n"
                    "上一局已经结束。接下来重新选择本局内容量；"
                    "确认最终预览后才会创建新游戏。"
                ),
                streaming=False,
                schema_v2=source_schema_v2,
            )
            worker_gateway.send_card(
                "open_id",
                open_id,
                current_content_scale_card(worker_store, open_id),
            )
        except Exception as exc:
            LOGGER.exception("保留世界并重新配置失败")
            worker_gateway.update_progress_card(
                card_message_id,
                f"⚠️ **这次没有进入重新配置**\n\n{str(exc)}",
                streaming=False,
                schema_v2=source_schema_v2,
            )
        finally:
            with restart_lock:
                active_restarts.discard(open_id)
            worker_store.close()

    def complete_historical_cleanup(
        open_id: str,
        session_id: str,
        title: str,
        card_message_id: str,
    ) -> None:
        from .cleanup import cleanup_finished_session

        worker_store = Store(settings)
        worker_gateway = FeishuGateway(settings)
        try:
            result = cleanup_finished_session(
                settings,
                open_id,
                session_id,
                store=worker_store,
                gateway=worker_gateway,
            )
            if not result.success:
                text = (
                    f"⚠️ **《{title}》还有部分资源未清理完成**\n\n"
                    "当前运行中的游戏没有受到影响，可以稍后只重试这局历史记录。"
                )
            else:
                details = []
                if result.dissolved_chats:
                    details.append("旧游戏群已解散")
                if result.deleted_documents:
                    details.append(f"{result.deleted_documents} 份文档已删除")
                text = (
                    f"✅ **《{title}》已经清理**\n\n"
                    + ("；".join(details) or "相关临时资源已经清理")
                    + "。当前运行中的游戏和其他历史记录没有变化。"
                )
            worker_gateway.update_progress_card(
                card_message_id,
                text,
                streaming=False,
                schema_v2=True,
            )
        except Exception as exc:
            LOGGER.exception("清理历史游戏失败：session_id=%s", session_id)
            worker_gateway.update_progress_card(
                card_message_id,
                f"⚠️ **这局历史游戏没有清理完成**\n\n{str(exc)}",
                streaming=False,
                schema_v2=True,
            )
        finally:
            with historical_cleanup_lock:
                active_historical_cleanups.discard(session_id)
            worker_store.close()

    def complete_historical_cleanup_many(
        open_id: str,
        session_ids: tuple[str, ...],
        card_message_id: str,
    ) -> None:
        from .cleanup import cleanup_finished_session

        worker_store = Store(settings)
        worker_gateway = FeishuGateway(settings)
        cleaned_titles: list[str] = []
        failures: list[str] = []
        try:
            for session_id in session_ids:
                session = worker_store.session_by_id(session_id)
                title = str((session or {}).get("title") or session_id)
                try:
                    result = cleanup_finished_session(
                        settings,
                        open_id,
                        session_id,
                        store=worker_store,
                        gateway=worker_gateway,
                    )
                    if result.success:
                        cleaned_titles.append(title)
                    else:
                        failures.append(title)
                except Exception:
                    LOGGER.exception("批量清理历史游戏失败：session_id=%s", session_id)
                    failures.append(title)
            lines = [
                *(f"- 已清理《{title}》" for title in cleaned_titles),
                *(f"- 未清理完成《{title}》" for title in failures),
            ]
            worker_gateway.update_progress_card(
                card_message_id,
                (
                    "✅ **历史游戏清理已处理**\n\n"
                    + "\n".join(lines)
                    + "\n\n当前运行中的游戏没有变化。"
                ),
                streaming=False,
                schema_v2=True,
            )
        finally:
            with historical_cleanup_lock:
                for session_id in session_ids:
                    active_historical_cleanups.discard(session_id)
            worker_store.close()

    def reply_creation_result(
        message_id: str,
        open_id: str,
        reply,
    ) -> None:
        if reply.action == "collect_world_input":
            present_world_input_card(
                store,
                gateway,
                open_id,
                message_id,
                current_world_input_card(store, open_id, error=None),
            )
            return
        if reply.action == "world_input_error":
            present_world_input_card(
                store,
                gateway,
                open_id,
                message_id,
                current_world_input_card(store, open_id, error=reply.text),
                acknowledgement=reply.text,
            )
            return
        if reply.action == "edit_world_input":
            present_world_input_card(
                store,
                gateway,
                open_id,
                message_id,
                current_world_input_card(store, open_id),
                acknowledgement=reply.text,
            )
            return
        if reply.action == "select_players":
            gateway.reply_card(
                message_id,
                current_player_selection_card(store, open_id),
            )
            return
        if reply.action == "show_config":
            gateway.reply_card(
                message_id,
                current_content_scale_card(store, open_id),
            )
            return
        if reply.action == "show_preview":
            active = store.active_world_draft(open_id)
            world_title = (
                str(dict(active.get("brief_json") or {}).get("theme") or "")
                if active
                else ""
            )
            gateway.reply_card(
                message_id,
                build_world_preview_card(
                    reply.text,
                    world_title=world_title or None,
                    draft_id=(str(active["draft_id"]) if active else None),
                ),
            )
            return
        creation_card_meta = {
            "show_template_catalog": ("🎭 选择一个世界", "purple"),
        }
        if reply.action in creation_card_meta:
            title, template = creation_card_meta[reply.action]
            gateway.reply_card(
                message_id,
                build_markdown_info_card(
                    title=title,
                    markdown_content=reply.text,
                    template=template,
                ),
            )
            return
        if reply.action == "finalize_world_input":
            collection = world_input_collection(store)
            state = collection.current(open_id)
            card_message_id = present_world_input_card(
                store,
                gateway,
                open_id,
                message_id,
                build_world_input_submitted_card(state, status="processing"),
                acknowledgement=reply.text,
            )
            llm_executor.submit(
                complete_collected_world_input,
                open_id,
                card_message_id,
            )
            return
        if reply.action == "world_input_processing":
            state = world_input_collection(store).current(open_id)
            present_world_input_card(
                store,
                gateway,
                open_id,
                message_id,
                build_world_input_submitted_card(state, status="processing"),
                acknowledgement=reply.text,
            )
            return
        if reply.action == "compact_world_input":
            state = world_input_collection(store).current(open_id)
            card_message_id = present_world_input_card(
                store,
                gateway,
                open_id,
                message_id,
                build_world_input_compacting_card(state),
                acknowledgement=reply.text,
            )
            llm_executor.submit(
                complete_world_input_compaction,
                open_id,
                card_message_id,
            )
            return
        if reply.action == "world_input_compacting":
            state = world_input_collection(store).current(open_id)
            present_world_input_card(
                store,
                gateway,
                open_id,
                message_id,
                build_world_input_compacting_card(state),
                acknowledgement=reply.text,
            )
            return
        gateway.reply_text(message_id, reply.text)

    def update_creation_progress_result(
        target_store: Store,
        target_gateway: FeishuGateway,
        open_id: str,
        progress_message_id: str,
        reply,
    ) -> None:
        """Finish an async creation turn without producing a text-input card."""
        if reply.action == "select_players":
            active = target_store.active_world_draft(open_id)
            brief = dict(active.get("brief_json") or {}) if active else {}
            target_gateway.update_progress_card(
                progress_message_id,
                creation_ready_status(brief, next_step="players"),
                streaming=False,
            )
            target_gateway.send_card(
                "open_id",
                open_id,
                current_player_selection_card(target_store, open_id),
            )
            return
        if reply.action == "show_config":
            active = target_store.active_world_draft(open_id)
            brief = dict(active.get("brief_json") or {}) if active else {}
            target_gateway.update_progress_card(
                progress_message_id,
                creation_ready_status(brief, next_step="scale"),
                streaming=False,
            )
            target_gateway.send_card(
                "open_id",
                open_id,
                current_content_scale_card(target_store, open_id),
            )
            return
        if reply.action == "show_preview":
            active = target_store.active_world_draft(open_id)
            world_title = (
                str(dict(active.get("brief_json") or {}).get("theme") or "")
                if active
                else ""
            )
            target_gateway.update_progress_card(
                progress_message_id,
                "✅ 游玩规格已经确认，正在生成最终预览。",
                streaming=False,
            )
            target_gateway.send_card(
                "open_id",
                open_id,
                build_world_preview_card(
                    reply.text,
                    world_title=world_title or None,
                    draft_id=(str(active["draft_id"]) if active else None),
                ),
            )
            return
        card_meta = {
            "show_template_catalog": ("🎭 选择一个世界", "purple"),
            "show_proposal": ("🧩 这版世界方案", "indigo"),
        }
        if reply.action in card_meta:
            title, template = card_meta[reply.action]
            target_gateway.update_card(
                progress_message_id,
                build_markdown_info_card(
                    title=title,
                    markdown_content=reply.text,
                    template=template,
                ),
            )
            return
        target_gateway.update_progress_card(
            progress_message_id,
            reply.text or "可以继续用自然语言告诉我你的想法。",
            streaming=False,
        )

    def complete_natural_free_start(
        open_id: str,
        description: str,
        progress_message_id: str,
    ) -> None:
        from .application.creation import WorldCreationService

        worker_store = Store(settings)
        worker_gateway = FeishuGateway(settings)
        try:
            reply = WorldCreationService(settings, worker_store).start_free(
                open_id,
                description,
            )
            update_creation_progress_result(
                worker_store,
                worker_gateway,
                open_id,
                progress_message_id,
                reply,
            )
        except Exception as exc:
            LOGGER.exception("自然语言自由创建失败")
            worker_gateway.update_progress_card(
                progress_message_id,
                (
                    friendly_usage_limit_message("world_input")
                    if is_model_usage_limit_error(exc)
                    else "这次没有理解成功，当前内容没有被错误修改。可以换种说法再试一次。"
                ),
                streaming=False,
            )
        finally:
            worker_store.close()

    def complete_natural_creation_turn(
        open_id: str,
        user_message: str,
        draft_id: str,
        progress_message_id: str,
    ) -> None:
        worker_store = Store(settings)
        worker_gateway = FeishuGateway(settings)
        try:
            active = worker_store.active_world_draft(open_id)
            if active is None or str(active.get("draft_id")) != draft_id:
                worker_gateway.update_progress_card(
                    progress_message_id,
                    "这份世界设定已经变化了。请按现在的进度重新告诉我想改什么。",
                    streaming=False,
                )
                return
            creation_turn = CreationTurnOrchestrator(
                settings,
                worker_store,
                intent_classifier=intent_fallback,
            ).continue_draft(open_id, user_message)
            if creation_turn.reply is None or creation_turn.needs_intent_fallback:
                worker_gateway.update_progress_card(
                    progress_message_id,
                    "我还没确定你是想修改设定、确认方案，还是询问玩法。可以再具体说一点。",
                    streaming=False,
                )
                return
            update_creation_progress_result(
                worker_store,
                worker_gateway,
                open_id,
                progress_message_id,
                creation_turn.reply,
            )
        except Exception as exc:
            LOGGER.exception("自然语言创建对话失败：draft_id=%s", draft_id)
            worker_gateway.update_progress_card(
                progress_message_id,
                (
                    friendly_usage_limit_message("world_input")
                    if is_model_usage_limit_error(exc)
                    else "这次没有理解成功，原来的设定仍然保留。可以换种说法再试一次。"
                ),
                streaming=False,
            )
        finally:
            worker_store.close()

    def reply_and_remember(
        message_id: str,
        open_id: str,
        user_message: str,
        reply: str,
        *,
        scope_key: str = "lobby",
        intent: str | None = None,
        card: dict | None = None,
    ) -> None:
        if card is None:
            gateway.reply_text(message_id, reply)
        else:
            gateway.reply_card(message_id, card)
        try:
            store.append_dialog_turn(
                settings.app_id,
                open_id,
                scope_key,
                user_message,
                reply,
                intent=intent,
            )
        except Exception:
            LOGGER.exception("保存对话上下文失败")

    def complete_private_scene_card(
        open_id: str,
        user_message: str,
        visible_context: dict,
        card_message_id: str,
        memory_scope: str,
        single_group_chat_id: str | None = None,
        runtime_action_token: str | None = None,
        turn_guard_open_id: str | None = None,
    ) -> None:
        from .application.private_scene import PrivateSceneService

        worker_store = Store(settings)
        worker_gateway = FeishuGateway(settings)
        last_update_at = 0.0
        last_text = ""
        def update_partial(text: str) -> None:
            nonlocal last_update_at, last_text
            now = monotonic()
            if now - last_update_at < 0.6:
                return
            if text == last_text:
                return
            worker_gateway.update_progress_card(
                card_message_id, text, streaming=True
            )
            last_update_at = now
            last_text = text

        try:
            active_context = worker_store.private_scene_context(open_id)
            if active_context is not None:
                worker_store.postpone_pending_scheduled_events(
                    active_context["session_id"],
                    idle_minutes=3,
                )
            turn = PrivateTurnOrchestrator(
                settings,
                worker_store,
                worker_gateway,
            ).execute(
                open_id,
                user_message,
                action_token=runtime_action_token or card_message_id,
                image_receive_id_type=(
                    "chat_id" if single_group_chat_id else "open_id"
                ),
                image_receive_id=single_group_chat_id or open_id,
            )
            if turn.handled:
                from .application.voice_delivery import VoiceDeliveryService

                final_text = turn.text or turn.memory_text or "行动已经完成。"
                append_result_card = turn.result_card_after_followups
                if turn.card is not None and not append_result_card:
                    worker_gateway.update_card(card_message_id, turn.card)
                elif append_result_card:
                    worker_gateway.update_progress_card(
                        card_message_id,
                        (
                            "你已经抵达新的场景，下面是现场与接下来的行动。"
                            if turn.intent == "scene_transition"
                            else "调查已经完成，下面是新发现的线索与下一步。"
                        ),
                        streaming=False,
                    )
                else:
                    worker_gateway.update_progress_card(
                        card_message_id,
                        final_text,
                        streaming=False,
                    )
                if turn.group_card is not None and turn.group_chat_id:
                    worker_gateway.send_card(
                        "chat_id",
                        turn.group_chat_id,
                        turn.group_card,
                    )
                voice_delivery = VoiceDeliveryService(
                    settings,
                    worker_store,
                    worker_gateway,
                )
                session_id = str(visible_context.get("session_id") or "")
                for followup_card in turn.private_followup_cards:
                    followup_message_id = worker_gateway.send_card(
                        "chat_id" if single_group_chat_id else "open_id",
                        single_group_chat_id or open_id,
                        followup_card,
                    )
                    if session_id:
                        voice_delivery.attach_card(
                            session_id=session_id,
                            card_message_id=followup_message_id,
                            card=followup_card,
                        )
                if turn.group_chat_id:
                    for followup_card in turn.group_followup_cards:
                        followup_message_id = worker_gateway.send_card(
                            "chat_id",
                            turn.group_chat_id,
                            followup_card,
                        )
                        if session_id:
                            voice_delivery.attach_card(
                                session_id=session_id,
                                card_message_id=followup_message_id,
                                card=followup_card,
                            )
                if append_result_card:
                    worker_gateway.send_card(
                        "chat_id" if single_group_chat_id else "open_id",
                        single_group_chat_id or open_id,
                        turn.card,
                    )
                worker_store.append_dialog_turn(
                    settings.app_id,
                    open_id,
                    memory_scope,
                    user_message,
                    turn.memory_text or final_text,
                    intent=turn.intent or "private_turn",
                )
                LOGGER.info(
                    "私聊动作计划完成：actions=%s intent=%s tokens=%s",
                    turn.plan.kinds,
                    turn.intent,
                    turn.usage.total_tokens if turn.usage else 0,
                )
                return

            memory = MemoryManager(worker_store).build_context(
                settings.app_id,
                open_id,
                memory_scope,
                query=user_message,
                token_budget=1200,
            )
            reply = PrivateSceneService(settings, worker_store).reply_stream_prepared(
                open_id,
                user_message,
                visible_context,
                update_partial,
                recent_dialog=memory.messages,
            )
            final_text = reply.text or "这件事还需要你在当前场景里继续调查。"
            if reply.speaker_id:
                from .application.voice_delivery import VoiceDeliveryService
                from .npc import NPC_PROFILES

                profile = NPC_PROFILES[reply.speaker_id]
                worker_gateway.update_npc_card(
                    card_message_id,
                    profile,
                    dialogue=final_text,
                    scene_name=visible_context.get(
                        "current_scene_name", visible_context["current_scene"]
                    ),
                    visibility="public" if single_group_chat_id else "private",
                    message_type=(
                        "npc_dialogue" if single_group_chat_id else "private_reply"
                    ),
                )
                VoiceDeliveryService(
                    settings,
                    worker_store,
                    worker_gateway,
                ).attach(
                    session_id=visible_context["session_id"],
                    card_message_id=card_message_id,
                    profile=profile,
                    dialogue=final_text,
                )
            else:
                worker_gateway.update_progress_card(
                    card_message_id,
                    final_text,
                    streaming=False,
                )
            LOGGER.info(
                "%s流式回复完成：decision=%s total_tokens=%s",
                "单人群" if single_group_chat_id else "私聊",
                reply.decision,
                reply.usage.total_tokens if reply.usage else 0,
            )
            try:
                worker_store.append_dialog_turn(
                    settings.app_id,
                    open_id,
                    memory_scope,
                    user_message,
                    final_text,
                    intent="scene",
                )
            except Exception:
                LOGGER.exception("保存场景对话上下文失败")
        except Exception as exc:
            LOGGER.exception("私聊流式回复失败")
            try:
                worker_gateway.update_progress_card(
                    card_message_id,
                    (
                        friendly_usage_limit_message("narrative")
                        if is_model_usage_limit_error(exc)
                        else "我刚才没理解你的意思。当前场景没有变化，你可以再说一遍，或者说得具体一点。"
                    ),
                    streaming=False,
                )
            except Exception:
                LOGGER.exception("更新流式失败卡片失败")
        finally:
            if turn_guard_open_id:
                gameplay_turn_guard.finish(turn_guard_open_id)
            worker_store.close()

    def complete_intent_fallback_card(
        open_id: str,
        user_message: str,
        phase: str,
        card_message_id: str,
        visible_context: dict | None = None,
        memory_scope: str = "lobby",
    ) -> None:
        worker_store = Store(settings)
        worker_gateway = FeishuGateway(settings)
        try:
            memory = MemoryManager(worker_store).build_context(
                settings.app_id,
                open_id,
                memory_scope,
                query=user_message,
                token_budget=400,
            )
            routing = load_routing_context(
                worker_store,
                app_id=settings.app_id,
                open_id=open_id,
                phase=phase,
                domain_key=memory_scope,
            )
            recent_dialog = (
                MemoryManager.project_for_routing(memory.messages)
                if phase == "playing"
                else list(memory.messages)
            )
            if routing is not None:
                recent_dialog.extend(routing.as_dialog())
            decision_context = (
                build_lifecycle_decision_context(
                    settings,
                    worker_store,
                    open_id,
                    recent_dialog,
                )
                if phase == "playing"
                else None
            )
            decision = intent_fallback.classify(
                phase=phase,
                user_message=user_message,
                recent_dialog=recent_dialog,
                decision_context=decision_context,
            )
            if not decision.cache_hit and decision.usage.total_tokens:
                worker_store.record_llm_usage(
                    owner_open_id=open_id,
                    draft_id=None,
                    agent_name="IntentRouterAgent",
                    purpose="intent_fallback",
                    model_name=settings.llm_intent_model,
                    input_tokens=decision.usage.input_tokens,
                    output_tokens=decision.usage.output_tokens,
                    total_tokens=decision.usage.total_tokens,
                )
            LOGGER.info(
                "意图兜底完成：intent=%s actions=%s confidence=%s cache_hit=%s tokens=%s",
                decision.result.intent,
                decision.result.system_actions,
                decision.result.confidence,
                decision.cache_hit,
                decision.usage.total_tokens,
            )
            worker_gateway.update_progress_card(
                card_message_id,
                intent_progress_copy(
                    decision.result.intent,
                    phase=phase,
                    system_actions=decision.result.system_actions,
                ),
                streaming=True,
            )
            if decision.result.system_actions:
                if "reset_state" in decision.result.system_actions:
                    context = load_reset_flow_context(
                        settings,
                        worker_store,
                        open_id,
                    )
                    scope = effective_reset_scope(context, ResetScope.GAME)
                    scopes = available_reset_scopes(context)
                    if scope in scopes:
                        pending_confirmation = create_reset_confirmation(
                            settings,
                            worker_store,
                            open_id,
                            context,
                            scope,
                            clear_conversation=(
                                "reset_conversation"
                                in decision.result.system_actions
                            ),
                        )
                        worker_gateway.update_card(
                            card_message_id,
                            build_reset_confirmation_card(
                                context,
                                scope,
                                clear_conversation=(
                                    "reset_conversation"
                                    in decision.result.system_actions
                                ),
                                confirmation_id=(
                                    pending_confirmation.confirmation_id
                                ),
                            ),
                        )
                    elif context.has_session:
                        worker_gateway.update_progress_card(
                            card_message_id,
                            "只有本局发起人或系统管理员可以重置整个游戏。当前状态没有变化。",
                            streaming=False,
                        )
                    elif scopes:
                        worker_gateway.update_card(
                            card_message_id,
                            build_reset_scope_card(context, scopes),
                        )
                    else:
                        worker_gateway.update_progress_card(
                            card_message_id,
                            "当前没有可以重置的故事、草稿或游戏。",
                            streaming=False,
                        )
                    return
                clear_routing_context(
                    worker_store,
                    app_id=settings.app_id,
                    open_id=open_id,
                )
                if phase != "playing" or decision.result.confidence < 0.9:
                    reply = "我还没确认你想执行哪些退出或重置操作，可以再说具体一点。"
                    lifecycle_intent = "unclear"
                else:
                    lifecycle_request = LifecycleRequest(
                        exit_game="exit_game" in decision.result.system_actions,
                        reset_state="reset_state" in decision.result.system_actions,
                        reset_conversation=(
                            "reset_conversation" in decision.result.system_actions
                        ),
                    )
                    worker_gateway.update_progress_card(
                        card_message_id,
                        render_lifecycle_progress(lifecycle_request),
                        streaming=True,
                    )
                    outcome = execute_lifecycle_request(
                        settings,
                        worker_store,
                        worker_gateway,
                        open_id,
                        lifecycle_request,
                    )
                    reply = render_lifecycle_result(lifecycle_request, outcome)
                    lifecycle_intent = "system_lifecycle"
                worker_gateway.update_progress_card(
                    card_message_id,
                    reply,
                    streaming=False,
                )
                if "reset_conversation" not in decision.result.system_actions:
                    try:
                        worker_store.append_dialog_turn(
                            settings.app_id,
                            open_id,
                            memory_scope,
                            user_message,
                            reply,
                            intent=lifecycle_intent,
                        )
                    except Exception:
                        LOGGER.exception("保存系统生命周期对话失败")
                return
            if decision.result.intent in {
                "template_catalog",
                "start_template",
                "start_free",
            }:
                clear_routing_context(
                    worker_store,
                    app_id=settings.app_id,
                    open_id=open_id,
                )
                if phase != "lobby":
                    if decision.result.intent == "template_catalog":
                        from .application.creation import WorldCreationService

                        worker_gateway.update_card(
                            card_message_id,
                            build_markdown_info_card(
                                title="🎭 可选的世界",
                                markdown_content=WorldCreationService(
                                    settings, worker_store
                                ).catalog_text(),
                                template="purple",
                            ),
                        )
                        return
                    worker_gateway.update_progress_card(
                        card_message_id,
                        "你现在还有进行中的游戏或创建流程。先完成或退出当前流程，再开始新的世界。",
                        streaming=False,
                    )
                    return
                from .application.creation import WorldCreationService

                creation = WorldCreationService(settings, worker_store)
                if decision.result.intent in {"template_catalog", "start_template"}:
                    creation_reply = creation.start_template(
                        open_id,
                        preferred_play_mode=decision.result.play_mode,
                        preferred_player_count=decision.result.player_count,
                        preferred_content_scale=decision.result.content_scale,
                    )
                else:
                    creation_reply = creation.start_free(
                        open_id,
                        free_create_description_from_intent(user_message),
                    )
                update_creation_progress_result(
                    worker_store,
                    worker_gateway,
                    open_id,
                    card_message_id,
                    creation_reply,
                )
                return
            if decision.result.intent == "exit_game":
                clear_routing_context(
                    worker_store,
                    app_id=settings.app_id,
                    open_id=open_id,
                )
                if phase != "playing" or decision.result.confidence < 0.9:
                    reply = "你是想了解退出方法，还是现在就退出这局游戏？"
                else:
                    lifecycle_request = LifecycleRequest(exit_game=True)
                    worker_gateway.update_progress_card(
                        card_message_id,
                        render_lifecycle_progress(lifecycle_request),
                        streaming=True,
                    )
                    outcome = execute_lifecycle_request(
                        settings,
                        worker_store,
                        worker_gateway,
                        open_id,
                        lifecycle_request,
                    )
                    reply = render_lifecycle_result(lifecycle_request, outcome)
                worker_gateway.update_progress_card(
                    card_message_id,
                    reply,
                    streaming=False,
                )
                try:
                    worker_store.append_dialog_turn(
                        settings.app_id,
                        open_id,
                        memory_scope,
                        user_message,
                        reply,
                        intent="exit_game",
                    )
                except Exception:
                    LOGGER.exception("保存退出游戏对话失败")
                return
            if decision.result.intent == "scene" and visible_context is not None:
                effective_message = (
                    routing.promote(user_message)
                    if routing is not None and routing.should_promote(user_message)
                    else user_message
                )
                clear_routing_context(
                    worker_store,
                    app_id=settings.app_id,
                    open_id=open_id,
                )
                complete_private_scene_card(
                    open_id,
                    effective_message,
                    visible_context,
                    card_message_id,
                    memory_scope,
                )
                return
            worker_capabilities = CapabilityService(settings, worker_store)
            if decision.result.intent == "self_identity":
                reply = IdentityService(worker_store, worker_gateway).reply(
                    open_id=open_id,
                    chat_type="p2p",
                )
            elif decision.result.intent == "social_bridge":
                social = social_reply_service.reply(
                    user_message=user_message,
                    phase=phase,
                )
                reply = social.text
                if social.usage.total_tokens:
                    worker_store.record_llm_usage(
                        owner_open_id=open_id,
                        draft_id=None,
                        agent_name="SocialReplyService",
                        purpose="social_bridge_reply",
                        model_name=settings.llm_social_model,
                        input_tokens=social.usage.input_tokens,
                        output_tokens=social.usage.output_tokens,
                        total_tokens=social.usage.total_tokens,
                    )
                LOGGER.info(
                    "轻度闲聊回复完成：mode=%s fallback=%s tokens=%s",
                    social.mode,
                    social.fallback_used,
                    social.usage.total_tokens,
                )
            else:
                reply = render_intent_reply(
                    decision.result.intent,
                    settings=settings,
                    capabilities=worker_capabilities,
                    open_id=open_id,
                    phase=phase,
                )
            worker_gateway.update_progress_card(
                card_message_id, reply, streaming=False
            )
            remember_routing_context(
                worker_store,
                app_id=settings.app_id,
                open_id=open_id,
                phase=phase,
                domain_key=memory_scope,
                intent=decision.result.intent,
                user_message=user_message,
                assistant_reply=reply,
            )
        except Exception as exc:
            LOGGER.exception("意图兜底失败")
            try:
                worker_gateway.update_progress_card(
                    card_message_id,
                    (
                        friendly_usage_limit_message("intent")
                        if is_model_usage_limit_error(exc)
                        else "我还没判断准你想问什么。可以换一种更具体的说法。"
                    ),
                    streaming=False,
                )
            except Exception:
                LOGGER.exception("更新意图兜底失败卡片失败")
        finally:
            worker_store.close()

    def complete_reset_scope_fallback_card(
        open_id: str,
        user_message: str,
        card_message_id: str,
    ) -> None:
        worker_store = Store(settings)
        worker_gateway = FeishuGateway(settings)
        try:
            context = load_reset_flow_context(settings, worker_store, open_id)
            decision = intent_fallback.classify(
                phase="reset_scope",
                user_message=user_message,
                recent_dialog=[],
                decision_context={
                    "pending_type": context.pending_type,
                    "draft_stage": context.draft_stage,
                    "has_story_editor": context.has_story_editor,
                    "has_draft": context.has_draft,
                    "has_running_session": context.has_session,
                    "session_player_count": context.session_player_count,
                    "is_session_owner": context.is_session_owner,
                    "is_admin": context.is_admin,
                },
            )
            if not decision.cache_hit and decision.usage.total_tokens:
                worker_store.record_llm_usage(
                    owner_open_id=open_id,
                    draft_id=context.draft_id,
                    agent_name="IntentRouterAgent",
                    purpose="reset_scope_fallback",
                    model_name=settings.llm_intent_model,
                    input_tokens=decision.usage.input_tokens,
                    output_tokens=decision.usage.output_tokens,
                    total_tokens=decision.usage.total_tokens,
                )
            try:
                requested_scope = ResetScope(
                    str(decision.result.reset_scope or "unclear")
                )
            except ValueError:
                requested_scope = ResetScope.UNCLEAR
            scope = effective_reset_scope(context, requested_scope)
            scopes = available_reset_scopes(context)
            if (
                decision.result.intent == "unclear"
                or decision.result.confidence < 0.75
                or scope == ResetScope.UNCLEAR
            ):
                worker_gateway.update_card(
                    card_message_id,
                    build_reset_scope_card(context, scopes),
                )
                return
            if scope not in scopes:
                worker_gateway.update_card(
                    card_message_id,
                    build_reset_scope_card(context, scopes),
                )
                return
            if reset_scope_requires_confirmation(scope):
                pending_confirmation = create_reset_confirmation(
                    settings,
                    worker_store,
                    open_id,
                    context,
                    scope,
                )
                worker_gateway.update_card(
                    card_message_id,
                    build_reset_confirmation_card(
                        context,
                        scope,
                        confirmation_id=pending_confirmation.confirmation_id,
                    ),
                )
                return
            result_card = ResetWorkflowExecutor(
                settings,
                worker_store,
            ).execute_immediate(
                open_id,
                scope,
                card_message_id=card_message_id,
            )
            worker_gateway.update_card(card_message_id, result_card)
        except Exception as exc:
            LOGGER.exception("重置范围 Mini 兜底失败")
            try:
                context = load_reset_flow_context(settings, worker_store, open_id)
                worker_gateway.update_card(
                    card_message_id,
                    build_reset_scope_card(
                        context,
                        available_reset_scopes(context),
                        notice=(
                            friendly_usage_limit_message("intent")
                            if is_model_usage_limit_error(exc)
                            else reset_turn.message
                        ),
                    ),
                )
            except Exception:
                LOGGER.exception("更新重置范围兜底卡失败")
        finally:
            worker_store.close()

    def compact_world_input_once(
        worker_store: Store,
        collection: WorldInputCollectionService,
        open_id: str,
        submitted,
    ):
        from .agents.world_compiler_agent import WorldCompilerAgent

        response = WorldCompilerAgent(settings).compact_world_input(
            current_compact_state=submitted.compact_state,
            new_segments=[segment.to_payload() for segment in submitted.segments],
        )
        worker_store.record_llm_usage(
            owner_open_id=open_id,
            draft_id=submitted.draft_id,
            agent_name="WorldCompilerAgent",
            purpose="world_input_compaction",
            model_name=settings.llm_model,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
            total_tokens=response.usage.total_tokens,
        )
        return collection.apply_compaction(
            open_id,
            collection_id=submitted.collection_id,
            compact_state=response.state.model_dump(mode="json"),
        )

    def exact_world_discovery_tokens(
        creation,
        open_id: str,
        description: str,
        *,
        initial: bool,
    ) -> int:
        from .providers.llm import count_volcengine_tokens

        texts = creation.world_discovery_tokenization_texts(
            open_id,
            description,
            initial=initial,
        )
        return count_volcengine_tokens(settings, texts).total_tokens

    def complete_world_input_compaction(
        open_id: str,
        card_message_id: str,
    ) -> None:
        worker_store = Store(settings)
        worker_gateway = FeishuGateway(settings)
        collection = world_input_collection(worker_store)
        submitted = None
        try:
            submitted = collection.current(open_id)
            if submitted.state != "compacting":
                raise WorldInputError("当前世界描述不在可整理状态。")
            compacted = compact_world_input_once(
                worker_store,
                collection,
                open_id,
                submitted,
            )
            worker_gateway.update_card(
                card_message_id,
                build_world_input_card(compacted),
            )
        except Exception as exc:
            LOGGER.exception("压缩卡片世界描述失败")
            try:
                if submitted is not None:
                    restored = collection.restore(open_id, submitted)
                    worker_gateway.update_card(
                        card_message_id,
                        build_world_input_card(
                            restored,
                            error=(
                                friendly_usage_limit_message("world_input")
                                if is_model_usage_limit_error(exc)
                                else "这次整理没有完成，原始分段仍然保留，可以继续或稍后重试。"
                            ),
                        ),
                    )
                else:
                    worker_gateway.update_progress_card(
                        card_message_id,
                        (
                            friendly_usage_limit_message("world_input")
                            if is_model_usage_limit_error(exc)
                            else "这次整理没有完成，请重新打开自由创建。"
                        ),
                        streaming=False,
                    )
            except Exception:
                LOGGER.exception("恢复压缩前世界输入失败")
        finally:
            worker_store.close()

    def complete_collected_world_input(
        open_id: str,
        card_message_id: str,
    ) -> None:
        from .application.creation import WorldCreationService

        worker_store = Store(settings)
        worker_gateway = FeishuGateway(settings)
        collection = world_input_collection(worker_store)
        submitted = None
        try:
            submitted = collection.current(open_id)
            if submitted.state != "processing":
                raise WorldInputError("当前世界描述还没有提交完成。")
            description = submitted.combined_text
            creation = WorldCreationService(
                settings,
                worker_store,
                intent_classifier=intent_fallback,
            )
            hard_limit = (
                settings.world_input_model_context_tokens
                - settings.world_input_context_reserve_tokens
            )
            input_tokens = exact_world_discovery_tokens(
                creation,
                open_id,
                description,
                initial=submitted.mode == "initial",
            )
            LOGGER.info(
                "世界发现完整请求预检：input_tokens=%s hard_limit=%s compact_version=%s",
                input_tokens,
                hard_limit,
                submitted.compact_version,
            )
            if input_tokens >= hard_limit:
                forced = collection.force_compaction_for_finish(
                    open_id,
                    collection_id=submitted.collection_id,
                )
                if forced.should_process:
                    submitted = forced.state
                    compacted = compact_world_input_once(
                        worker_store,
                        collection,
                        open_id,
                        submitted,
                    )
                    submitted = collection.begin_finish(
                        open_id,
                        collection_id=compacted.collection_id,
                    ).state
                    description = submitted.combined_text
                    input_tokens = exact_world_discovery_tokens(
                        creation,
                        open_id,
                        description,
                        initial=submitted.mode == "initial",
                    )
                    LOGGER.info(
                        "强制压缩后再次预检：input_tokens=%s hard_limit=%s compact_version=%s",
                        input_tokens,
                        hard_limit,
                        submitted.compact_version,
                    )
                if input_tokens >= hard_limit:
                    raise WorldInputContextLimitError(input_tokens, hard_limit)
            if submitted.mode == "initial":
                reply = creation.start_free(open_id, description)
            else:
                active = worker_store.active_world_draft(open_id)
                if (
                    active is None
                    or active.get("draft_id") != submitted.draft_id
                ):
                    raise WorldInputError("当前世界草稿已经变化，请重新打开自由创建。")
                reply = creation.continue_free_creative(open_id, description)

            if reply.action != "world_input_blocked":
                creation.archive_world_input_sources(
                    open_id,
                    source_segments=[
                        segment.to_payload()
                        for segment in submitted.source_segments
                    ],
                    compact_state=submitted.compact_state,
                    compact_version=submitted.compact_version,
                    revision=submitted.revision,
                    revision_history=submitted.revision_history,
                )

            active = worker_store.active_world_draft(open_id)
            active_brief = dict(active.get("brief_json") or {}) if active else {}
            if (
                active is not None
                and active.get("mode") == "free_description"
                and active_brief.get("_stage", "creative")
                in {"creative", "creative_form"}
                and not reply.ready
            ):
                if reply.action == "world_input_blocked":
                    carried_segments = [
                        str(item.get("text") or "")
                        for item in active_brief.get("_source_segments", [])
                        if str(item.get("text") or "").strip()
                    ]
                    carried_history = [
                        str(item)
                        for item in active_brief.get("_input_revisions", [])
                        if str(item).strip()
                    ]
                    carried_text = "\n\n".join(carried_segments)
                    if carried_history and carried_history[-1] == carried_text:
                        carried_history = carried_history[:-1]
                    carried_revision = int(active_brief.get("_input_revision", 0))
                else:
                    carried_segments = list(submitted.source_texts)
                    carried_history = list(submitted.revision_history)
                    carried_revision = submitted.revision
                next_state = collection.start(
                    open_id,
                    prompt=reply.text,
                    mode="supplement",
                    draft_id=active["draft_id"],
                    segments=carried_segments,
                    revision=carried_revision,
                    revision_history=carried_history,
                )
                worker_gateway.update_card(
                    card_message_id,
                    build_world_input_card(next_state),
                )
                collection.bind_card_message(
                    open_id,
                    card_message_id,
                    collection_id=next_state.collection_id,
                    replace_existing=True,
                )
            elif reply.action == "select_players":
                collection.complete(open_id)
                worker_gateway.update_card(
                    card_message_id,
                    build_world_input_submitted_card(
                        submitted,
                        status="accepted",
                    ),
                )
                worker_gateway.send_card(
                    "open_id",
                    open_id,
                    current_player_selection_card(worker_store, open_id),
                )
            elif reply.action == "collect_world_input":
                next_card = current_world_input_card(worker_store, open_id)
                worker_gateway.update_card(
                    card_message_id,
                    next_card,
                )
                next_state = collection.current(open_id)
                collection.bind_card_message(
                    open_id,
                    card_message_id,
                    collection_id=next_state.collection_id,
                    replace_existing=True,
                )
            else:
                collection.complete(open_id)
                worker_gateway.update_card(
                    card_message_id,
                    build_world_input_submitted_card(
                        submitted,
                        status="accepted",
                    ),
                )
                worker_gateway.send_text(
                    "open_id",
                    open_id,
                    reply.text,
                )
        except WorldInputContextLimitError as exc:
            LOGGER.warning(
                "世界输入触发上下文硬保护：open_id=%s input_tokens=%s hard_limit=%s",
                open_id,
                exc.input_tokens,
                exc.hard_limit,
            )
            try:
                if submitted is not None:
                    blocked = collection.mark_context_blocked(open_id, submitted)
                    worker_gateway.update_card(
                        card_message_id,
                        build_world_input_submitted_card(
                            blocked,
                            status="context_limit",
                        ),
                    )
                    worker_gateway.send_text(
                        "open_id",
                        open_id,
                        "这份世界描述内容太多，暂时无法继续整理。"
                        "已经保存的内容不会丢失。请取消当前创建后，"
                        "用更聚焦的设定重新开始。",
                    )
            except Exception:
                LOGGER.exception("写入世界输入硬保护状态失败")
        except Exception as exc:
            LOGGER.exception("处理卡片世界描述失败")
            try:
                if submitted is not None:
                    restored = collection.restore(open_id, submitted)
                    worker_gateway.update_card(
                        card_message_id,
                        build_world_input_submitted_card(
                            submitted,
                            status="failed",
                        ),
                    )
                    retry_card_message_id = worker_gateway.send_card(
                        "open_id",
                        open_id,
                        build_world_input_card(
                            restored,
                            error=(
                                friendly_usage_limit_message("world_input")
                                if is_model_usage_limit_error(exc)
                                else "这次整理没有完成，内容仍然保留。请重试完成描述。"
                            ),
                        ),
                    )
                    collection.bind_card_message(
                        open_id,
                        retry_card_message_id,
                        collection_id=restored.collection_id,
                        replace_existing=True,
                    )
                else:
                    worker_gateway.update_progress_card(
                        card_message_id,
                        (
                            friendly_usage_limit_message("world_input")
                            if is_model_usage_limit_error(exc)
                            else "这次整理没有完成，请重新打开自由创建。"
                        ),
                        streaming=False,
                    )
            except Exception:
                LOGGER.exception("恢复世界输入卡片失败")
        finally:
            worker_store.close()

    def prompt_running_session_replacement(
        message_id: str,
        open_id: str,
        ready_draft: dict,
        running_session: dict,
    ) -> None:
        title = ready_draft["brief_json"].get("theme", "新的世界")
        payload = build_replacement_pending(
            ready_draft_id=ready_draft["draft_id"],
            ready_title=title,
            running_session_id=running_session["session_id"],
            running_title=running_session.get("title") or "上一局",
        )
        store.set_pending_interaction(
            settings.app_id,
            open_id,
            REPLACE_RUNNING_SESSION_INTERACTION,
            payload,
        )
        pending = load_replacement_pending(
            {
                "interaction_type": REPLACE_RUNNING_SESSION_INTERACTION,
                "payload_json": payload,
            }
        )
        gateway.reply_text(message_id, render_replacement_question(pending))

    def clear_deployment_pending(
        target_store: Store,
        open_id: str,
        draft_id: str,
        task_id: str,
    ) -> None:
        pending = target_store.pending_interaction(settings.app_id, open_id)
        if matches_deployment_pending(
            pending,
            draft_id=draft_id,
            task_id=task_id,
        ):
            target_store.clear_pending_interaction(settings.app_id, open_id)

    def complete_world_deployment(
        open_id: str,
        draft_id: str,
        task_id: str,
        title: str,
        card_message_id: str,
    ) -> None:
        worker_store = Store(settings)
        worker_gateway = FeishuGateway(settings)
        stage = "compiling"

        def update_task_card(text: str, *, streaming: bool) -> None:
            try:
                worker_gateway.update_progress_card(
                    card_message_id,
                    text,
                    streaming=streaming,
                )
            except Exception:
                LOGGER.exception(
                    "更新世界部署任务卡失败：draft_id=%s stage=%s",
                    draft_id,
                    stage,
                )

        try:
            current_draft = worker_store.ready_world_draft(open_id)
            if current_draft is None or current_draft["draft_id"] != draft_id:
                raise WorldDraftChangedError("等待开局的世界草稿已经变化")

            def mark_deploying() -> None:
                nonlocal stage
                stage = "deploying"
                update_task_card(progress_copy("deploying"), streaming=True)

            result = WorldCreationOrchestrator(
                settings,
                worker_store,
            ).confirm(
                open_id,
                on_compiled=mark_deploying,
            )
            worker_store.set_session_status(
                result.deployment.session_id,
                "running",
            )
            deployed_session = worker_store.session_by_id(
                result.deployment.session_id
            )
            deployed_plan = (
                deployed_session.get("game_plan")
                if deployed_session is not None
                else {}
            ) or {}
            update_task_card(
                deployment_success_text(
                    title,
                    single_player=int(deployed_plan.get("player_count") or 1)
                    == 1,
                    media_notice=result.deployment.media_notice,
                ),
                streaming=False,
            )
            LOGGER.info(
                "世界后台部署完成：draft_id=%s session_id=%s used_llm=%s tokens=%s",
                draft_id,
                result.deployment.session_id,
                result.used_llm,
                result.llm_tokens,
            )
        except RunningSessionConflictError:
            LOGGER.exception("后台开局时检测到运行中游戏：draft_id=%s", draft_id)
            update_task_card(
                (
                    "⚠️ **开局暂时停下了**\n\n"
                    "准备期间检测到另一局仍在运行。新世界还在，"
                    "再次说“开始吧”时，我会先确认是否结束上一局。"
                ),
                streaming=False,
            )
        except Exception as exc:
            LOGGER.exception(
                "后台确认创建失败：draft_id=%s stage=%s",
                draft_id,
                stage,
            )
            failure_text = deployment_failure_text(exc, stage=stage)
            if stage == "compiling":
                try:
                    worker_gateway.update_card(
                        card_message_id,
                        build_world_deployment_failure_card(
                            failure_text,
                            world_title=title,
                            draft_id=draft_id,
                        ),
                    )
                except Exception:
                    LOGGER.exception("更新世界编译失败操作卡失败")
                    update_task_card(failure_text, streaming=False)
            else:
                update_task_card(failure_text, streaming=False)
        finally:
            try:
                clear_deployment_pending(
                    worker_store,
                    open_id,
                    draft_id,
                    task_id,
                )
            except Exception:
                LOGGER.exception("清理世界部署 pending 失败：draft_id=%s", draft_id)
            deployment_attempts.finish(open_id, draft_id, task_id)
            worker_store.close()

    def deploy_ready_world(message_id: str, open_id: str) -> None:
        ready_draft = store.ready_world_draft(open_id)
        if ready_draft is None:
            gateway.reply_text(
                message_id,
                "现在没有等待开局的世界。可以先选择模板，或者描述一个新世界。",
            )
            return
        if (
            ready_draft.get("mode") == "free_description"
            and not dict(ready_draft.get("brief_json") or {}).get(
                "_user_hook_ready"
            )
        ):
            from .application.creation import WorldCreationService

            reply = WorldCreationService(
                settings,
                store,
                intent_classifier=intent_fallback,
            ).reopen_free_story_for_missing_hook(open_id)
            gateway.reply_text(message_id, reply.text)
            return
        title = (
            ready_draft["brief_json"].get("theme", "新的世界")
            or "新的世界"
        )
        running_session = load_creation_conflict(store, open_id)
        if running_session is not None:
            prompt_running_session_replacement(
                message_id,
                open_id,
                ready_draft,
                running_session,
            )
            return
        draft_id = ready_draft["draft_id"]
        task_id = deployment_attempts.begin(open_id, draft_id)
        if task_id is None:
            gateway.reply_text(
                message_id,
                "这个世界正在准备中，不需要重复开始。完成后我会在这里更新结果。",
            )
            return
        store.set_pending_interaction(
            settings.app_id,
            open_id,
            WORLD_DEPLOYMENT_INTERACTION,
            build_deployment_pending(
                draft_id=draft_id,
                task_id=task_id,
                title=title,
            ),
        )
        try:
            card_message_id = gateway.reply_progress_card(
                message_id,
                progress_copy("compiling_world"),
            )
            deployment_executor.submit(
                complete_world_deployment,
                open_id,
                draft_id,
                task_id,
                title,
                card_message_id,
            )
        except Exception:
            deployment_attempts.finish(open_id, draft_id, task_id)
            clear_deployment_pending(store, open_id, draft_id, task_id)
            raise

    def complete_game_restart(
        open_id: str,
        restart_plan: GameRestartPlan,
        card_message_id: str,
        clear_conversation_after: bool = False,
        source_schema_v2: bool = False,
    ) -> None:
        worker_store = Store(settings)
        worker_gateway = FeishuGateway(settings)
        try:
            result = restart_single_game(
                settings,
                worker_store,
                worker_gateway,
                open_id,
                restart_plan,
            )
            if clear_conversation_after:
                worker_store.clear_dialog_memory(settings.app_id, open_id)
            worker_gateway.update_progress_card(
                card_message_id,
                (
                    f"✅ **《{restart_plan.title}》重新开场了**\n\n"
                    "新的游戏群已经建好；场景图、线索文档和语音沿用上一局"
                    "已经准备好的资源，没有重新生成。"
                ),
                streaming=False,
                schema_v2=source_schema_v2,
            )
            LOGGER.info(
                "游戏重新初始化完成：source_session_id=%s new_session_id=%s reused_resources=%s",
                restart_plan.source_session_id,
                result.deployment.session_id,
                result.reused_resources,
            )
        except Exception as exc:
            LOGGER.exception("重新初始化游戏失败")
            worker_gateway.update_progress_card(
                card_message_id,
                (
                    "⚠️ **这次重开卡住了**\n\n"
                    f"{str(exc)}\n\n有点不巧，不过上一局的记录还在，再试一次不会丢。"
                ),
                streaming=False,
                schema_v2=source_schema_v2,
            )
        finally:
            with restart_lock:
                active_restarts.discard(open_id)
            worker_store.close()

    def handle_session_replacement_confirmation(
        message_id: str,
        open_id: str,
        user_message: str,
        raw_pending: dict,
    ) -> None:
        from .cleanup import cleanup_running_session_for_replacement

        pending = load_replacement_pending(raw_pending)
        if pending is None or pending.expired:
            store.clear_pending_interaction(settings.app_id, open_id)
            gateway.reply_text(
                message_id,
                "刚才的开局确认已经失效了。新世界还在，想开始时再告诉我。",
            )
            return
        ready_draft = store.ready_world_draft(open_id)
        if ready_draft is None or ready_draft["draft_id"] != pending.ready_draft_id:
            store.clear_pending_interaction(settings.app_id, open_id)
            gateway.reply_text(
                message_id,
                "准备开局的世界已经变了，我们先按现在的内容重新确认。",
            )
            return

        decision = parse_replacement_confirmation(user_message)
        confidence = 1.0 if decision is not None else 0.0
        if decision is None:
            classified = intent_fallback.classify(
                phase="replace_running_session",
                user_message=user_message,
                recent_dialog=None,
                decision_context=pending.decision_context(),
            )
            if not classified.cache_hit and classified.usage.total_tokens:
                store.record_llm_usage(
                    owner_open_id=open_id,
                    draft_id=pending.ready_draft_id,
                    agent_name="IntentRouterAgent",
                    purpose="replace_running_session_confirmation",
                    model_name=settings.llm_intent_model,
                    input_tokens=classified.usage.input_tokens,
                    output_tokens=classified.usage.output_tokens,
                    total_tokens=classified.usage.total_tokens,
                )
            intent = classified.result.intent
            confidence = classified.result.confidence
            decision = {
                "confirm_pending_action": "confirm",
                "reject_pending_action": "reject",
                "pending_action_question": "question",
            }.get(intent)

        if decision == "question":
            gateway.reply_text(
                message_id,
                "会解散上一局创建的临时群，删除临时线索文档并撤销权限。"
                "新世界不会受影响；清理完成后才会开始新一局。",
            )
            return
        if decision == "reject":
            store.clear_pending_interaction(settings.app_id, open_id)
            gateway.reply_text(
                message_id,
                "好，上一局先留着。这个新世界也还在，想开始时再告诉我。",
            )
            return
        if decision != "confirm" or confidence < 0.9:
            gateway.reply_text(
                message_id,
                "你是想先结束上一局并开始这个新世界，还是先保留上一局？",
            )
            return

        result = cleanup_running_session_for_replacement(
            settings,
            open_id,
            store=store,
            gateway=gateway,
        )
        if not result.success:
            gateway.reply_text(
                message_id,
                "上一局还有一部分没有收好，新世界暂时没有开始。"
                "处理完成后，我再继续开局。",
            )
            return
        store.clear_pending_interaction(settings.app_id, open_id)
        deploy_ready_world(message_id, open_id)

    def handle_reset_confirmation_reply(
        message_id: str,
        open_id: str,
        user_message: str,
    ) -> bool:
        """Keep normal chat out of a draft while reset confirmation is pending."""
        pending = load_reset_confirmation(
            store.pending_interaction(settings.app_id, open_id)
        )
        if pending is None:
            return False
        if pending.expired:
            restore_previous_interaction(settings, store, open_id, pending)
            gateway.reply_text(
                message_id,
                "刚才的重置确认已经过期，当前内容没有变化。"
                "你这条消息也没有写进故事，请重新发送或再次发起重置。",
            )
            return True

        decision = parse_reset_confirmation_reply(user_message)
        if decision == "cancel":
            restore_previous_interaction(settings, store, open_id, pending)
            gateway.reply_card(message_id, build_reset_cancelled_card())
            return True
        if decision is None:
            context = load_reset_flow_context(settings, store, open_id)
            gateway.reply_card(
                message_id,
                build_reset_confirmation_card(
                    context,
                    pending.scope,
                    clear_conversation=pending.clear_conversation,
                    confirmation_id=pending.confirmation_id,
                ),
            )
            return True

        target = {
            "draft_id": pending.draft_id or "",
            "session_id": pending.session_id or "",
            "collection_id": pending.collection_id or "",
        }
        pending_context = load_reset_flow_context(settings, store, open_id)
        if not _reset_target_is_current(pending_context, target):
            store.clear_pending_interaction(settings.app_id, open_id)
            current = load_reset_flow_context(settings, store, open_id)
            gateway.reply_card(
                message_id,
                build_reset_scope_card(current, available_reset_scopes(current)),
            )
            return True

        # The executor must see the editor/selection interaction that existed
        # before the confirmation temporarily wrapped it.
        restore_previous_interaction(settings, store, open_id, pending)
        context = load_reset_flow_context(settings, store, open_id)
        reset_turn = ResetTurnOrchestrator(settings, store).plan_scope(
            context,
            ResetIntent(
                pending.scope,
                explicit=True,
                also_clear_conversation=pending.clear_conversation,
            ),
            confirmed=True,
            source="text_confirmation",
        )
        planned = reset_turn.plan.actions[0]
        scope = ResetScope(str(planned.payload.get("scope") or "unclear"))
        clear_conversation_after = bool(
            planned.payload.get("clear_conversation")
        )

        if scope in {
            ResetScope.STORY,
            ResetScope.CONFIG,
            ResetScope.DRAFT,
            ResetScope.CONVERSATION,
        }:
            try:
                result_card = ResetWorkflowExecutor(settings, store).execute_immediate(
                    open_id,
                    scope,
                )
                if (
                    clear_conversation_after
                    and scope != ResetScope.CONVERSATION
                ):
                    store.clear_dialog_memory(settings.app_id, open_id)
            except Exception as exc:
                gateway.reply_text(message_id, str(exc))
                return True
            gateway.reply_card(message_id, result_card)
            return True

        if scope == ResetScope.RECONFIGURE:
            try:
                reconfigure_plan = prepare_game_reconfigure(store, open_id)
            except Exception as exc:
                gateway.reply_text(message_id, str(exc))
                return True
            with restart_lock:
                if open_id in active_restarts:
                    gateway.reply_text(message_id, "这局正在处理重新配置。")
                    return True
                active_restarts.add(open_id)
            card_message_id = gateway.reply_progress_card(
                message_id,
                "正在收好上一局，并保留世界设定…",
            )
            deployment_executor.submit(
                complete_game_reconfigure,
                open_id,
                reconfigure_plan,
                card_message_id,
                clear_conversation_after,
            )
            return True

        if scope == ResetScope.RESTART:
            try:
                restart_plan = prepare_game_restart(store, open_id)
            except Exception as exc:
                gateway.reply_text(message_id, str(exc))
                return True
            with restart_lock:
                if open_id in active_restarts:
                    gateway.reply_text(message_id, "这局正在重新初始化。")
                    return True
                active_restarts.add(open_id)
            card_message_id = gateway.reply_progress_card(
                message_id,
                "正在清理旧群和线索，然后用同一世界创建一个新开场。",
            )
            deployment_executor.submit(
                complete_game_restart,
                open_id,
                restart_plan,
                card_message_id,
                clear_conversation_after,
            )
            return True

        if scope in {ResetScope.GAME, ResetScope.ALL_GAMES}:
            if not (
                context.is_session_owner
                or context.is_admin
            ):
                gateway.reply_text(
                    message_id,
                    (
                        "只有当前游戏发起人或系统管理员可以重置这局。"
                        if scope == ResetScope.GAME
                        else "只有游戏发起人或系统管理员可以清理所有游戏。"
                    ),
                )
                return True
            with game_reset_lock:
                if open_id in active_game_resets:
                    gateway.reply_text(message_id, "整个游戏正在重置中。")
                    return True
                active_game_resets.add(open_id)
            card_message_id = gateway.reply_progress_card(
                message_id,
                (
                    "正在取消草稿，并清理当前游戏、临时群、文档和权限。"
                    if scope == ResetScope.GAME
                    else "正在取消草稿，并清理你创建过的所有游戏、临时群、文档和权限。"
                ),
            )
            if scope == ResetScope.GAME:
                deployment_executor.submit(
                    complete_game_reset,
                    open_id,
                    context.session_owner_open_id or open_id,
                    card_message_id,
                    clear_conversation_after,
                )
            else:
                deployment_executor.submit(
                    complete_all_games_reset,
                    open_id,
                    card_message_id,
                    clear_conversation_after,
                )
            return True

        gateway.reply_text(message_id, "这次重置范围已经失效，请重新发起。")
        return True

    def handle_message(data: P2ImMessageReceiveV1) -> None:
        event = data.event
        message = event.message
        sender = event.sender.sender_id.open_id
        text = strip_message_mentions(
            extract_text(message.content),
            getattr(message, "mentions", None),
        )
        from .application.channel_policy import ChannelPolicy

        chat_type = getattr(message, "chat_type", "")
        is_private_chat = ChannelPolicy.is_private(chat_type)
        LOGGER.info("收到消息：open_id=%s, message_id=%s", sender, message.message_id)

        if message.message_type == "text" and text.casefold() == "ping":
            gateway.reply_text(message.message_id, "pong")
            LOGGER.info("已回复 pong")
            return

        if not is_private_chat:
            if message.message_type == "text" and is_self_identity_query(text):
                gateway.reply_text(
                    message.message_id,
                    IdentityService(store, gateway).reply(
                        open_id=sender,
                        chat_type=chat_type,
                        chat_id=str(getattr(message, "chat_id", "") or ""),
                    ),
                )
            elif message.message_type == "text" and is_model_identity_query(text):
                gateway.reply_text(
                    message.message_id,
                    model_identity_reply(settings.llm_model),
                )
            else:
                from .application.game_channel_router import (
                    GameChannelRouter,
                    GameplayChannelRoute,
                )
                from .application.private_scene import PrivateSceneService

                if message.message_type != "text":
                    gateway.reply_text(
                        message.message_id,
                        "当前单人世界先支持文字行动。你可以直接说想调查、前往或询问什么。",
                    )
                    return
                chat_id = str(getattr(message, "chat_id", "") or "")
                channel_decision = GameChannelRouter(store).resolve(
                    chat_type=chat_type,
                    open_id=sender,
                    chat_id=chat_id,
                )
                group_context = channel_decision.context
                if channel_decision.route == GameplayChannelRoute.POSTGAME_GROUP:
                    gateway.reply_text(
                        message.message_id,
                        ChannelPolicy.finished_group_reply(
                            str((group_context or {}).get("title") or "这局游戏")
                        ),
                    )
                    return
                if channel_decision.route != GameplayChannelRoute.SINGLE_GROUP:
                    gateway.reply_text(
                        message.message_id,
                        ChannelPolicy.public_group_reply(),
                    )
                    return

                try:
                    chat_user_count = gateway.get_chat_user_count(chat_id)
                except Exception:
                    LOGGER.exception("核对单人游戏群成员数失败：chat_id=%s", chat_id)
                    gateway.reply_text(
                        message.message_id,
                        "暂时无法确认这个单人游戏群的成员状态，因此没有执行行动。稍后再试一次。",
                    )
                    return
                if chat_user_count != 1:
                    gateway.reply_text(
                        message.message_id,
                        "这局按单人模式创建，但群成员已经发生变化。为了避免角色信息泄漏，"
                        "剧情已暂停；请回到机器人私聊结束本局或重新创建多人游戏。",
                    )
                    return

                group_lifecycle = parse_lifecycle_request(text)
                group_admin_command = (
                    is_admin_menu_query(text)
                    or text in {SYSTEM_STATUS_COMMAND, LLM_TEST_COMMAND}
                )
                if (
                    group_lifecycle is not None
                    or parse_reset_intent(text) is not None
                    or is_restart_game_request(text)
                    or group_admin_command
                ):
                    gateway.reply_text(
                        message.message_id,
                        "这项游戏外操作请回到机器人私聊完成。当前剧情和游戏状态都没有变化。",
                    )
                    return

                preparation = PrivateSceneService(settings, store).prepare(
                    sender,
                    text,
                )
                if not preparation.handled:
                    gateway.reply_text(
                        message.message_id,
                        ChannelPolicy.public_group_reply(),
                    )
                    return
                if preparation.immediate_reply is not None:
                    gateway.reply_text(
                        message.message_id,
                        preparation.immediate_reply.text
                        or "直接告诉我你想调查、询问或前往哪里。",
                    )
                    return
                card_message_id = gateway.reply_progress_card(
                    message.message_id,
                    progress_copy("playing_scene"),
                )
                llm_executor.submit(
                    complete_private_scene_card,
                    sender,
                    text,
                    preparation.visible_context or {},
                    card_message_id,
                    preparation.memory_scope
                    or f"session:{group_context['session_id']}",
                    chat_id,
                )
            return

        codename = parse_join_command(text) if message.message_type == "text" else None
        if codename:
            store.register_player(sender, codename)
            gateway.reply_text(
                message.message_id,
                f"已登记，代号：{codename}。你已同意加入测试游戏；游戏可能创建临时群和文档，结束后会清理。",
            )
            LOGGER.info("玩家已登记：open_id=%s", sender)
            return

        historical_cleanup = (
            resolve_finished_session_cleanup(store, sender, text)
            if message.message_type == "text"
            else None
        )
        if historical_cleanup is not None:
            if len(historical_cleanup.candidates) == 1:
                cleanup_card = build_historical_cleanup_confirmation_card(
                    session_id=historical_cleanup.candidates[0].session_id,
                    title=historical_cleanup.candidates[0].title,
                )
            elif historical_cleanup.clear_all:
                cleanup_card = build_historical_cleanup_many_confirmation_card(
                    historical_cleanup.candidates
                )
            else:
                cleanup_card = build_historical_cleanup_selection_card(
                    historical_cleanup.candidates
                )
            gateway.reply_card(
                message.message_id,
                cleanup_card,
            )
            return

        if message.message_type == "text" and is_restart_game_request(text):
            try:
                restart_plan = prepare_game_restart(store, sender)
            except Exception as exc:
                gateway.reply_text(message.message_id, str(exc))
                return
            with restart_lock:
                if sender in active_restarts:
                    gateway.reply_text(
                        message.message_id,
                        "这局已经在重新准备了，稍等一下就好。",
                    )
                    return
                active_restarts.add(sender)
            card_message_id = gateway.reply_progress_card(
                message.message_id,
                "好，这一局从头再来。我会新建游戏群，沿用已经准备好的场景、线索和语音。",
            )
            deployment_executor.submit(
                complete_game_restart,
                sender,
                restart_plan,
                card_message_id,
            )
            return

        reset_turn = (
            ResetTurnOrchestrator(settings, store).plan_message(sender, text)
            if message.message_type == "text"
            else None
        )
        if reset_turn is not None and reset_turn.handled:
            context = reset_turn.context
            planned = reset_turn.plan.actions[0]
            scope = ResetScope(str(planned.payload.get("scope") or "unclear"))
            clear_conversation_after = bool(
                planned.payload.get("clear_conversation")
            )
            if planned.kind == TurnActionKind.REQUEST_INTENT_FALLBACK:
                card_message_id = gateway.reply_progress_card(
                    message.message_id,
                    "我先确认你想重置哪一部分…",
                )
                llm_executor.submit(
                    complete_reset_scope_fallback_card,
                    sender,
                    text,
                    card_message_id,
                )
                return
            if planned.kind == TurnActionKind.PRESENT_RESET_SCOPES:
                gateway.reply_card(
                    message.message_id,
                    build_reset_scope_card(
                        context,
                        available_reset_scopes(context),
                    ),
                )
                return
            if planned.kind == TurnActionKind.PRESENT_RESET_CONFIRMATION:
                pending_confirmation = create_reset_confirmation(
                    settings,
                    store,
                    sender,
                    context,
                    scope,
                    clear_conversation=clear_conversation_after,
                )
                gateway.reply_card(
                    message.message_id,
                    build_reset_confirmation_card(
                        context,
                        scope,
                        clear_conversation=clear_conversation_after,
                        confirmation_id=pending_confirmation.confirmation_id,
                    ),
                )
                return
            try:
                result_card = ResetWorkflowExecutor(
                    settings,
                    store,
                ).execute_immediate(sender, scope)
                if (
                    clear_conversation_after
                    and scope != ResetScope.CONVERSATION
                ):
                    store.clear_dialog_memory(settings.app_id, sender)
            except Exception as exc:
                gateway.reply_text(message.message_id, str(exc))
                return
            gateway.reply_card(message.message_id, result_card)
            return

        if (
            message.message_type == "text"
            and handle_reset_confirmation_reply(
                message.message_id,
                sender,
                text,
            )
        ):
            return

        lifecycle_request = (
            parse_lifecycle_request(text)
            if message.message_type == "text"
            else None
        )
        if lifecycle_request is not None:
            lifecycle_plan = plan_lifecycle_actions(lifecycle_request)
            lifecycle_session = store.lifecycle_session_context(sender)
            lifecycle_scope = (
                f"session:{lifecycle_session['session_id']}"
                if lifecycle_session is not None
                else "lobby"
            )
            card_message_id = gateway.reply_progress_card(
                message.message_id,
                render_lifecycle_progress(lifecycle_request),
            )
            try:
                outcome = execute_lifecycle_request(
                    settings,
                    store,
                    gateway,
                    sender,
                    lifecycle_request,
                )
                reply = render_lifecycle_result(lifecycle_request, outcome)
                gateway.update_progress_card(
                    card_message_id,
                    reply,
                    streaming=False,
                )
            except Exception:
                gateway.update_progress_card(
                    card_message_id,
                    "⚠️ **这次没能完全收好**\n\n我明白你想退出或重置，"
                    "只是处理中碰到了一点问题。记录还在，重新试一次不会丢。",
                    streaming=False,
                )
                raise
            LOGGER.info("生命周期动作计划完成：actions=%s", lifecycle_plan.kinds)
            if not lifecycle_request.reset_conversation:
                try:
                    store.append_dialog_turn(
                        settings.app_id,
                        sender,
                        lifecycle_scope,
                        text,
                        reply,
                        intent="system_lifecycle",
                    )
                except Exception:
                    LOGGER.exception("保存确定性系统生命周期对话失败")
            return

        replacement_pending = (
            store.pending_interaction(settings.app_id, sender)
            if message.message_type == "text"
            else None
        )
        if (
            replacement_pending
            and replacement_pending["interaction_type"]
            == REPLACE_RUNNING_SESSION_INTERACTION
        ):
            handle_session_replacement_confirmation(
                message.message_id,
                sender,
                text,
                replacement_pending,
            )
            return

        if message.message_type == "text" and is_self_identity_query(text):
            reply = IdentityService(store, gateway).reply(
                open_id=sender,
                chat_type=getattr(message, "chat_type", ""),
                chat_id=str(getattr(message, "chat_id", "") or ""),
            )
            gateway.reply_text(message.message_id, reply)
            return

        if message.message_type == "text" and is_model_identity_query(text):
            identity_reply = model_identity_reply(settings.llm_model)
            reply_and_remember(
                message.message_id,
                sender,
                text,
                identity_reply,
                intent="model_identity",
            )
            return

        if message.message_type == "text" and is_help_query(text):
            help_text = capabilities.help_text(sender)
            reply_and_remember(
                message.message_id,
                sender,
                text,
                help_text,
                intent="help",
                card=build_markdown_info_card(
                    title="🧭 现在可以做什么",
                    markdown_content=help_text,
                    template="blue",
                ),
            )
            return

        if message.message_type == "text" and is_reselect_template_request(text):
            from .application.creation import WorldCreationService

            active_scene = store.private_scene_context(sender)
            if active_scene is not None:
                gateway.reply_text(
                    message.message_id,
                    "这局还在进行中。想换模板的话，需要先退出当前游戏。",
                )
                return
            creation = WorldCreationService(settings, store)
            slots = extract_creation_preference_slots(text)
            reply = (
                creation.restart_template_selection(
                    sender,
                    preferred_play_mode=slots.play_mode,
                    preferred_player_count=slots.player_count,
                    preferred_content_scale=slots.content_scale,
                )
                if store.active_world_draft(sender)
                else creation.start_template(
                    sender,
                    preferred_play_mode=slots.play_mode,
                    preferred_player_count=slots.player_count,
                    preferred_content_scale=slots.content_scale,
                )
            )
            reply_creation_result(message.message_id, sender, reply)
            return

        if message.message_type == "text" and is_other_templates_query(text):
            from .application.creation import WorldCreationService

            reply_and_remember(
                message.message_id,
                sender,
                text,
                WorldCreationService(settings, store).no_other_templates_text(),
                intent="template_catalog",
            )
            return

        if message.message_type == "text" and is_template_catalog_query(text):
            from .application.creation import WorldCreationService

            creation = WorldCreationService(settings, store)
            if store.active_world_draft(sender) or store.private_scene_context(sender):
                catalog_text = creation.catalog_text()
            else:
                catalog_text = creation.start_template(sender).text
            reply_and_remember(
                message.message_id,
                sender,
                text,
                catalog_text,
                intent="template_catalog",
                card=build_markdown_info_card(
                    title="🎭 可选的世界",
                    markdown_content=catalog_text,
                    template="purple",
                ),
            )
            return

        if message.message_type == "text" and is_admin_menu_query(text):
            admin_text = capabilities.admin_menu_text(sender)
            reply_and_remember(
                message.message_id,
                sender,
                text,
                admin_text,
                intent="help",
                card=build_markdown_info_card(
                    title="🛠️ 管理员入口",
                    markdown_content=admin_text,
                    template="grey",
                ),
            )
            return

        if message.message_type == "text" and text == SYSTEM_STATUS_COMMAND:
            status_text = capabilities.system_status_text(sender)
            reply_and_remember(
                message.message_id,
                sender,
                text,
                status_text,
                intent="help",
                card=build_markdown_info_card(
                    title="🧭 系统状态",
                    markdown_content=status_text,
                    template="turquoise",
                ),
            )
            return

        turn_context = None
        if message.message_type == "text":
            turn_context = TurnContext.load(
                store,
                app_id=settings.app_id,
                open_id=sender,
            )
            active_draft = turn_context.active_draft
            has_active_draft = turn_context.has_active_draft
            has_private_scene = turn_context.has_private_scene
            has_active_game_session = turn_context.has_active_game_session
            creation_phase = turn_context.creation_phase
            product_reply = product_help_reply(
                text, image_enabled=settings.image_enabled
            )
            if product_reply:
                product_intent = product_intent_label(
                    text, image_enabled=settings.image_enabled
                )
                info_card = (
                    build_markdown_info_card(
                        title=(
                            "🎮 飞书剧本杀怎么玩"
                            if product_intent == "game_modes"
                            else "🧭 现在可以做什么"
                        ),
                        markdown_content=product_reply,
                        template="blue",
                    )
                    if product_intent in {"game_modes", "help"}
                    else None
                )
                reply_and_remember(
                    message.message_id,
                    sender,
                    text,
                    product_reply,
                    intent=product_intent,
                    card=info_card,
                )
                return
            external_reply = (
                obvious_external_reply(text)
                if (
                    not has_active_draft
                    and not has_private_scene
                    and not has_active_game_session
                )
                else None
            )
            if external_reply:
                gateway.reply_text(message.message_id, external_reply)
                return
            if has_active_draft and looks_like_product_question(text):
                card_message_id = gateway.reply_progress_card(
                    message.message_id,
                    progress_copy("creating_question"),
                )
                llm_executor.submit(
                    complete_intent_fallback_card,
                    sender,
                    text,
                    creation_phase,
                    card_message_id,
                    None,
                    active_draft["draft_id"],
                )
                return

        if message.message_type == "text" and (
            text == CONFIRM_CREATE_COMMAND
            or (
                (is_start_game_request(text) or is_immediate_start_request(text))
                and turn_context is not None
                and turn_context.ready_draft is not None
            )
        ):
            deploy_ready_world(message.message_id, sender)
            return

        pending = turn_context.pending if turn_context is not None else None
        if (
            message.message_type == "text"
            and pending
            and pending["interaction_type"] == "template_selection"
        ):
            creation_turn = CreationTurnOrchestrator(
                settings,
                store,
            ).continue_pending(sender, text, pending)
            if creation_turn.handled:
                if creation_turn.deploy_requested:
                    deploy_ready_world(message.message_id, sender)
                elif creation_turn.reply is not None:
                    reply_creation_result(
                        message.message_id,
                        sender,
                        creation_turn.reply,
                    )
                return

        template_entry = (
            parse_template_entry_request(text)
            if message.message_type == "text"
            else None
        )
        if message.message_type == "text" and template_entry is not None:
            from .application.creation import WorldCreationService

            creation = WorldCreationService(settings, store)
            reply = (
                creation.restart_template_selection(
                    sender,
                    preferred_play_mode=template_entry.play_mode,
                    preferred_player_count=template_entry.player_count,
                    preferred_content_scale=template_entry.content_scale,
                )
                if store.active_world_draft(sender)
                else creation.start_template(
                    sender,
                    preferred_play_mode=template_entry.play_mode,
                    preferred_player_count=template_entry.player_count,
                    preferred_content_scale=template_entry.content_scale,
                )
            )
            reply_creation_result(message.message_id, sender, reply)
            return

        free_description = (
            parse_free_create_request(text)
            if message.message_type == "text"
            else None
        )
        if message.message_type == "text" and free_description is not None:
            if not free_description:
                gateway.reply_text(
                    message.message_id,
                    "可以。直接告诉我你想进入什么样的世界，或者你想扮演谁。"
                    "一句话就够，我会根据你的回答继续问。",
                )
                return
            progress_message_id = gateway.reply_progress_card(
                message.message_id,
                intent_progress_copy("start_free", phase="lobby"),
            )
            llm_executor.submit(
                complete_natural_free_start,
                sender,
                free_description,
                progress_message_id,
            )
            return

        if (
            message.message_type == "text"
            and pending
            and pending["interaction_type"] == "free_description_input"
        ):
            creation_turn = CreationTurnOrchestrator(
                settings,
                store,
            ).continue_pending(sender, text, pending)
            if creation_turn.handled:
                if creation_turn.deploy_requested:
                    deploy_ready_world(message.message_id, sender)
                elif creation_turn.reply is not None:
                    reply_creation_result(
                        message.message_id,
                        sender,
                        creation_turn.reply,
                    )
                return

        if message.message_type == "text" and text == CANCEL_CREATE_COMMAND:
            from .application.creation import WorldCreationService

            reply = WorldCreationService(settings, store).cancel(sender)
            gateway.reply_text(message.message_id, reply.text)
            return

        if message.message_type == "text" and active_draft:
            active_stage = str(
                dict(active_draft.get("brief_json") or {}).get("_stage") or "creative"
            )
            if active_stage in {"creative", "creative_form"}:
                progress_message_id = gateway.reply_progress_card(
                    message.message_id,
                    progress_copy("creating"),
                )
                llm_executor.submit(
                    complete_natural_creation_turn,
                    sender,
                    text,
                    str(active_draft["draft_id"]),
                    progress_message_id,
                )
                return
            try:
                creation_turn = CreationTurnOrchestrator(
                    settings,
                    store,
                    intent_classifier=intent_fallback,
                ).continue_draft(sender, text)
                if creation_turn.needs_intent_fallback:
                    card_message_id = gateway.reply_progress_card(
                        message.message_id,
                        progress_copy("creating"),
                    )
                    llm_executor.submit(
                        complete_intent_fallback_card,
                        sender,
                        text,
                        f"creation:{active_draft['brief_json'].get('_stage', 'creative')}",
                        card_message_id,
                        None,
                        active_draft["draft_id"],
                    )
                elif creation_turn.deploy_requested:
                    deploy_ready_world(message.message_id, sender)
                elif creation_turn.reply is not None:
                    reply_creation_result(
                        message.message_id,
                        sender,
                        creation_turn.reply,
                    )
                    if creation_turn.reply.usage:
                        LOGGER.info(
                            "创建对话 LLM 用量：total=%s",
                            creation_turn.reply.usage.total_tokens,
                        )
            except Exception as exc:
                LOGGER.exception("补充世界细节失败")
                gateway.reply_text(
                    message.message_id,
                    (
                        friendly_usage_limit_message("world_input")
                        if is_model_usage_limit_error(exc)
                        else "我刚才没理解你的意思，不过前面的设定都还在。你不用重来，可以再说一遍，或者只说想改哪一处。"
                    ),
                )
            return

        if message.message_type == "text" and text == LLM_TEST_COMMAND:
            if not capabilities.is_admin(sender):
                gateway.reply_text(
                    message.message_id,
                    "AI 测试是管理员调试功能。你可以正常创建或参加游戏。",
                )
                return
            from .agents.narrative_agent import NarrativeAgent

            try:
                generated = NarrativeAgent(settings).narrate(
                    {
                        "task": "private_reply",
                        "committed_event": {
                            "type": "diagnostic_signal_received",
                            "signal": "一段来自七分钟后的短促信号",
                        },
                        "visible_state": {
                            "phase": "act_2",
                            "stability": 61,
                        },
                        "viewer_context": {"role_id": "navigator"},
                        "requirements": {
                            "visibility": "private",
                            "max_chinese_characters": 80,
                            "image_brief": None,
                        },
                    }
                )
                store.record_llm_usage(
                    owner_open_id=sender,
                    draft_id=None,
                    agent_name="NarrativeAgent",
                    purpose="manual_smoke_test",
                    model_name=settings.llm_model,
                    input_tokens=generated.usage.input_tokens,
                    output_tokens=generated.usage.output_tokens,
                    total_tokens=generated.usage.total_tokens,
                )
                gateway.reply_text(message.message_id, generated.result.text)
                LOGGER.info(
                    "LLM 调用完成：input=%s output=%s total=%s",
                    generated.usage.input_tokens,
                    generated.usage.output_tokens,
                    generated.usage.total_tokens,
                )
            except Exception as exc:
                LOGGER.exception("LLM 调用失败")
                gateway.reply_text(
                    message.message_id,
                    (
                        friendly_usage_limit_message("narrative")
                        if is_model_usage_limit_error(exc)
                        else "🛠️ 模型刚才没接上，游戏状态没受影响。稍后再试一次就行。"
                    ),
                )
            return

        narrative = demo_narrative(text) if message.message_type == "text" else None
        if narrative:
            gateway.reply_text(message.message_id, narrative)
            return

        if (
            message.message_type == "text"
            and getattr(message, "chat_type", "") == "p2p"
        ):
            from .application.private_scene import PrivateSceneService
            from .application.game_channel_router import (
                GameChannelRouter,
                GameplayChannelRoute,
            )

            try:
                channel_decision = GameChannelRouter(store).resolve(
                    chat_type=chat_type,
                    open_id=sender,
                )
                if channel_decision.route == GameplayChannelRoute.SINGLE_PRIVATE_CONTROL:
                    gateway.reply_text(
                        message.message_id,
                        "这局单人游戏已经进入游戏群。调查、移动、角色对话和选择"
                        "都直接在游戏群里进行；这里继续负责创建新世界、退出和管理操作。",
                    )
                    return
                service = PrivateSceneService(settings, store)
                preparation = service.prepare(sender, text)
                if preparation.handled:
                    if preparation.immediate_reply is not None:
                        gateway.reply_text(
                            message.message_id,
                            preparation.immediate_reply.text
                            or capabilities.help_text(sender),
                        )
                        if (
                            preparation.immediate_reply.decision == "unrelated"
                            and preparation.memory_scope
                        ):
                            remember_routing_context(
                                store,
                                app_id=settings.app_id,
                                open_id=sender,
                                phase="playing",
                                domain_key=preparation.memory_scope,
                                intent="external",
                                user_message=text,
                                assistant_reply=preparation.immediate_reply.text or "",
                            )
                    elif preparation.needs_intent_fallback:
                        card_message_id = gateway.reply_progress_card(
                            message.message_id,
                            progress_copy("playing_intent"),
                        )
                        llm_executor.submit(
                            complete_intent_fallback_card,
                            sender,
                            text,
                            "playing",
                            card_message_id,
                            preparation.visible_context,
                            preparation.memory_scope or "lobby",
                        )
                    else:
                        scene_message = text
                        if preparation.memory_scope:
                            routing = load_routing_context(
                                store,
                                app_id=settings.app_id,
                                open_id=sender,
                                phase="playing",
                                domain_key=preparation.memory_scope,
                            )
                            if routing is not None and routing.should_promote(text):
                                scene_message = routing.promote(text)
                            if routing is not None:
                                clear_routing_context(
                                    store,
                                    app_id=settings.app_id,
                                    open_id=sender,
                                )
                        card_message_id = gateway.reply_progress_card(
                            message.message_id,
                            progress_copy("playing_scene"),
                        )
                        llm_executor.submit(
                            complete_private_scene_card,
                            sender,
                            scene_message,
                            preparation.visible_context or {},
                            card_message_id,
                            preparation.memory_scope or "lobby",
                        )
                    return
            except Exception as exc:
                LOGGER.exception("私聊场景判断失败")
                gateway.reply_text(
                    message.message_id,
                    (
                        friendly_usage_limit_message("intent")
                        if is_model_usage_limit_error(exc)
                        else "我刚才没听懂你的游戏意图。你可以说“我现在能做什么”，或者直接调查当前线索。"
                    ),
                )
                return

        if message.message_type == "text":
            if getattr(message, "chat_type", "") == "p2p":
                lifecycle_session = turn_context.lifecycle_session
                fallback_phase = turn_context.fallback_phase
                fallback_scope = (
                    f"session:{lifecycle_session['session_id']}"
                    if fallback_phase == "playing" and lifecycle_session is not None
                    else "lobby"
                )
                card_message_id = gateway.reply_progress_card(
                    message.message_id,
                    progress_copy(
                        "playing_intent"
                        if fallback_phase == "playing"
                        else "lobby"
                    ),
                )
                llm_executor.submit(
                    complete_intent_fallback_card,
                    sender,
                    text,
                    fallback_phase,
                    card_message_id,
                    None,
                    fallback_scope,
                )
            else:
                gateway.reply_text(message.message_id, capabilities.help_text(sender))

    def on_message(data: P2ImMessageReceiveV1) -> None:
        with message_lock:
            process_incoming_message(store, data, handle_message)

    def card_action_response(
        *,
        card: dict | None = None,
        toast_type: str = "info",
        toast: str = "",
    ) -> P2CardActionTriggerResponse:
        response = P2CardActionTriggerResponse()
        if toast:
            wire_type, wire_content = normalize_callback_toast(toast_type, toast)
            response.toast = CallBackToast(
                {"type": wire_type, "content": wire_content}
            )
        if card is not None:
            response.card = CallBackCard(
                {
                    "type": "raw",
                    "data": prepare_card_for_delivery(
                        card,
                        force_schema_v2=True,
                    ),
                }
            )
        return response

    def on_card_action(
        data: P2CardActionTrigger,
    ) -> P2CardActionTriggerResponse:
        callback_store = Store(settings)
        collection: WorldInputCollectionService | None = None
        open_id = ""
        try:
            event = data.event
            if event is None or event.operator is None or event.action is None:
                return card_action_response(
                    toast_type="error",
                    toast="没有识别到这次卡片操作。",
                )
            open_id = event.operator.open_id or ""
            if not open_id:
                return card_action_response(
                    toast_type="error",
                    toast="没有识别到操作人。",
                )
            action = event.action
            action_name = resolve_card_action_name(action)
            LOGGER.info(
                "收到卡片操作：name=%s tag=%s",
                action_name or "<empty>",
                action.tag or "<empty>",
            )
            if action_name == HISTORICAL_CLEANUP_SELECT_ACTION:
                action_value = dict(action.value or {})
                session_id = str(action_value.get("session_id") or "")
                title = str(action_value.get("title") or "这局历史游戏")
                session = callback_store.session_by_id(session_id) if session_id else None
                if (
                    session is None
                    or session.get("owner_open_id") != open_id
                    or session.get("status") != "finished"
                ):
                    return card_action_response(
                        toast_type="warning",
                        toast="这局历史游戏已经变化，请重新选择。",
                    )
                return card_action_response(
                    card=build_historical_cleanup_confirmation_card(
                        session_id=session_id,
                        title=title,
                    ),
                    toast_type="info",
                    toast="请确认是否清理这一局。",
                )
            if action_name == HISTORICAL_CLEANUP_MANY_CANCEL_ACTION:
                return card_action_response(
                    card=build_markdown_info_card(
                        title="已保留历史记录",
                        markdown_content="这些已结束游戏都没有清理。",
                        template="green",
                    ),
                    toast_type="info",
                    toast="已保留。",
                )
            if action_name == HISTORICAL_CLEANUP_MANY_CONFIRM_ACTION:
                action_value = dict(action.value or {})
                session_ids = tuple(
                    dict.fromkeys(
                        item.strip()
                        for item in str(action_value.get("session_ids") or "").split(",")
                        if item.strip()
                    )
                )
                sessions = [callback_store.session_by_id(item) for item in session_ids]
                if (
                    not session_ids
                    or any(
                        session is None
                        or session.get("owner_open_id") != open_id
                        or session.get("status") != "finished"
                        for session in sessions
                    )
                ):
                    return card_action_response(
                        toast_type="warning",
                        toast="部分历史游戏已经变化，请重新发起清理。",
                    )
                message_id = (
                    event.context.open_message_id
                    if event.context is not None
                    else None
                )
                if not message_id:
                    return card_action_response(
                        toast_type="error",
                        toast="没有找到这张确认卡对应的消息。",
                    )
                with historical_cleanup_lock:
                    if any(item in active_historical_cleanups for item in session_ids):
                        return card_action_response(
                            toast_type="info",
                            toast="其中一局正在清理。",
                        )
                    active_historical_cleanups.update(session_ids)
                maintenance_executor.submit(
                    complete_historical_cleanup_many,
                    open_id,
                    session_ids,
                    message_id,
                )
                return card_action_response(
                    card=build_markdown_info_card(
                        title="正在清理这类历史游戏",
                        markdown_content=(
                            f"正在清理 {len(session_ids)} 局已结束游戏。"
                            "当前运行中的游戏会继续正常运行。"
                        ),
                        template="yellow",
                    ),
                    toast_type="success",
                    toast="已开始批量清理。",
                )
            if action_name in {
                HISTORICAL_CLEANUP_CONFIRM_ACTION,
                HISTORICAL_CLEANUP_CANCEL_ACTION,
            }:
                action_value = dict(action.value or {})
                session_id = str(action_value.get("session_id") or "")
                title = str(action_value.get("title") or "这局历史游戏")
                session = callback_store.session_by_id(session_id) if session_id else None
                if (
                    session is None
                    or session.get("owner_open_id") != open_id
                    or session.get("status") != "finished"
                ):
                    return card_action_response(
                        toast_type="warning",
                        toast="这局历史游戏已经变化，当前运行中的游戏没有受到影响。",
                    )
                if action_name == HISTORICAL_CLEANUP_CANCEL_ACTION:
                    return card_action_response(
                        card=build_markdown_info_card(
                            title="已保留历史记录",
                            markdown_content=f"《{title}》没有清理，所有资源保持原样。",
                            template="green",
                        ),
                        toast_type="info",
                        toast="已保留。",
                    )
                message_id = (
                    event.context.open_message_id
                    if event.context is not None
                    else None
                )
                if not message_id:
                    return card_action_response(
                        toast_type="error",
                        toast="没有找到这张确认卡对应的消息。",
                    )
                with historical_cleanup_lock:
                    if session_id in active_historical_cleanups:
                        return card_action_response(
                            toast_type="info",
                            toast="这局历史游戏正在清理。",
                        )
                    active_historical_cleanups.add(session_id)
                maintenance_executor.submit(
                    complete_historical_cleanup,
                    open_id,
                    session_id,
                    title,
                    message_id,
                )
                return card_action_response(
                    card=build_markdown_info_card(
                        title="正在清理历史游戏",
                        markdown_content=(
                            f"正在清理《{title}》的旧群、文档和权限。"
                            "当前运行中的游戏会继续正常运行。"
                        ),
                        template="yellow",
                    ),
                    toast_type="success",
                    toast="已开始清理指定历史游戏。",
                )
            if action_name == RESET_CANCEL_ACTION:
                action_value = dict(action.value or {})
                confirmation_id = str(action_value.get("confirmation_id") or "")
                pending_confirmation = load_reset_confirmation(
                    callback_store.pending_interaction(settings.app_id, open_id)
                )
                if (
                    pending_confirmation is not None
                    and confirmation_id
                    and pending_confirmation.confirmation_id == confirmation_id
                ):
                    restore_previous_interaction(
                        settings,
                        callback_store,
                        open_id,
                        pending_confirmation,
                    )
                return card_action_response(
                    card=build_reset_cancelled_card(),
                    toast_type="info",
                    toast="已取消，当前状态没有变化。",
                )
            if action_name in {RESET_SCOPE_SELECT_ACTION, RESET_CONFIRM_ACTION}:
                action_value = dict(action.value or {})
                confirmation_id = str(action_value.get("confirmation_id") or "")
                persisted_confirmation = None
                if action_name == RESET_CONFIRM_ACTION and confirmation_id:
                    persisted_confirmation = load_reset_confirmation(
                        callback_store.pending_interaction(settings.app_id, open_id)
                    )
                    if (
                        persisted_confirmation is None
                        or persisted_confirmation.confirmation_id != confirmation_id
                    ):
                        return card_action_response(
                            toast_type="warning",
                            toast="这张重置确认已经失效，请重新发起。",
                        )
                    if persisted_confirmation.expired:
                        restore_previous_interaction(
                            settings,
                            callback_store,
                            open_id,
                            persisted_confirmation,
                        )
                        return card_action_response(
                            toast_type="warning",
                            toast="这张重置确认已经过期，请重新发起。",
                        )
                    restore_previous_interaction(
                        settings,
                        callback_store,
                        open_id,
                        persisted_confirmation,
                    )
                    action_value.update(
                        {
                            "scope": persisted_confirmation.scope.value,
                            "clear_conversation": (
                                persisted_confirmation.clear_conversation
                            ),
                            "draft_id": persisted_confirmation.draft_id or "",
                            "session_id": persisted_confirmation.session_id or "",
                            "collection_id": (
                                persisted_confirmation.collection_id or ""
                            ),
                        }
                    )
                clear_conversation_after = bool(
                    action_value.get("clear_conversation") is True
                    or str(action_value.get("clear_conversation") or "").lower()
                    == "true"
                )
                requested_scope = _reset_scope_from_value(action_value.get("scope"))
                context = load_reset_flow_context(settings, callback_store, open_id)
                if not _reset_target_is_current(context, action_value):
                    return card_action_response(
                        card=build_reset_scope_card(
                            context,
                            available_reset_scopes(context),
                            notice=reset_turn.message,
                        ),
                        toast_type="warning",
                        toast="当前状态已经变化，请重新选择重置范围。",
                    )
                reset_turn = ResetTurnOrchestrator(
                    settings,
                    callback_store,
                ).plan_scope(
                    context,
                    ResetIntent(
                        requested_scope,
                        explicit=True,
                        also_clear_conversation=clear_conversation_after,
                    ),
                    confirmed=action_name == RESET_CONFIRM_ACTION,
                    source="card",
                )
                planned = reset_turn.plan.actions[0]
                if planned.kind == TurnActionKind.REQUEST_INTENT_FALLBACK:
                    return card_action_response(
                        card=build_reset_scope_card(
                            context,
                            available_reset_scopes(context),
                        ),
                        toast_type="info",
                        toast="请重新选择要重置的范围。",
                    )
                if planned.kind == TurnActionKind.PRESENT_RESET_SCOPES:
                    return card_action_response(
                        card=build_reset_scope_card(
                            context,
                            available_reset_scopes(context),
                        ),
                        toast_type="warning",
                        toast=reset_turn.message or "这个范围不适用于当前阶段。",
                    )
                if planned.kind == TurnActionKind.PRESENT_RESET_CONFIRMATION:
                    scope = ResetScope(str(planned.payload["scope"]))
                    pending_confirmation = create_reset_confirmation(
                        settings,
                        callback_store,
                        open_id,
                        context,
                        scope,
                        clear_conversation=bool(
                            planned.payload.get("clear_conversation")
                        ),
                    )
                    return card_action_response(
                        card=build_reset_confirmation_card(
                            context,
                            scope,
                            clear_conversation=bool(
                                planned.payload.get("clear_conversation")
                            ),
                            confirmation_id=pending_confirmation.confirmation_id,
                        ),
                        toast_type="info",
                        toast="请确认本次重置。",
                    )
                scope = ResetScope(str(planned.payload.get("scope") or "unclear"))
                clear_conversation_after = bool(
                    planned.payload.get("clear_conversation")
                )

                message_id = (
                    event.context.open_message_id
                    if event.context is not None
                    else None
                )
                action_token = event.token or (
                    getattr(getattr(data, "header", None), "event_id", None)
                )
                if scope in {
                    ResetScope.STORY,
                    ResetScope.CONFIG,
                    ResetScope.DRAFT,
                    ResetScope.CONVERSATION,
                }:
                    try:
                        result_card = ResetWorkflowExecutor(
                            settings,
                            callback_store,
                        ).execute_immediate(
                            open_id,
                            scope,
                            card_message_id=message_id,
                            action_token=action_token,
                        )
                        if (
                            clear_conversation_after
                            and scope != ResetScope.CONVERSATION
                        ):
                            callback_store.clear_dialog_memory(
                                settings.app_id,
                                open_id,
                            )
                    except Exception as exc:
                        return card_action_response(
                            toast_type="error",
                            toast=str(exc),
                        )
                    return card_action_response(
                        card=result_card,
                        toast_type="success",
                        toast="重置已经完成。",
                    )

                if not message_id:
                    return card_action_response(
                        toast_type="error",
                        toast="没有找到这张确认卡对应的消息。",
                    )
                if scope == ResetScope.RECONFIGURE:
                    try:
                        reconfigure_plan = prepare_game_reconfigure(
                            callback_store,
                            open_id,
                        )
                    except Exception as exc:
                        return card_action_response(
                            toast_type="error",
                            toast=str(exc),
                        )
                    with restart_lock:
                        if open_id in active_restarts:
                            return card_action_response(
                                toast_type="info",
                                toast="这局正在处理重新配置。",
                            )
                        active_restarts.add(open_id)
                    deployment_executor.submit(
                        complete_game_reconfigure,
                        open_id,
                        reconfigure_plan,
                        message_id,
                        clear_conversation_after,
                        True,
                    )
                    return card_action_response(
                        card=build_markdown_info_card(
                            title="正在保留世界并重新配置",
                            markdown_content=(
                                "正在清理旧群和线索；完成后会重新选择轻量、完整或丰富，"
                                "不会直接开局。"
                            ),
                            template="yellow",
                        ),
                        toast_type="success",
                        toast="已经开始处理。",
                    )

                if scope == ResetScope.RESTART:
                    try:
                        restart_plan = prepare_game_restart(callback_store, open_id)
                    except Exception as exc:
                        return card_action_response(
                            toast_type="error",
                            toast=str(exc),
                        )
                    with restart_lock:
                        if open_id in active_restarts:
                            return card_action_response(
                                toast_type="info",
                                toast="这局正在重新初始化。",
                            )
                        active_restarts.add(open_id)
                    deployment_executor.submit(
                        complete_game_restart,
                        open_id,
                        restart_plan,
                        message_id,
                        clear_conversation_after,
                        True,
                    )
                    return card_action_response(
                        card=build_markdown_info_card(
                            title="正在重新开始本局",
                            markdown_content=(
                                "我正在清理旧群和线索，然后用同一世界创建一个新开场。"
                            ),
                            template="yellow",
                        ),
                        toast_type="success",
                        toast="已经开始重新部署。",
                    )

                if scope in {ResetScope.GAME, ResetScope.ALL_GAMES}:
                    if not (context.is_session_owner or context.is_admin):
                        return card_action_response(
                            toast_type="error",
                            toast=(
                                "只有当前游戏发起人或系统管理员可以重置这局。"
                                if scope == ResetScope.GAME
                                else "只有游戏发起人或系统管理员可以清理所有游戏。"
                            ),
                        )
                    with game_reset_lock:
                        if open_id in active_game_resets:
                            return card_action_response(
                                toast_type="info",
                                toast="整个游戏正在重置中。",
                            )
                        active_game_resets.add(open_id)
                    if scope == ResetScope.GAME:
                        deployment_executor.submit(
                            complete_game_reset,
                            open_id,
                            context.session_owner_open_id or open_id,
                            message_id,
                            clear_conversation_after,
                            True,
                        )
                    else:
                        deployment_executor.submit(
                            complete_all_games_reset,
                            open_id,
                            message_id,
                            clear_conversation_after,
                            True,
                        )
                    return card_action_response(
                        card=build_markdown_info_card(
                            title=(
                                "正在重置整个游戏"
                                if scope == ResetScope.GAME
                                else "正在重置所有游戏"
                            ),
                            markdown_content=(
                                (
                                    "正在取消未完成的草稿，并收好当前游戏的临时群、"
                                    "线索文档和权限。"
                                    if scope == ResetScope.GAME
                                    else "正在取消未完成的草稿，并收好你创建过的所有游戏的"
                                    "临时群、线索文档和权限。"
                                )
                            ),
                            template="red",
                        ),
                        toast_type="success",
                        toast=(
                            "整局清理已经开始。"
                            if scope == ResetScope.GAME
                            else "所有游戏清理已经开始。"
                        ),
                    )
            if action_name == GAMEPLAY_STEP_ACTION:
                from .application.game_channel_router import (
                    GameChannelRouter,
                    GameplayChannelRoute,
                )
                from .application.private_scene import PrivateSceneService

                action_value = dict(action.value or {})
                step = str(action_value.get("step") or "").strip()
                if not step:
                    return card_action_response(
                        toast_type="error",
                        toast="这个行动按钮缺少内容，请直接发送文字。",
                    )
                expected_session_id = str(action_value.get("session_id") or "")
                if expected_session_id:
                    current_context = callback_store.private_scene_context(open_id)
                    if not gameplay_button_context_matches(
                        action_value,
                        current_context,
                    ):
                        return card_action_response(
                            toast_type="warning",
                            toast="这张行动卡属于上一轮状态，请使用最新结果卡继续。",
                        )
                callback_gateway = FeishuGateway(settings)
                chat_id = str(
                    getattr(getattr(event, "context", None), "open_chat_id", "")
                    or ""
                )
                router = GameChannelRouter(callback_store)
                route = (
                    router.resolve(
                        chat_type="group",
                        open_id=open_id,
                        chat_id=chat_id,
                    )
                    if chat_id
                    else None
                )
                single_group = bool(
                    route is not None
                    and route.route == GameplayChannelRoute.SINGLE_GROUP
                )
                if not single_group:
                    route = router.resolve(chat_type="p2p", open_id=open_id)
                if route.route not in {
                    GameplayChannelRoute.SINGLE_GROUP,
                    GameplayChannelRoute.MULTIPLAYER_PRIVATE,
                }:
                    return card_action_response(
                        toast_type="warning",
                        toast="这张行动卡已经不属于当前进行中的游戏。",
                    )
                if single_group and callback_gateway.get_chat_user_count(chat_id) != 1:
                    return card_action_response(
                        toast_type="error",
                        toast="单人游戏群成员已经变化，当前行动已暂停。",
                    )
                preparation = PrivateSceneService(
                    settings,
                    callback_store,
                ).prepare(open_id, step)
                if not preparation.handled:
                    return card_action_response(
                        toast_type="warning",
                        toast="当前状态已经变化，请使用最新行动卡或直接发送文字。",
                    )
                if not gameplay_turn_guard.try_begin(open_id):
                    return card_action_response(
                        toast_type="info",
                        toast="上一项行动仍在处理中，请等待结果卡更新。",
                    )
                receive_id_type = "chat_id" if single_group else "open_id"
                receive_id = chat_id if single_group else open_id
                try:
                    progress_id = callback_gateway.send_progress_card(
                        receive_id_type,
                        receive_id,
                        gameplay_progress_copy(step),
                    )
                    action_token = event.token or (
                        getattr(getattr(data, "header", None), "event_id", None)
                    )
                    llm_executor.submit(
                        complete_private_scene_card,
                        open_id,
                        step,
                        preparation.visible_context or {},
                        progress_id,
                        preparation.memory_scope or "lobby",
                        chat_id if single_group else None,
                        action_token,
                        open_id,
                    )
                except Exception:
                    gameplay_turn_guard.finish(open_id)
                    raise
                return card_action_response()
            if action_name == WORLD_EDIT_STORY_ACTION:
                action_value = dict(action.value or {})
                draft_id = str(action_value.get("draft_id") or "")
                ready_draft = callback_store.ready_world_draft(open_id)
                if (
                    ready_draft is None
                    or str(ready_draft.get("draft_id") or "") != draft_id
                ):
                    return card_action_response(
                        toast_type="error",
                        toast="这份草稿已经变化，请使用最新预览。",
                    )
                if ready_draft.get("mode") != "free_description":
                    return card_action_response(
                        toast_type="warning",
                        toast="固定模板不能在这里修改故事，请重新选择模板或自由创建。",
                    )
                from .application.creation import WorldCreationService

                reply = WorldCreationService(
                    settings,
                    callback_store,
                    intent_classifier=intent_fallback,
                ).reopen_free_story_editor(open_id)
                return card_action_response(
                    card=build_markdown_info_card(
                        title="继续修改这个世界",
                        markdown_content=reply.text,
                        template="indigo",
                    ),
                    toast_type="info",
                    toast="直接发送想修改的内容即可。",
                )
            if action_name == WORLD_START_CONFIRM:
                action_value = dict(action.value or {})
                draft_id = str(action_value.get("draft_id") or "")
                ready_draft = callback_store.ready_world_draft(open_id)
                # Button and text confirmation must share the same conflict rule.
                # A finished session may retain its resources and never blocks a
                # new deployment.
                running_session = load_creation_conflict(callback_store, open_id)
                if ready_draft is None:
                    if running_session is not None:
                        return card_action_response(
                            toast_type="info",
                            toast="这局已经开始了，不需要重复点击。",
                        )
                    return card_action_response(
                        toast_type="error",
                        toast="这个预览已经失效，请重新选择或创建世界。",
                    )
                if str(ready_draft.get("draft_id")) != draft_id:
                    return card_action_response(
                        toast_type="error",
                        toast="世界设定后来有过更新，请使用最新预览里的开始按钮。",
                    )
                if (
                    ready_draft.get("mode") == "free_description"
                    and not dict(ready_draft.get("brief_json") or {}).get(
                        "_user_hook_ready"
                    )
                ):
                    from .application.creation import WorldCreationService

                    reply = WorldCreationService(
                        settings,
                        callback_store,
                        intent_classifier=intent_fallback,
                    ).reopen_free_story_for_missing_hook(open_id)
                    return card_action_response(
                        card=build_markdown_info_card(
                            title="还需要一个关键设定",
                            markdown_content=reply.text,
                            template="yellow",
                        ),
                        toast_type="warning",
                        toast="直接发送想补充的内容即可。",
                    )
                title = (
                    str(ready_draft["brief_json"].get("theme") or "新的世界")
                    or "新的世界"
                )
                if running_session is not None:
                    payload = build_replacement_pending(
                        ready_draft_id=draft_id,
                        ready_title=title,
                        running_session_id=running_session["session_id"],
                        running_title=running_session.get("title") or "上一局",
                    )
                    callback_store.set_pending_interaction(
                        settings.app_id,
                        open_id,
                        REPLACE_RUNNING_SESSION_INTERACTION,
                        payload,
                    )
                    pending = load_replacement_pending(
                        {
                            "interaction_type": REPLACE_RUNNING_SESSION_INTERACTION,
                            "payload_json": payload,
                        }
                    )
                    FeishuGateway(settings).send_text(
                        "open_id",
                        open_id,
                        render_replacement_question(pending),
                    )
                    return card_action_response(
                        toast_type="info",
                        toast="请先确认如何处理上一局。",
                    )
                task_id = deployment_attempts.begin(open_id, draft_id)
                if task_id is None:
                    return card_action_response(
                        toast_type="info",
                        toast="这个世界已经在准备中。",
                    )
                callback_store.set_pending_interaction(
                    settings.app_id,
                    open_id,
                    WORLD_DEPLOYMENT_INTERACTION,
                    build_deployment_pending(
                        draft_id=draft_id,
                        task_id=task_id,
                        title=title,
                    ),
                )
                try:
                    callback_gateway = FeishuGateway(settings)
                    progress_id = callback_gateway.send_progress_card(
                        "open_id",
                        open_id,
                        progress_copy("compiling_world"),
                    )
                    deployment_executor.submit(
                        complete_world_deployment,
                        open_id,
                        draft_id,
                        task_id,
                        title,
                        progress_id,
                    )
                except Exception:
                    deployment_attempts.finish(open_id, draft_id, task_id)
                    clear_deployment_pending(
                        callback_store,
                        open_id,
                        draft_id,
                        task_id,
                    )
                    raise
                return card_action_response(
                    toast_type="success",
                    toast="开始准备这个世界。",
                )
            if action_name == CONTENT_SCALE_SELECT_ACTION:
                from .application.creation import WorldCreationService

                action_value = dict(action.value or {})
                draft_id = str(action_value.get("draft_id") or "")
                content_scale = str(action_value.get("content_scale") or "")
                try:
                    creation_reply = WorldCreationService(
                        settings,
                        callback_store,
                        intent_classifier=intent_fallback,
                    ).select_content_scale_from_card(
                        open_id,
                        draft_id=draft_id,
                        content_scale=content_scale,
                    )
                except ValueError as exc:
                    try:
                        card = current_content_scale_card(
                            callback_store,
                            open_id,
                            error=str(exc),
                        )
                    except ValueError:
                        card = None
                    return card_action_response(
                        card=card,
                        toast_type="error",
                        toast=str(exc),
                    )
                active = callback_store.active_world_draft(open_id)
                brief = dict(active.get("brief_json") or {}) if active else {}
                return card_action_response(
                    card=build_world_preview_card(
                        creation_reply.text,
                        world_title=str(brief.get("theme") or "新的世界"),
                        draft_id=(str(active["draft_id"]) if active else None),
                    ),
                    toast_type="success",
                    toast="好，就按这个内容量来。",
                )
            if action_name in {PLAYER_SINGLE_ACTION, PLAYER_MULTIPLAYER_ACTION}:
                from .application.creation import WorldCreationService

                values = dict(action.form_value or {})
                raw_selected = values.get(PLAYER_SELECTION_FIELD) or []
                selected = (
                    [str(item) for item in raw_selected]
                    if isinstance(raw_selected, list)
                    else [str(raw_selected)]
                )
                try:
                    creation_reply = WorldCreationService(
                        settings,
                        callback_store,
                        intent_classifier=intent_fallback,
                    ).select_players_from_card(
                        open_id,
                        single_player=action_name == PLAYER_SINGLE_ACTION,
                        selected_open_ids=selected,
                    )
                except ValueError as exc:
                    return card_action_response(
                        card=current_player_selection_card(
                            callback_store,
                            open_id,
                            error=str(exc),
                        ),
                        toast_type="error",
                        toast=str(exc),
                    )
                active = callback_store.active_world_draft(open_id)
                player_count = int(
                    dict(active.get("brief_json") or {}).get("player_count", 1)
                    if active
                    else 1
                )
                next_gateway = FeishuGateway(settings)
                if creation_reply.action == "show_config":
                    llm_executor.submit(
                        next_gateway.send_card,
                        "open_id",
                        open_id,
                        current_content_scale_card(callback_store, open_id),
                    )
                else:
                    llm_executor.submit(
                        next_gateway.send_text,
                        "open_id",
                        open_id,
                        creation_reply.text,
                    )
                return card_action_response(
                    card=build_player_selection_confirmed_card(
                        player_count=player_count,
                    ),
                    toast_type="success",
                    toast="好，已经选好了。",
                )
            if not WORLD_INPUT_EDITORS.supports(action_name):
                return card_action_response(
                    toast_type="warning",
                    toast="这不是当前世界输入操作。",
                )
            values = dict(action.form_value or {})
            submission = WORLD_INPUT_EDITORS.parse(action_name, values)
            action_value = dict(action.value or {})
            collection_id = str(action_value.get("collection_id") or "") or None
            action_token = event.token or (
                getattr(getattr(data, "header", None), "event_id", None)
            )
            collection = world_input_collection(callback_store)
            message_id = (
                event.context.open_message_id
                if event.context is not None
                else None
            )
            with card_lock:
                if message_id:
                    collection.bind_card_message(
                        open_id,
                        message_id,
                        collection_id=collection_id,
                    )
                if submission.operation == "save":
                    state = (
                        collection.save_description(
                            open_id,
                            submission.parts,
                            action_token=action_token,
                            collection_id=collection_id,
                        )
                        if submission.write_mode == "replace"
                        else collection.append(
                            open_id,
                            submission.parts[0] if submission.parts else "",
                            action_token=action_token,
                            collection_id=collection_id,
                        )
                    )
                    if state.needs_compaction:
                        compaction = collection.begin_compaction(
                            open_id,
                            collection_id=state.collection_id,
                        )
                        if compaction.should_process:
                            if not message_id:
                                restored = collection.restore(
                                    open_id, compaction.state
                                )
                                raise WorldInputError(
                                    "没有找到卡片消息，暂时无法自动整理。"
                                )
                            llm_executor.submit(
                                complete_world_input_compaction,
                                open_id,
                                message_id,
                            )
                            return card_action_response(
                                card=build_world_input_compacting_card(
                                    compaction.state
                                ),
                                toast_type="info",
                                toast="已保存。内容较多，我会先整理一下。",
                            )
                    return card_action_response(
                        card=build_world_input_card(state),
                        toast_type="success",
                        toast="草稿已经保存。可以继续编辑，写好后提交这版。",
                    )

                if not message_id:
                    raise WorldInputError("没有找到这张卡片对应的消息。")
                finish = (
                    collection.begin_finish_description(
                        open_id,
                        submission.parts,
                        action_token=action_token,
                        collection_id=collection_id,
                    )
                    if submission.write_mode == "replace"
                    else collection.begin_finish(
                        open_id,
                        submission.parts[0] if submission.parts else "",
                        action_token=action_token,
                        collection_id=collection_id,
                    )
                )
                if finish.should_process:
                    llm_executor.submit(
                        complete_collected_world_input,
                        open_id,
                        message_id,
                    )
                if finish.state.state == "compacting":
                    return card_action_response(
                        card=build_world_input_compacting_card(finish.state),
                        toast_type="info",
                        toast="正在整理当前设定，完成后再提交。",
                    )
                return card_action_response(
                    card=build_world_input_submitted_card(
                        finish.state,
                        status="processing",
                    ),
                    toast_type="success",
                    toast="这版世界描述已经提交。",
                )
        except StaleWorldInputCardError as exc:
            return card_action_response(
                card=build_world_input_expired_card(),
                toast_type="warning",
                toast=str(exc),
            )
        except WorldInputError as exc:
            card = None
            if collection is not None and open_id:
                try:
                    card = build_world_input_card(
                        collection.current(open_id),
                        error=str(exc),
                    )
                except WorldInputError:
                    card = None
            return card_action_response(
                card=card,
                toast_type="error",
                toast=str(exc),
            )
        except Exception:
            LOGGER.exception("世界输入卡片回调失败")
            return card_action_response(
                toast_type="error",
                toast="这次提交没有成功，请稍后重试。",
            )
        finally:
            callback_store.close()

    try:
        run_long_connection_forever(
            gateway,
            on_message,
            card_action_handler=on_card_action,
        )
    finally:
        runtime_stop_event.set()
        runtime_thread.join(timeout=5)


if __name__ == "__main__":
    try:
        run()
    except ConfigError as exc:
        raise SystemExit(str(exc)) from exc
