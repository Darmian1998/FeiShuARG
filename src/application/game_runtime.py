from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from difflib import SequenceMatcher
import json
import logging
import re
from threading import Event

from ..agents.action_parser_agent import ActionCandidate, ActionParserAgent
from ..cards import (
    build_private_action_card,
    build_world_event_card,
)
from ..config import Settings
from ..feishu import FeishuGateway
from ..message_boundary import is_action_help_request
from ..presentation_assets import CLUE_IMAGE_ASSETS
from ..providers.llm import LLMUsage
from ..store import Store
from ..world_schema import ActionBinding, ActionType, GamePlan, RuleId
from .deployment import (
    build_clue_card_summary,
    build_clue_document_args,
)
from .audience_projection import AudienceProjectionService
from .npc_director import NpcDirector
from .play_mode_policy import PlayModePolicy
from .runtime_affordances import RuntimeAffordanceService


LOGGER = logging.getLogger(__name__)
ACTION_QUESTION_MARKERS = (
    "怎么",
    "如何",
    "哪些",
    "能做什么",
    "可以做什么",
    "怎么玩",
    "玩法",
    "不太懂",
)
ACTION_CUES = {
    ActionType.INVESTIGATE: (
        "调查",
        "查看",
        "检查",
        "搜索",
        "读取",
        "调取",
        "核对",
        "分析",
        "看看",
        "解锁",
        "找线索",
    ),
    ActionType.REVEAL: ("公开", "展示", "分享", "告诉大家", "发到群里"),
    ActionType.COMMIT: ("提交", "接入", "写入", "发送", "装入", "锁定"),
    ActionType.ENTER: ("进入", "前往", "去往", "移动到", "来到", "走进"),
    ActionType.CHOOSE: (
        "选择",
        "决定",
        "返回",
        "返航",
        "改道",
        "唤醒",
        "封存",
        "播出",
        "归档",
        "救援",
        "切断",
        "修复",
        "保留",
    ),
}


@dataclass(frozen=True)
class GameActionResult:
    handled: bool
    private_card: dict | None = None
    group_card: dict | None = None
    group_chat_id: str | None = None
    event_type: str | None = None
    usage: LLMUsage | None = None
    private_followup_cards: tuple[dict, ...] = ()
    group_followup_cards: tuple[dict, ...] = ()


