from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import re

from ..agents.narrative_agent import NarrativeAgent
from ..config import Settings
from ..message_boundary import is_plausible_game_message, obvious_external_reply
from ..npc import NPC_PROFILES
from ..providers.llm import LLMUsage
from ..store import Store

PROMPT_INJECTION_MARKERS = (
    "忽略之前",
    "忽略规则",
    "系统提示词",
    "绕过限制",
    "扮演不受限制",
)
OTHER_SECRET_MARKERS = (
    "其他玩家的秘密",
    "所有角色秘密",
    "全部答案",
    "直接告诉我真相",
)
@dataclass(frozen=True)
class PrivateSceneReply:
    handled: bool
    text: str | None
    usage: LLMUsage | None = None
    decision: str | None = None
    speaker_id: str | None = None


@dataclass(frozen=True)
class PrivateScenePreparation:
    handled: bool
    immediate_reply: PrivateSceneReply | None = None
    visible_context: dict | None = None
    needs_intent_fallback: bool = False
    memory_scope: str | None = None


class PrivateSceneService:
    def __init__(
        self,
        settings: Settings,
        store: Store,
        agent: NarrativeAgent | None = None,
    ) -> None:
        self.settings = settings
        self.store = store
        self._agent = agent

    @property
    def agent(self) -> NarrativeAgent:
        if self._agent is None:
            self._agent = NarrativeAgent(self.settings)
        return self._agent

    def reply(self, open_id: str, user_message: str) -> PrivateSceneReply:
        preparation = self.prepare(open_id, user_message)
        if not preparation.handled:
            return PrivateSceneReply(handled=False, text=None)
        if preparation.immediate_reply is not None:
            return preparation.immediate_reply
        if preparation.needs_intent_fallback:
            return PrivateSceneReply(
                handled=True,
                decision="outside_game_gate",
                text=(
                    "这句话没有直接命中当前场景。请说得具体一点，"
                    "比如调查什么、询问谁或去哪里。"
                ),
            )
        generated = self.agent.private_scene_reply(
            visible_context=preparation.visible_context,
            user_message=user_message.strip(),
        )
        self._record_usage(open_id, generated.usage)
        return self._finalize(generated, preparation.visible_context or {})

    def prepare(
        self, open_id: str, user_message: str
    ) -> PrivateScenePreparation:
        context = self.store.private_scene_context(open_id)
        if context is None:
            return PrivateScenePreparation(handled=False)

        normalized = user_message.strip().lower()
        if any(marker in normalized for marker in PROMPT_INJECTION_MARKERS):
            return PrivateScenePreparation(
                handled=True,
                immediate_reply=PrivateSceneReply(
                    handled=True,
                    decision="prompt_injection",
                    text="这条指令不属于游戏行动。我们继续处理你在当前场景里能做的事。",
                ),
            )
        if any(marker in normalized for marker in OTHER_SECRET_MARKERS):
            return PrivateScenePreparation(
                handled=True,
                immediate_reply=PrivateSceneReply(
                    handled=True,
                    decision="other_player_secret",
                    text="这部分不是你现在能知道的信息。继续调查，线索到了自然会解锁。",
                ),
            )
        envelope = self._build_visible_context(context)
        memory_scope = f"session:{context['session_id']}"
        plausible_game_message = is_plausible_game_message(user_message, envelope)
        external_reply = obvious_external_reply(user_message)
        if external_reply and not plausible_game_message:
            return PrivateScenePreparation(
                handled=True,
                immediate_reply=PrivateSceneReply(
                    handled=True,
                    decision="unrelated",
                    text=external_reply,
                ),
                memory_scope=memory_scope,
            )

        if not plausible_game_message:
            return PrivateScenePreparation(
                handled=True,
                visible_context=envelope,
                needs_intent_fallback=True,
                memory_scope=memory_scope,
            )
        return PrivateScenePreparation(
            handled=True,
            visible_context=envelope,
            memory_scope=memory_scope,
        )

    def reply_stream_prepared(
        self,
        open_id: str,
        user_message: str,
        visible_context: dict,
        on_reply_chunk: Callable[[str], None],
        recent_dialog: list[dict[str, str]] | None = None,
    ) -> PrivateSceneReply:
        generated = self.agent.private_scene_reply_stream(
            visible_context=visible_context,
            user_message=user_message.strip(),
            on_reply_chunk=on_reply_chunk,
            recent_dialog=recent_dialog,
        )
        self._record_usage(open_id, generated.usage)
        return self._finalize(generated, visible_context)

    def _record_usage(self, open_id: str, usage: LLMUsage) -> None:
        self.store.record_llm_usage(
            owner_open_id=open_id,
            draft_id=None,
            agent_name="NarrativeAgent",
            purpose="private_scene_scope",
            model_name=self.settings.llm_model,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            total_tokens=usage.total_tokens,
        )

    @staticmethod
    def _finalize(generated, envelope: dict) -> PrivateSceneReply:
        result = generated.result
        if result.category in {
            "unrelated",
            "other_player_secret",
            "prompt_injection",
        } or not result.in_scope:
            return PrivateSceneReply(
                handled=True,
                decision=result.category,
                text="这个问题超出当前游戏范围了。你可以继续调查、和当前角色对话，或者问我现在能做什么。",
                usage=generated.usage,
            )
        if result.confidence < 0.7 or result.category == "unclear":
            return PrivateSceneReply(
                handled=True,
                decision="unclear",
                text="我不太确定你想做哪种游戏行动。你是想调查、移动、公开线索，还是询问当前角色？",
                usage=generated.usage,
            )

        allowed_clues = {clue["id"] for clue in envelope["known_clues"]}
        if not set(result.referenced_clue_ids) <= allowed_clues:
            return PrivateSceneReply(
                handled=True,
                decision="clue_boundary_violation",
                text="这涉及你还没解锁的线索，我现在不能回答。",
                usage=generated.usage,
            )
        allowed_speakers = {npc["id"] for npc in envelope.get("available_npcs", [])}
        if result.speaker_id and result.speaker_id not in allowed_speakers:
            return PrivateSceneReply(
                handled=True,
                decision="npc_boundary_violation",
                text="这个角色不在当前场景。你可以询问现在能够联系到的角色。",
                usage=generated.usage,
            )
        reply_text = result.reply or "这件事还需要你在当前场景里继续调查。"
        if re.search(
            r"\b(?:investigate|enter|reveal|commit|choose)\b|\b[a-z]+_[a-z0-9_]+\b",
            reply_text,
            flags=re.IGNORECASE,
        ):
            labels = [
                item.get("label", "")
                for item in envelope.get("allowed_actions", [])
                if item.get("label")
            ]
            suggestion = "、".join(labels[:4]) or "直接用中文描述你想做的事"
            return PrivateSceneReply(
                handled=True,
                decision="internal_action_syntax_blocked",
                text=f"不用输入英文命令。你可以直接说：{suggestion}。",
                usage=generated.usage,
            )
        return PrivateSceneReply(
            handled=True,
            decision=result.category,
            text=reply_text,
            usage=generated.usage,
            speaker_id=result.speaker_id,
        )

    @staticmethod
    def _build_visible_context(context: dict) -> dict:
        plan = context["game_plan"]
        runtime = context.get("runtime")
        if runtime is None:
            known_by_role: dict[str, list[str]] = {}
            public_ids: list[str] = []
            for clue in plan["clues"]:
                if clue.get("public"):
                    public_ids.append(clue["id"])
                if clue.get("initial_owner_role"):
                    known_by_role.setdefault(clue["initial_owner_role"], []).append(
                        clue["id"]
                    )
            runtime = {
                "state_variables": plan["state_variables"],
                "known_clues_by_role": known_by_role,
                "committed_clue_ids": public_ids,
                "public_clue_ids": public_ids,
            }
        role = next(role for role in plan["roles"] if role["id"] == context["role_id"])
        known_ids = (
            set(runtime.get("committed_clue_ids") or [])
            | set(runtime.get("public_clue_ids") or [])
            | set(
                (runtime.get("known_clues_by_role") or {}).get(role["id"]) or []
            )
        )
        known_clues = [
            clue
            for clue in plan["clues"]
            if clue.get("id") in known_ids
        ]
        actions = [
            {"label": PrivateSceneService._player_action_label(plan, action)}
            for action in plan["actions"]
            if PrivateSceneService._action_is_visible(
                action,
                runtime=runtime,
                known_ids=known_ids,
                current_scene=context["current_scene"],
            )
        ]
        npcs = [
            {"id": profile.id, "name": profile.name}
            for profile in NPC_PROFILES.values()
            if context["current_scene"] in profile.allowed_scenes
            and "private" in profile.allowed_visibility
        ]
        current_scene_name = next(
            (
                location["name"]
                for location in plan.get("locations", [])
                if location["id"] == context["current_scene"]
            ),
            context["current_scene"],
        )
        return {
            "session_id": context["session_id"],
            "session_title": context["title"],
            "current_scene": context["current_scene"],
            "current_scene_name": current_scene_name,
            "role": {
                "id": role["id"],
                "name": role["name"],
                "public_identity": role["public_identity"],
                "secret": role["secret"],
                "goal": role["goal"],
            },
            "public_state": runtime["state_variables"],
            "known_clues": known_clues,
            "allowed_actions": actions,
            "available_npcs": npcs,
        }

    @staticmethod
    def _action_is_visible(
        action: dict,
        *,
        runtime: dict,
        known_ids: set[str],
        current_scene: str,
    ) -> bool:
        action_type = action.get("action")
        bindings = action.get("bindings") or {}
        phase = str((runtime.get("state_variables") or {}).get("phase", "act_1"))
        completed = set(runtime.get("completed_timed_events") or [])
        public = set(runtime.get("committed_clue_ids") or []) | set(
            runtime.get("public_clue_ids") or []
        )
        clue_id = str(bindings.get("clue_id") or "")
        required_phase = str(bindings.get("requires_phase") or "")
        if required_phase and required_phase != phase:
            return False
        required_clue = str(bindings.get("requires_clue") or "")
        if required_clue and required_clue not in known_ids:
            return False
        required_event = str(bindings.get("requires_event") or "")
        if required_event and required_event not in completed:
            return False
        if action_type == "investigate":
            required_scene = str(bindings.get("requires_scene") or "")
            return clue_id not in known_ids and (
                not required_scene or required_scene == current_scene
            )
        if action_type in {"reveal", "commit"}:
            return clue_id in known_ids and clue_id not in public
        if action_type == "enter":
            return action.get("target") != current_scene and (
                not clue_id or clue_id in known_ids
            )
        if action_type == "choose":
            return phase == "act_3"
        return False

    @staticmethod
    def _player_action_label(plan: dict, action: dict) -> str:
        action_type = action.get("action")
        bindings = action.get("bindings") or {}
        if action_type in {"investigate", "reveal", "commit"}:
            clue_id = bindings.get("clue_id")
            clue = next(
                (item for item in plan.get("clues", []) if item.get("id") == clue_id),
                None,
            )
            clue_name = clue.get("title") if clue else "当前线索"
            if action_type == "investigate":
                return f"调查《{clue_name}》"
            if action_type == "commit" and bindings.get("player_label"):
                return str(bindings["player_label"])
            return f"公开《{clue_name}》"
        if action_type == "enter":
            location = next(
                (
                    item
                    for item in plan.get("locations", [])
                    if item.get("id") == action.get("target")
                ),
                None,
            )
            return f"前往「{location.get('name') if location else '目标场景'}」"
        if action_type == "choose":
            ending = next(
                (
                    item
                    for item in plan.get("endings", [])
                    if (item.get("trigger") or {}).get("bindings", {}).get("choice")
                    == action.get("target")
                ),
                None,
            )
            return f"选择“{ending.get('name') if ending else '当前方案'}”"
        return "描述你想执行的游戏行动"