class GameRuntimeService:
    def __init__(
        self,
        settings: Settings,
        store: Store,
        gateway: FeishuGateway,
        *,
        action_parser: ActionParserAgent | None = None,
    ) -> None:
        self.settings = settings
        self.store = store
        self.gateway = gateway
        self._action_parser = action_parser
        self.npc_director = NpcDirector()
        self.audience_projection = AudienceProjectionService()
        self.runtime_affordances = RuntimeAffordanceService()

    @property
    def action_parser(self) -> ActionParserAgent:
        if self._action_parser is None:
            self._action_parser = ActionParserAgent(self.settings)
        return self._action_parser

    def try_action(
        self,
        open_id: str,
        user_message: str,
        *,
        action_token: str,
    ) -> GameActionResult:
        context = self.store.private_scene_context(open_id)
        if context is None:
            return GameActionResult(handled=False)
        context["actor_open_id"] = open_id
        plan = GamePlan.model_validate(context["game_plan"])
        runtime = deepcopy(context["runtime"])
        phase = str(runtime["state_variables"].get("phase", "act_1"))
        act = self._act(plan, phase)
        scene_name = self._scene_name(plan, context["current_scene"])
        known_clues = self._known_clue_ids(runtime, context["role_id"])

        if PlayModePolicy.from_plan(plan).allows_group_gameplay():
            chat_id = self._game_chat_id(context["session_id"])
            try:
                exclusive = bool(
                    chat_id and self.gateway.get_chat_user_count(chat_id) == 1
                )
            except Exception:
                exclusive = False
            if not exclusive:
                return GameActionResult(
                    handled=True,
                    private_card=build_private_action_card(
                        title="单人游戏已暂停",
                        summary=(
                            "当前无法确认这个群仍然只有一名玩家，"
                            "因此没有执行行动，也没有展示新的角色信息。"
                        ),
                        scene_name="当前世界",
                        next_steps=[],
                        status="rejected",
                    ),
                    event_type="single_group_guarded",
                )

        if self._looks_like_action_question(user_message):
            return GameActionResult(
                handled=True,
                private_card=self._guide_card(
                    plan,
                    runtime,
                    context["role_id"],
                    scene_name,
                    action_context=self._action_context(context),
                ),
                event_type="action_help",
            )

        candidates = self._candidates(
            plan,
            runtime=runtime,
            role_id=context["role_id"],
            current_scene=context["current_scene"],
        )
        binding = self._resolve_deterministic(user_message, plan, candidates)
        usage = None
        unavailable_named = self._explicit_unavailable_named_action(
            user_message,
            plan,
            candidates,
        )
        if binding is None and unavailable_named is not None:
            required_scene = str(
                unavailable_named.bindings.get("requires_scene") or ""
            )
            if required_scene and self._message_names_scene(
                user_message,
                plan,
                required_scene,
            ):
                # Let SceneTransitionService move first, then execute the same
                # explicitly named investigation in the destination scene.
                return GameActionResult(handled=False)
            binding = unavailable_named
        if binding is None:
            parsed = self.action_parser.parse(
                user_message=user_message,
                phase=phase,
                current_scene=context["current_scene"],
                known_clue_ids=sorted(known_clues),
                candidates=[
                    ActionCandidate(
                        action=candidate.action.value,
                        target=candidate.target,
                        label=self._binding_label(plan, candidate),
                    )
                    for candidate in candidates
                ],
            )
            usage = parsed.usage
            if usage.total_tokens:
                self.store.record_llm_usage(
                    owner_open_id=open_id,
                    draft_id=None,
                    agent_name="ActionParserAgent",
                    purpose="runtime_action_parse",
                    model_name=self.settings.llm_intent_model,
                    input_tokens=usage.input_tokens,
                    output_tokens=usage.output_tokens,
                    total_tokens=usage.total_tokens,
                )
            if parsed.proposal.confidence >= 0.85 and parsed.proposal.action:
                binding = next(
                    (
                        candidate
                        for candidate in candidates
                        if candidate.action.value == parsed.proposal.action
                        and candidate.target == parsed.proposal.target
                    ),
                    None,
                )
        if binding is None:
            return GameActionResult(handled=False, usage=usage)

        if binding.action == ActionType.INVESTIGATE:
            return self._investigate(
                context,
                plan,
                runtime,
                binding,
                action_token,
                act.name,
                scene_name,
                usage,
            )
        if binding.action in {ActionType.REVEAL, ActionType.COMMIT}:
            return self._reveal(
                context,
                plan,
                runtime,
                binding,
                action_token,
                act.name,
                scene_name,
                usage,
            )
        if binding.action == ActionType.CHOOSE:
            return self._choose(
                context,
                plan,
                runtime,
                binding,
                action_token,
                act.name,
                scene_name,
                usage,
            )
        return GameActionResult(handled=False, usage=usage)

    def _investigate(
        self,
        context: dict,
        plan: GamePlan,
        runtime: dict,
        binding: ActionBinding,
        action_token: str,
        act_name: str,
        scene_name: str,
        usage: LLMUsage | None,
    ) -> GameActionResult:
        clue_id = str(binding.bindings.get("clue_id") or "")
        clue = self._clue(plan, clue_id)
        role_id = context["role_id"]
        known = self._known_clue_ids(runtime, role_id)
        required_phase = str(binding.bindings.get("requires_phase") or "")
        current_phase = str(runtime["state_variables"].get("phase", "act_1"))
        if required_phase and required_phase != current_phase:
            return self._rejected(
                "这条调查线还没有出现",
                "先处理当前已经发生的异常，新的调查方向会随着剧情开放。",
                plan,
                runtime,
                role_id,
                act_name,
                scene_name,
                usage,
                action_context=self._action_context(context),
            )
        required_clue = str(binding.bindings.get("requires_clue") or "")
        if required_clue and required_clue not in known:
            required = self._clue(plan, required_clue)
            return self._rejected(
                "调查条件还没有满足",
                f"先找到《{required.title}》，才能继续这项调查。",
                plan,
                runtime,
                role_id,
                act_name,
                scene_name,
                usage,
                action_context=self._action_context(context),
            )
        required_scene = str(binding.bindings.get("requires_scene") or "")
        if required_scene and required_scene != context["current_scene"]:
            target_scene = self._scene_name(plan, required_scene)
            return self._rejected(
                "需要先到达对应场景",
                f"这项调查只能在「{target_scene}」进行。",
                plan,
                runtime,
                role_id,
                act_name,
                scene_name,
                usage,
                action_context=self._action_context(context),
            )
        if clue_id in known:
            single_group_mode = PlayModePolicy.from_plan(
                plan
            ).allows_group_gameplay()
            if single_group_mode:
                self._deliver_clue(context["session_id"], plan, clue, context)
            return GameActionResult(
                handled=True,
                private_card=build_private_action_card(
                    title="这条线索你已经掌握",
                    summary=f"《{clue.title}》仍然可以继续核对，但不会重复解锁。",
                    scene_name=scene_name,
                    next_steps=self._next_steps(plan, runtime, role_id),
                    status="info",
                    action_context=self._action_context(context),
                ),
                event_type="clue_already_known",
                usage=usage,
            )
        runtime.setdefault("known_clues_by_role", {}).setdefault(role_id, []).append(
            clue_id
        )
        payload = {
            "action": binding.action.value,
            "target": binding.target,
            "clue_id": clue_id,
            "role_id": role_id,
        }
        committed = self.store.commit_session_runtime_event(
            session_id=context["session_id"],
            actor_open_id=context["actor_open_id"],
            action_token=action_token,
            event_type="clue_unlocked",
            payload=payload,
            runtime=runtime,
            expected_version=int(context["runtime_version"]),
        )
        if committed:
            self._deliver_clue(context["session_id"], plan, clue, context)
        npc_card = (
            self.npc_director.reaction_card(
                plan,
                event_key=f"clue_unlocked:{clue_id}",
                scene_name=scene_name,
                visibility=(
                    "public"
                    if PlayModePolicy.from_plan(plan).allows_group_gameplay()
                    else "private"
                ),
            )
            if clue_id in {"C04", "C05"}
            else None
        )
        discovery_word = PlayModePolicy.from_plan(plan).clue_discovery_word
        return GameActionResult(
            handled=True,
            private_card=build_private_action_card(
                title="调查完成",
                summary=(
                    f"你完成了调查，找到了一条新的{discovery_word}：《{clue.title}》。"
                    "打开线索卡中的按钮，可以查看完整证据文档。"
                ),
                scene_name=scene_name,
                next_steps=self._next_steps(plan, runtime, role_id),
                status="success",
                action_context=self._action_context(
                    context,
                    runtime_version=(
                        int(context["runtime_version"]) + 1
                        if committed
                        else int(context["runtime_version"])
                    ),
                ),
            ),
            event_type="clue_unlocked",
            usage=usage,
            private_followup_cards=((npc_card,) if npc_card is not None else ()),
        )

    def _reveal(
        self,
        context: dict,
        plan: GamePlan,
        runtime: dict,
        binding: ActionBinding,
        action_token: str,
        act_name: str,
        scene_name: str,
        usage: LLMUsage | None,
    ) -> GameActionResult:
        clue_id = str(binding.bindings.get("clue_id") or "")
        clue = self._clue(plan, clue_id)
        role_id = context["role_id"]
        policy = PlayModePolicy.from_plan(plan)
        is_single_commit = (
            policy.allows_group_gameplay() or binding.action == ActionType.COMMIT
        )
        action_label = str(binding.bindings.get("player_label") or "").strip()
        if not action_label:
            action_label = (
                f"使用《{clue.title}》推动世界"
                if is_single_commit
                else f"公开《{clue.title}》"
            )
        if clue_id not in self._known_clue_ids(runtime, role_id):
            return self._rejected(
                "还不能执行这项行动",
                "你还没有通过调查掌握对应证据。先完成调查，再决定如何使用它。",
                plan,
                runtime,
                role_id,
                act_name,
                scene_name,
                usage,
                action_context=self._action_context(context),
            )
        required_event = str(binding.bindings.get("requires_event") or "")
        if required_event and required_event not in set(
            runtime.get("completed_timed_events") or []
        ):
            return self._rejected(
                "世界事件还没有发生",
                "你已经掌握这条线索，但还需要等待当前世界变化完成，"
                "才能用它推动下一幕。",
                plan,
                runtime,
                role_id,
                act_name,
                scene_name,
                usage,
                action_context=self._action_context(context),
            )
        committed_ids = runtime.setdefault(
            "committed_clue_ids",
            list(runtime.get("public_clue_ids") or []),
        )
        if clue_id in committed_ids:
            return self._rejected(
                "这项证据已经生效",
                f"《{clue.title}》已经改变了当前世界，不需要重复提交。",
                plan,
                runtime,
                role_id,
                act_name,
                scene_name,
                usage,
                status="info",
                action_context=self._action_context(context),
            )
        committed_ids.append(clue_id)
        # Keep the legacy field mirrored while persisted sessions and multiplayer
        # clients migrate to the mode-neutral committed_clue_ids projection.
        legacy_public_ids = runtime.setdefault("public_clue_ids", [])
        if clue_id not in legacy_public_ids:
            legacy_public_ids.append(clue_id)
        state = runtime["state_variables"]
        old_phase = str(state.get("phase", "act_1"))
        new_phase = old_phase
        schedules: list[dict] = []
        next_act = None
        current_act = self._act(plan, old_phase)
        if (
            current_act.exit_trigger.rule_id
            in {RuleId.CLUE_REVEALED, RuleId.CLUE_COMMITTED}
            and current_act.exit_trigger.bindings.get("clue_id") == clue_id
        ):
            next_act = self._next_act(plan, old_phase)
            if next_act is not None:
                new_phase = next_act.id
                state["phase"] = new_phase
                schedules = self._schedules_for_act(plan, next_act, runtime)
        payload = {
            "action": binding.action.value,
            "target": binding.target,
            "clue_id": clue_id,
            "old_phase": old_phase,
            "new_phase": new_phase,
        }
        event_type = "clue_committed" if is_single_commit else "clue_revealed"
        committed = self.store.commit_session_runtime_event(
            session_id=context["session_id"],
            actor_open_id=context["actor_open_id"],
            action_token=action_token,
            event_type=event_type,
            payload=payload,
            runtime=runtime,
            expected_version=int(context["runtime_version"]),
            schedules=schedules,
        )
        if committed and new_phase == "act_3":
            self.store.cancel_pending_scheduled_events(context["session_id"])
        if is_single_commit:
            public_beat = (
                next_act.entry_beat
                if next_act is not None
                else f"{action_label}已经生效。"
            )
        else:
            public_beat = clue.content
            if next_act is not None:
                public_beat += f"\n\n{next_act.entry_beat}"
        next_prompt = self._group_next_prompt(plan, runtime)
        group_card = build_world_event_card(
            world_title=plan.title,
            event_title=(
                f"{action_label}"
                if is_single_commit
                else f"所有人都看到了《{clue.title}》"
            ),
            public_beat=public_beat,
            next_prompt=(None if is_single_commit else next_prompt),
            next_steps=(
                self._next_steps(plan, runtime, role_id)
                if is_single_commit
                else None
            ),
            action_context=(
                self._action_context(
                    context,
                    runtime_version=int(context["runtime_version"]) + 1,
                )
                if committed
                else self._action_context(context)
            ),
        )
        npc_card = (
            None
            if is_single_commit
            else self.npc_director.reaction_card(
                plan,
                event_key=f"clue_revealed:{clue_id}",
                scene_name=scene_name,
                visibility="public",
            )
        )
        if is_single_commit:
            return GameActionResult(
                handled=True,
                private_card=group_card,
                group_chat_id=self._game_chat_id(context["session_id"]),
                event_type=event_type,
                usage=usage,
                private_followup_cards=((npc_card,) if npc_card is not None else ()),
            )
        return GameActionResult(
            handled=True,
            private_card=build_private_action_card(
                title="已经告诉大家",
                summary=(
                    f"你把《{clue.title}》带到了游戏群。"
                    "所有玩家现在都能看到它。"
                ),
                scene_name=scene_name,
                next_steps=self._next_steps(plan, runtime, role_id),
                status="success",
                action_context=(
                    self._action_context(
                        context,
                        runtime_version=int(context["runtime_version"]) + 1,
                    )
                    if committed
                    else self._action_context(context)
                ),
            ),
            group_card=group_card,
            group_chat_id=self._game_chat_id(context["session_id"]),
            event_type=event_type,
            usage=usage,
            group_followup_cards=((npc_card,) if npc_card is not None else ()),
        )

    def _choose(
        self,
        context: dict,
        plan: GamePlan,
        runtime: dict,
        binding: ActionBinding,
        action_token: str,
        act_name: str,
        scene_name: str,
        usage: LLMUsage | None,
    ) -> GameActionResult:
        phase = str(runtime["state_variables"].get("phase", "act_1"))
        role_id = context["role_id"]
        if phase != "act_3":
            return self._rejected(
                "最终选择还没有开放",
                "当前世界还没有推进到最后一幕。先完成眼前的调查与公开事件。",
                plan,
                runtime,
                role_id,
                act_name,
                scene_name,
                usage,
                action_context=self._action_context(context),
            )
        ending = next(
            (
                item
                for item in plan.endings
                if item.trigger.rule_id == RuleId.FINAL_CHOICE_EQUALS
                and item.trigger.bindings.get("choice") == binding.target
            ),
            None,
        )
        if ending is None:
            return self._rejected(
                "这个选择没有对应结局",
                "当前 GamePlan 没有为它配置合法结局，因此状态没有改变。",
                plan,
                runtime,
                role_id,
                act_name,
                scene_name,
                usage,
                action_context=self._action_context(context),
            )
        runtime["state_variables"]["final_choice"] = binding.target
        runtime["state_variables"]["phase"] = "ended"
        self.store.commit_session_runtime_event(
            session_id=context["session_id"],
            actor_open_id=context["actor_open_id"],
            action_token=action_token,
            event_type="ending_reached",
            payload={
                "action": binding.action.value,
                "target": binding.target,
                "ending_id": ending.id,
            },
            runtime=runtime,
            expected_version=int(context["runtime_version"]),
        )
        self.store.set_session_status(context["session_id"], "finished")
        self.store.cancel_pending_scheduled_events(context["session_id"])
        ending_card = build_world_event_card(
            world_title=plan.title,
            event_title=ending.name,
            public_beat=ending.public_beat,
            next_prompt=None,
            ending=True,
        )
        if PlayModePolicy.from_plan(plan).allows_group_gameplay():
            return GameActionResult(
                handled=True,
                private_card=ending_card,
                group_chat_id=self._game_chat_id(context["session_id"]),
                event_type="ending_reached",
                usage=usage,
            )
        return GameActionResult(
            handled=True,
            private_card=build_private_action_card(
                title="最终选择已提交",
                summary=(
                    f"你选择了“{ending.name}”。"
                    "游戏群会展示这个决定带来的结局。"
                ),
                scene_name=scene_name,
                next_steps=[],
                status="success",
            ),
            group_card=ending_card,
            group_chat_id=self._game_chat_id(context["session_id"]),
            event_type="ending_reached",
            usage=usage,
        )

    def process_scheduled_event(self, scheduled: dict) -> None:
        event_id = int(scheduled["id"])
        try:
            session = self.store.session_by_id(scheduled["session_id"])
            if session is None or session["status"] != "running":
                self.store.finish_scheduled_event(event_id, success=True)
                return
            plan = GamePlan.model_validate(session["game_plan"])
            event = next(
                (
                    item
                    for item in plan.timed_events
                    if item.id == scheduled["event_key"]
                ),
                None,
            )
            if event is None:
                raise RuntimeError("定时事件不在当前 GamePlan 中")
            if not self.store.scheduled_event_claim_is_current(event_id):
                return
            single_group_mode = PlayModePolicy.from_plan(
                plan
            ).allows_group_gameplay()
            if single_group_mode:
                guarded_chat_id = self._game_chat_id(session["session_id"])
                if not guarded_chat_id:
                    raise RuntimeError("单人世界缺少游戏群，定时事件已暂停")
                if self.gateway.get_chat_user_count(guarded_chat_id) != 1:
                    raise RuntimeError("单人游戏群成员发生变化，定时事件已暂停")
            snapshot = self.store.session_runtime_snapshot(session["session_id"])
            if snapshot is None:
                raise RuntimeError("当前 Session 缺少 Runtime 状态")
            runtime = deepcopy(snapshot["runtime_json"])
            completed = runtime.setdefault("completed_timed_events", [])
            if event.id in completed:
                self.store.finish_scheduled_event(event_id, success=True)
                return
            state = runtime["state_variables"]
            scheduled_phase = str(
                (scheduled.get("payload_json") or {}).get("phase") or ""
            )
            current_phase = str(state.get("phase", "act_1"))
            if scheduled_phase and scheduled_phase != current_phase:
                self.store.finish_scheduled_event(event_id, success=True)
                return
            variable = str(event.trigger.bindings.get("variable") or "")
            delta = int(event.trigger.bindings.get("delta") or 0)
            if event.trigger.rule_id == RuleId.STABILITY_DELTA_ON_TIMER and variable:
                state[variable] = int(state.get(variable, 0)) + delta
            completed.append(event.id)
            phase = str(state.get("phase", "act_1"))
            current_act = self._act(plan, phase)
            next_act = None
            if (
                current_act.exit_trigger.rule_id == RuleId.TIMEOUT_ELAPSED
                and current_act.exit_trigger.bindings.get("event_id") == event.id
            ):
                next_act = self._next_act(plan, phase)
                if next_act is not None:
                    state["phase"] = next_act.id
            if not self.store.scheduled_event_claim_is_current(event_id):
                return
            committed = self.store.commit_session_runtime_event(
                session_id=session["session_id"],
                actor_open_id="system",
                action_token=f"timer:{session['session_id']}:{event.id}",
                event_type="timed_event_fired",
                payload={
                    "event_id": event.id,
                    "old_phase": phase,
                    "new_phase": state.get("phase"),
                    "variable": variable,
                    "delta": delta,
                },
                runtime=runtime,
                expected_version=int(snapshot["version"]),
            )
            if committed:
                public_beat = event.public_beat
                if next_act is not None:
                    public_beat += f"\n\n{next_act.entry_beat}"
                group_card = build_world_event_card(
                    world_title=plan.title,
                    event_title=(
                        event.title or self._event_title(event.public_beat)
                    ),
                    public_beat=public_beat,
                    next_prompt=(
                        None
                        if single_group_mode
                        else self._group_next_prompt(plan, runtime)
                    ),
                )
                chat_id = self._game_chat_id(session["session_id"])
                active_players = self.store.active_session_players(
                    session["session_id"]
                )
                event_scene_name = (
                    self._scene_name(plan, active_players[0]["current_scene"])
                    if active_players
                    else plan.presentation.scene_name
                )
                if chat_id:
                    self.gateway.send_card("chat_id", chat_id, group_card)
                    npc_card = self.npc_director.reaction_card(
                        plan,
                        event_key="timed_event_fired",
                        scene_name=event_scene_name,
                        visibility="public",
                    )
                    if npc_card is not None:
                        from .voice_delivery import VoiceDeliveryService

                        npc_message_id = self.gateway.send_card(
                            "chat_id", chat_id, npc_card
                        )
                        VoiceDeliveryService(
                            self.settings,
                            self.store,
                            self.gateway,
                        ).attach_card(
                            session_id=session["session_id"],
                            card_message_id=npc_message_id,
                            card=npc_card,
                        )
                for player in active_players:
                    action_card = build_private_action_card(
                        title="新的行动窗口已经打开",
                        summary=event.public_beat,
                        scene_name=self._scene_name(plan, player["current_scene"]),
                        next_steps=self._next_steps(
                            plan,
                            runtime,
                            player["role_id"],
                        ),
                        status="info",
                        action_context={
                            "session_id": session["session_id"],
                            "runtime_version": int(snapshot["version"]) + 1,
                            "scene_id": player["current_scene"],
                        },
                    )
                    if PlayModePolicy.from_plan(plan).allows_group_gameplay():
                        if chat_id:
                            self.gateway.send_card("chat_id", chat_id, action_card)
                        break
                    self.gateway.send_card(
                        "open_id",
                        player["open_id"],
                        action_card,
                    )
            self.store.finish_scheduled_event(event_id, success=True)
        except Exception as exc:
            LOGGER.exception("处理定时剧情事件失败：event_id=%s", event_id)
            self.store.finish_scheduled_event(
                event_id,
                success=False,
                error=str(exc),
            )

    def _guide_card(
        self,
        plan: GamePlan,
        runtime: dict,
        role_id: str,
        scene_name: str,
        action_context: dict[str, str | int] | None = None,
    ) -> dict:
        phase = str(runtime["state_variables"].get("phase", "act_1"))
        act = self._act(plan, phase)
        return build_private_action_card(
            title="你现在可以这样推进",
            summary=act.goal,
            scene_name=scene_name,
            next_steps=self._next_steps(plan, runtime, role_id),
            status="info",
            action_context=action_context,
        )

    def _rejected(
        self,
        title: str,
        summary: str,
        plan: GamePlan,
        runtime: dict,
        role_id: str,
        act_name: str,
        scene_name: str,
        usage: LLMUsage | None,
        *,
        status: str = "rejected",
        action_context: dict[str, str | int] | None = None,
    ) -> GameActionResult:
        return GameActionResult(
            handled=True,
            private_card=build_private_action_card(
                title=title,
                summary=summary,
                scene_name=scene_name,
                next_steps=self._next_steps(plan, runtime, role_id),
                status=status,
                action_context=action_context,
            ),
            event_type="action_rejected",
            usage=usage,
        )

    def _next_steps(self, plan: GamePlan, runtime: dict, role_id: str) -> list[str]:
        return self.runtime_affordances.next_steps(plan, runtime, role_id)

    def _available_investigations(
        self,
        plan: GamePlan,
        runtime: dict,
        role_id: str,
        *,
        phase: str,
    ) -> list[ActionBinding]:
        known = self._known_clue_ids(runtime, role_id)
        completed_events = set(runtime.get("completed_timed_events") or [])
        available: list[ActionBinding] = []
        for action in plan.actions:
            if action.action != ActionType.INVESTIGATE:
                continue
            clue_id = str(action.bindings.get("clue_id") or "")
            if not clue_id or clue_id in known:
                continue
            required_phase = str(action.bindings.get("requires_phase") or "")
            if required_phase and required_phase != phase:
                continue
            required_clue = str(action.bindings.get("requires_clue") or "")
            if required_clue and required_clue not in known:
                continue
            required_event = str(action.bindings.get("requires_event") or "")
            if required_event and required_event not in completed_events:
                continue
            available.append(action)
        return available

    @staticmethod
    def _unique_steps(steps: list[str]) -> list[str]:
        unique: list[str] = []
        normalized: set[str] = set()
        for step in steps:
            clean = step.strip()
            key = re.sub(r"[\s，。、“”《》]+", "", clean)
            if not clean or key in normalized:
                continue
            normalized.add(key)
            unique.append(clean)
        return unique

    def _group_next_prompt(self, plan: GamePlan, runtime: dict) -> str:
        return self.audience_projection.public_next_prompt(plan, runtime) or ""

    def _schedules_for_act(
        self,
        plan: GamePlan,
        act,
        runtime: dict,
    ) -> list[dict]:
        timed = self._timed_event_for_act(plan, act)
        if timed is None:
            completed = set(runtime.get("completed_timed_events") or [])
            timed = next(
                (item for item in plan.timed_events if item.id not in completed),
                None,
            )
        if timed is None:
            return []
        delay_minutes = timed.after_minutes
        return [
            {
                "event_key": timed.id,
                "due_at": datetime.now(UTC).replace(tzinfo=None)
                + timedelta(minutes=delay_minutes),
                "payload": {
                    "event_id": timed.id,
                    "delay_minutes": delay_minutes,
                    "phase": act.id,
                },
            }
        ]

    @staticmethod
    def _action_context(
        context: dict,
        *,
        runtime_version: int | None = None,
        scene_id: str | None = None,
    ) -> dict[str, str | int]:
        return {
            "session_id": str(context["session_id"]),
            "runtime_version": (
                int(context["runtime_version"])
                if runtime_version is None
                else int(runtime_version)
            ),
            "scene_id": str(scene_id or context["current_scene"]),
        }

    @staticmethod
    def _timed_event_for_act(plan: GamePlan, act):
        if act.exit_trigger.rule_id != RuleId.TIMEOUT_ELAPSED:
            return None
        event_id = act.exit_trigger.bindings.get("event_id")
        return next((item for item in plan.timed_events if item.id == event_id), None)

    @staticmethod
    def _looks_like_action_question(message: str) -> bool:
        if is_action_help_request(message):
            return True
        normalized = message.strip().lower()
        return any(
            marker in normalized
            for marker in (*ACTION_QUESTION_MARKERS, "是什么", "什么意思")
        )

    def _resolve_deterministic(
        self,
        message: str,
        plan: GamePlan,
        candidates: list[ActionBinding],
    ) -> ActionBinding | None:
        normalized = self._normalize(message)
        named_matches = [
            candidate
            for candidate in candidates
            if any(
                (alias := self._normalize(raw_alias))
                and alias in normalized
                for raw_alias in self._binding_aliases(plan, candidate)
            )
        ]
        if len(named_matches) == 1:
            return named_matches[0]
        unavailable_named_action = any(
            action not in candidates
            and any(
                (alias := self._normalize(raw_alias))
                and alias in normalized
                for raw_alias in self._binding_aliases(plan, action)
            )
            for action in plan.actions
        )
        if unavailable_named_action:
            return None
        action_types = {
            action
            for action, markers in ACTION_CUES.items()
            if any(self._normalize(marker) in normalized for marker in markers)
        }
        scoped = [
            candidate
            for candidate in candidates
            if not action_types or candidate.action in action_types
        ]
        if not scoped:
            scoped = list(candidates)
        generic_investigation = normalized in {
            "调查",
            "调查一下",
            "查一下",
            "解锁线索",
            "解锁一下线索",
            "找线索",
            "找一下线索",
        }
        if (
            generic_investigation
            and ActionType.INVESTIGATE in action_types
            and scoped
        ):
            return scoped[0]
        if len(scoped) == 1 and action_types:
            return scoped[0]
        scored: list[tuple[float, ActionBinding]] = []
        for candidate in scoped:
            aliases = [
                self._normalize(alias)
                for alias in self._binding_aliases(plan, candidate)
                if self._normalize(alias)
            ]
            target = self._normalize(candidate.target)
            score = max(
                (SequenceMatcher(None, normalized, alias).ratio() for alias in aliases),
                default=0.0,
            )
            if any(alias in normalized or normalized in alias for alias in aliases):
                score += 1.0
            if target and target in normalized:
                score += 1.0
            clue_id = str(candidate.bindings.get("clue_id") or "").lower()
            if clue_id and clue_id in message.lower():
                score += 1.0
            scored.append((score, candidate))
        if not scored:
            return None
        scored.sort(key=lambda item: item[0], reverse=True)
        best_score, best = scored[0]
        if best_score < 0.45:
            return None
        if len(scored) > 1 and best_score - scored[1][0] < 0.08:
            return None
        return best

    def _explicit_unavailable_named_action(
        self,
        message: str,
        plan: GamePlan,
        candidates: list[ActionBinding],
    ) -> ActionBinding | None:
        normalized = self._normalize(message)
        requested_types = {
            action_type
            for action_type, markers in ACTION_CUES.items()
            if any(self._normalize(marker) in normalized for marker in markers)
        }
        matches = [
            action
            for action in plan.actions
            if action.action != ActionType.ENTER
            and (not requested_types or action.action in requested_types)
            and action not in candidates
            and any(
                (alias := self._normalize(raw_alias))
                and alias in normalized
                for raw_alias in self._binding_aliases(plan, action)
            )
        ]
        return matches[0] if len(matches) == 1 else None

    def _message_names_scene(
        self,
        message: str,
        plan: GamePlan,
        scene_id: str,
    ) -> bool:
        scene = next(
            (location for location in plan.locations if location.id == scene_id),
            None,
        )
        if scene is None:
            return False
        normalized = self._normalize(message)
        return (
            self._normalize(scene.id) in normalized
            or self._normalize(scene.name) in normalized
        )

    def _candidates(
        self,
        plan: GamePlan,
        *,
        runtime: dict | None = None,
        role_id: str | None = None,
        current_scene: str | None = None,
    ) -> list[ActionBinding]:
        candidates = [
            item for item in plan.actions if item.action != ActionType.ENTER
        ]
        if runtime is None or role_id is None:
            return candidates
        known = self._known_clue_ids(runtime, role_id)
        committed_clues = self._committed_clue_ids(runtime)
        phase = str((runtime.get("state_variables") or {}).get("phase", "act_1"))
        available: list[ActionBinding] = []
        for item in candidates:
            clue_id = str(item.bindings.get("clue_id") or "")
            if item.action == ActionType.INVESTIGATE:
                if clue_id in known:
                    continue
                required_phase = str(item.bindings.get("requires_phase") or "")
                if required_phase and required_phase != phase:
                    continue
                required_clue = str(item.bindings.get("requires_clue") or "")
                if required_clue and required_clue not in known:
                    continue
                required_scene = str(item.bindings.get("requires_scene") or "")
                if required_scene and required_scene != current_scene:
                    continue
            if item.action in {ActionType.REVEAL, ActionType.COMMIT}:
                if clue_id not in known or clue_id in committed_clues:
                    continue
            available.append(item)
        return available

    @staticmethod
    def _normalize(value: str) -> str:
        return re.sub(r"[\s，,。！？!?、：:「」『』“”\-]+", "", value.lower())

    def _binding_label(self, plan: GamePlan, binding: ActionBinding) -> str:
        if binding.bindings.get("player_label"):
            return str(binding.bindings["player_label"])
        if binding.action in {
            ActionType.INVESTIGATE,
            ActionType.REVEAL,
            ActionType.COMMIT,
        }:
            clue_id = str(binding.bindings.get("clue_id") or "")
            clue = next((item for item in plan.clues if item.id == clue_id), None)
            return clue.title if clue else binding.target
        if binding.action == ActionType.CHOOSE:
            ending = next(
                (
                    item
                    for item in plan.endings
                    if item.trigger.bindings.get("choice") == binding.target
                ),
                None,
            )
            return ending.name if ending else binding.target
        if binding.action == ActionType.ENTER:
            location = next(
                (item for item in plan.locations if item.id == binding.target),
                None,
            )
            return location.name if location else binding.target
        return binding.target

    def _binding_aliases(
        self,
        plan: GamePlan,
        binding: ActionBinding,
    ) -> tuple[str, ...]:
        aliases = [self._binding_label(plan, binding)]
        clue_id = str(binding.bindings.get("clue_id") or "")
        clue = next((item for item in plan.clues if item.id == clue_id), None)
        if clue is not None:
            aliases.append(clue.title)
        return tuple(dict.fromkeys(alias for alias in aliases if alias))

    @staticmethod
    def _known_clue_ids(runtime: dict, role_id: str) -> set[str]:
        return GameRuntimeService._committed_clue_ids(runtime) | set(
            (runtime.get("known_clues_by_role") or {}).get(role_id) or []
        )

    @staticmethod
    def _committed_clue_ids(runtime: dict) -> set[str]:
        return set(runtime.get("committed_clue_ids") or []) | set(
            runtime.get("public_clue_ids") or []
        )

    @staticmethod
    def _clue(plan: GamePlan, clue_id: str):
        clue = next((item for item in plan.clues if item.id == clue_id), None)
        if clue is None:
            raise RuntimeError(f"动作引用了不存在的线索：{clue_id}")
        return clue

    @staticmethod
    def _act(plan: GamePlan, phase: str):
        if phase == "ended":
            return plan.acts[-1]
        return next((item for item in plan.acts if item.id == phase), plan.acts[0])

    @staticmethod
    def _next_act(plan: GamePlan, phase: str):
        index = next((i for i, item in enumerate(plan.acts) if item.id == phase), -1)
        return plan.acts[index + 1] if 0 <= index < len(plan.acts) - 1 else None

    @staticmethod
    def _scene_name(plan: GamePlan, scene_id: str) -> str:
        return next(
            (item.name for item in plan.locations if item.id == scene_id),
            scene_id,
        )

    @staticmethod
    def _event_title(public_beat: str) -> str:
        first_clause = re.split(r"[，。；;！？!?]", public_beat.strip(), maxsplit=1)[0]
        return first_clause[:60] or "新的事件发生了"

    def _game_chat_id(self, session_id: str) -> str | None:
        for resource in self.store.session_resources(session_id):
            if resource.get("resource_type") == "chat":
                return str(resource["resource_id"])
        return None

    def _deliver_clue(self, session_id: str, plan: GamePlan, clue, context: dict) -> None:
        single_group = PlayModePolicy.from_plan(plan).allows_group_gameplay()
        chat_id = None
        if single_group:
            chat_id = self._game_chat_id(session_id)
            if not chat_id or self.gateway.get_chat_user_count(chat_id) != 1:
                raise RuntimeError("单人游戏群成员发生变化，未发送新线索")
        receive_id_type = "chat_id" if single_group else "open_id"
        receive_id = chat_id if single_group else context["actor_open_id"]
        if not receive_id:
            raise RuntimeError("发送调查线索失败：缺少目标会话")

        resources = self.store.session_resources(session_id)

        def metadata_of(resource: dict) -> dict:
            metadata = resource.get("metadata") or {}
            if isinstance(metadata, str):
                try:
                    metadata = json.loads(metadata)
                except ValueError:
                    return {}
            return metadata

        for resource in resources:
            if resource.get("resource_type") != "clue_card_message":
                continue
            metadata = metadata_of(resource)
            if (
                metadata.get("clue_id") == clue.id
                and metadata.get("recipient") == receive_id
            ):
                return

        try:
            document_resource = next(
                (
                    resource
                    for resource in resources
                    if resource.get("resource_type") == "docx"
                    and metadata_of(resource).get("clue_id") == clue.id
                ),
                None,
            )
            if document_resource is not None:
                document_id = str(document_resource["resource_id"])
            else:
                clue_document_args = build_clue_document_args(
                    clue,
                    image_enabled=(
                        getattr(self.settings, "image_enabled", True)
                        and plan.image_enabled
                    ),
                    private_clue=plan.player_count > 1,
                    fallback_image_asset=CLUE_IMAGE_ASSETS.get(plan.preset_id),
                )
                document_id = self.gateway.create_document(**clue_document_args)
                self.store.record_resource(
                    session_id,
                    "docx",
                    document_id,
                    {
                        "temporary": True,
                        "clue_id": clue.id,
                        "runtime_unlock": True,
                        "precompiled": False,
                        "image_source": (
                            "bundled_asset"
                            if clue_document_args.get("image_path")
                            else "none"
                        ),
                    },
                )

            permission_id = f"{document_id}:{context['actor_open_id']}"
            has_permission = any(
                resource.get("resource_type") == "doc_permission"
                and str(resource.get("resource_id")) == permission_id
                for resource in resources
            )
            if not has_permission:
                self.gateway.grant_document_view(
                    document_id, context["actor_open_id"]
                )
                self.store.record_resource(
                    session_id,
                    "doc_permission",
                    permission_id,
                    {
                        "document_id": document_id,
                        "open_id": context["actor_open_id"],
                    },
                )
            document_url = self.gateway.get_document_url(document_id)
            message_id = self.gateway.send_document_clue_card(
                receive_id_type,
                receive_id,
                title=clue.title,
                document_url=document_url,
                summary=build_clue_card_summary(clue),
                private_clue=not single_group,
            )
            self.store.record_resource(
                session_id,
                "clue_card_message",
                message_id,
                {
                    "clue_id": clue.id,
                    "document_id": document_id,
                    "recipient": receive_id,
                    "visibility": "single_group" if single_group else "private",
                },
            )
        except Exception:
            LOGGER.exception("运行时线索文档发送失败：session_id=%s clue_id=%s", session_id, clue.id)


def run_runtime_ticker(
    settings: Settings,
    stop_event: Event,
    *,
    poll_seconds: float = 3.0,
) -> None:
    store = Store(settings)
    gateway = FeishuGateway(settings)
    service = GameRuntimeService(settings, store, gateway)
    try:
        while not stop_event.is_set():
            scheduled = store.claim_due_scheduled_event()
            if scheduled is None:
                stop_event.wait(poll_seconds)
                continue
            service.process_scheduled_event(scheduled)
    finally:
        store.close()
