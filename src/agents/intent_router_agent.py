from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Literal

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, ConfigDict, Field

from ..config import Settings
from ..creation_slots import extract_creation_preference_slots
from ..player_limits import MULTIPLAYER_MAX_PLAYERS, MULTIPLAYER_MIN_PLAYERS
from ..providers.llm import LLMUsage, create_chat_model, extract_usage


class IntentResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intent: Literal[
        "model_identity",
        "self_identity",
        "game_modes",
        "template_catalog",
        "help",
        "join_help",
        "exit_help",
        "exit_game",
        "system_lifecycle",
        "image_capability",
        "privacy",
        "start_template",
        "start_free",
        "scene",
        "social_bridge",
        "external",
        "confirm_pending_action",
        "reject_pending_action",
        "pending_action_question",
        "creation_advance",
        "creation_modify",
        "creation_question",
        "creation_cancel",
        "creation_single",
        "creation_multiplayer",
        "reset_request",
        "unclear",
    ]
    confidence: float = Field(ge=0, le=1)
    player_count: int | None = Field(
        default=None,
        ge=MULTIPLAYER_MIN_PLAYERS,
        le=MULTIPLAYER_MAX_PLAYERS,
    )
    play_mode: Literal["single", "multiplayer"] | None = None
    content_scale: Literal["short", "standard", "long"] | None = None
    system_actions: list[
        Literal["exit_game", "reset_state", "reset_conversation"]
    ] = Field(default_factory=list, max_length=3)
    reset_scope: Literal[
        "story",
        "config",
        "draft",
        "game",
        "restart",
        "reconfigure",
        "conversation",
        "all_games",
        "unclear",
    ] | None = None


@dataclass(frozen=True)
class IntentResponse:
    result: IntentResult
    usage: LLMUsage


class IntentRouterAgent:
    def __init__(self, settings: Settings) -> None:
        self.model = create_chat_model(
            settings,
            temperature=0,
            api_mode="chat_completions",
            max_output_tokens=32,
            model_name=settings.llm_intent_model,
        )

    def classify(
        self,
        *,
        phase: str,
        user_message: str,
        recent_dialog: list[dict[str, str]] | None = None,
        decision_context: dict[str, object] | None = None,
    ) -> IntentResponse:
        if phase == "reset_scope":
            system_prompt = (
                "只判断用户想重置哪一部分，不回答、不解释、不执行。"
                "必须结合 decision_context 中当前是否有故事编辑器、创建草稿、配置阶段和运行中 Session。"
                "S=清空或重写当前故事；C=只重置人数、内容量、图片等本局设置；"
                "D=放弃当前创建草稿并回到入口；G=结束并清理整个游戏；"
                "A=结束并清理自己创建的所有游戏；"
                "R=保留同一世界和当前内容量，直接从头重新开一局；"
                "P=保留世界设定，但先重新选择轻量、完整或丰富，暂不直接开局；"
                "V=让机器人不再参考先前聊天；U=仍然不明确。"
                "‘所有状态都重置、全部清掉’是G；创建阶段说‘重新开始创建’是D；"
                "运行阶段说‘同一局从头再来’是R；‘重新选进度、换成丰富再来’是P。"
                "只输出“代码|置信度”。"
            )
        elif phase.startswith("creation:"):
            stage = phase.split(":", 1)[1]
            common = (
                "只判断用户在创建游戏流程中想做什么，不回答，不解释，不执行。"
                "结合当前阶段和最近对话理解近义、省略和口语表达。"
                "通用产品问题可返回：M=模型身份；H=产品帮助；"
                "G=玩法总览、创建方式、单人与多人区别或内容量区别；"
                "C=询问有哪些现成模板世界；J=如何加入；E=如何退出；I=图片能力；P=数据隐私；"
                "Z=询问用户自己在飞书或当前游戏中的身份。"
                "用户想放弃当前草稿并重新打开模板目录时返回T。"
                "例如‘这个不太喜欢想换一个、看看别的世界、回到刚才那几个现成故事’返回T。"
                "如果同一句还说明单人、多人、2到6人或轻量、完整、丰富，"
                "在T后追加+SINGLE、+MULTIPLAYER、+PLAYERS_2到+PLAYERS_6、"
                "+SCALE_SHORT、+SCALE_STANDARD或+SCALE_LONG；槽位顺序不影响结果。"
                "在允许D的阶段，只改角色、场景、结局或剧情细节返回D，不能返回T。"
                f"当前阶段={stage}。"
            )
            if stage == "mode_select":
                system_prompt = common + (
                    "本阶段只允许：O=选择单人；R=选择多人，明确人数时写成R2到R6；"
                    "Q=询问当前创建流程；K=取消创建；T=重新选择模板；"
                    "B=普通寒暄或现实情绪表达；"
                    "X=与创建游戏无关的现实任务或通用问答；U=不确定。"
                    "只输出“代码|置信度”，多人可输出“R人数|置信度”。"
                )
            else:
                system_prompt = common + (
                    "游玩方式已经处理完，本阶段禁止返回O或R。"
                    "只允许：A=保留当前内容并进入下一阶段或确认开局；"
                    "D=修改、补充或继续讨论剧情/配置；Q=询问当前创建流程；"
                    "K=取消创建；T=重新选择模板；"
                    "B=普通寒暄或现实情绪表达；X=与创建游戏无关的现实任务或通用问答；"
                    "U=不确定。"
                    "用户说‘可以了、差不多了、就按现在的、往下走、不用再改’通常是A。"
                    "用户提出新的世界事实或修改要求是D。"
                    "在预览阶段，‘能不能玩艾泽拉斯的场景、可不可以换到某个世界、"
                    "我想把背景改成某地’是在询问并提出剧情修改，必须返回D，不是Q或U。"
                    "Q只表示询问创建流程本身，不包含对世界、场景、角色或剧情的改动。"
                    "如果现实事物被明确作为虚构剧情、角色行为或线索，则是D，不是X。"
                    "只输出“代码|置信度”。"
                )
        elif phase == "replace_running_session":
            system_prompt = (
                "只判断用户如何回应‘结束并清理上一局，再开始新世界’这一确认。"
                "必须结合 decision_context.previous_question 判断短句所指对象。"
                "confirm_effect 是同意后的含义，reject_effect 是拒绝后的含义。"
                "Y=明确同意清理并继续；N=拒绝清理或希望保留上一局；"
                "W=询问会清理什么、能否恢复或其他影响；U=不确定。"
                "‘可以、好、结束吧、结束上一局、关掉吧、先清掉再开、"
                "把旧的收好接着开这个、上一局不要了、再试一次’属于Y。"
                "在这个阶段，单独说‘结束吧’是同意结束上一局，不是取消本次操作。"
                "‘不用、先留着、算了、继续上一局’属于N。"
                "不要回答，不要执行，只输出“代码|置信度”。"
            )
        elif phase == "playing":
            system_prompt = (
                "只分类，不回答，不解释，不执行。当前用户正在游戏中。"
                "系统生命周期动作允许多选：EXIT=退出当前游戏；"
                "RESET_STATE=重置并清理整局；RESET_CONVERSATION=清空个人对话上下文。"
                "同一句包含多个动作时必须全部输出，用加号连接，"
                "例如‘退出并重置’输出EXIT+RESET_STATE|0.99，"
                "‘退出游戏并清空对话’输出EXIT+RESET_CONVERSATION|0.99。"
                "只表达退出也优先输出EXIT|置信度。"
                "这些代码只是动作提议，权限由程序判断。"
                "decision_context 会说明是否仍有运行中的 Session、参与状态、管理员身份、"
                "各动作影响和上一轮系统动作结果。用它理解‘再把那局收掉、刚才那个也清掉’"
                "等省略指代，但不要因为用户没有权限就忽略他表达的 RESET_STATE。"
                "必须区分已经完成的动作和本轮新请求：如果 participant_status=agent_controlled，"
                "previous_system_result 也确认用户已经退出，那么‘刚才已经退了，剩下那局也收掉’"
                "只提出RESET_STATE，不要重复提出EXIT；只有用户明确要求重试退出时才再次提出EXIT。"
                "E=询问怎么退出、能否退出；S=当前游戏场景中的行动或问题；"
                "M=模型身份；H=产品帮助；G=玩法总览或三层选择的区别；"
                "C=询问有哪些现成模板世界；"
                "I=图片能力；P=数据隐私；B=普通寒暄或现实情绪表达；"
                "Z=询问用户自己的身份或本局角色；X=游戏外部任务或通用问答；U=不确定。"
                "只要用户表达‘不继续玩、这局到这里、先退了、结束参与’，即使没有出现退出二字也是EXIT。"
                "‘我先撤了、后面你们继续、把我移出这局、不接着玩了’也属于EXIT。"
                "只有‘怎么退出、能退出吗、退出会怎样’这类询问才是E。"
                "‘离开驾驶舱、结束扫描、停止当前动作’属于S，不是V。"
                "‘回到档案库、返回控制室、回去观测舱’是在本局地点之间移动，"
                "属于S，不是EXIT；地点前的‘回到、返回、回去’绝不表示退出游戏。"
                "询问当前还能做什么、接下来干嘛、下一步怎么办属于S，不是X。"
                "如果邮件、工作或现实事物被明确指向当前 NPC、角色或剧情行动，则是S，不是X。"
                "只输出“代码|置信度”。"
            )
        elif phase == "lobby":
            system_prompt = (
                "只分类，不回答，不解释，不执行。当前用户没有参与正在运行的游戏。"
                "G=询问飞书剧本杀（兼容旧称飞书异界）怎么玩、整体玩法，或模板/自由创建、"
                "单人/多人、轻量/完整/丰富之间的区别；"
                "C=只询问有哪些现成模板世界；T=开始模板创建；F=开始自由创建。"
                "用户给出自己想玩的主题、作品世界、地点、角色或原创设定时必须返回F，"
                "即使没有说‘自由创建’。要按语义理解常见同音、形近和输入法错字；"
                "例如‘魔兽时间主题的单人游戏’应理解为用户自定义的‘魔兽世界’主题，返回F，"
                "不能因为句子以‘我想玩’开头就返回T。"
                "只有用户明确说模板、固定剧本、现成世界，或完全没有给出自定义主题时才返回T。"
                "开始模板时必须同时提取游玩偏好：单人输出"
                "START_TEMPLATE+SINGLE|置信度；只说多人输出"
                "START_TEMPLATE+MULTIPLAYER|置信度；明确2到6人再追加"
                "+PLAYERS_2到+PLAYERS_6。剧情规模为轻量、完整或丰富时，分别追加"
                "+SCALE_SHORT、+SCALE_STANDARD、+SCALE_LONG。各槽位与词序无关，"
                "同一句包含多个槽位时必须全部输出。没有人数和规模偏好输出"
                "START_TEMPLATE|置信度。"
                "M=模型身份；H=产品帮助；J=如何加入；E=如何退出；"
                "I=图片能力；P=数据隐私；B=普通寒暄或现实情绪表达；"
                "Z=询问用户自己的飞书身份；X=外部任务或通用问答；U=不确定。"
                "大厅阶段禁止返回当前游戏场景 S 或执行退出 V。"
                "‘这游戏怎么玩、你们这个游戏具体怎么玩’属于G。"
                "第一人称表达想玩、开始、来一个但没有给出自定义主题时属于T，不是G；"
                "其中的单人或多人是参数，不要因为出现玩法模式词就返回G。"
                "只输出“代码|置信度”。"
            )
        else:
            system_prompt = (
                "只分类，不回答，不执行命令。仅输出“代码|置信度”。"
                "必须结合最近对话理解“那具体呢、第二种呢、然后呢”等省略指代，"
                "延续上一轮正在讨论的产品或场景意图。"
                "M模型身份，G玩法总览或三层选择的区别，C现成模板世界目录，H使用帮助，J如何加入，"
                "E询问如何退出，V明确要求退出当前游戏，I图片能力，"
                "P数据隐私，T开始模板创建，F开始自由创建，S当前游戏场景，"
                "Z用户自己的身份，B普通寒暄或现实情绪表达，X外部任务或通用问答，U不确定。"
                "‘怎么退出、能退出吗’是E；‘我想退出、我不玩了、离开这个游戏’是V。"
            )
        history = "\n".join(
            f"{item.get('role', '')}[{item.get('intent', '')}]:{item.get('content', '')[:120]}"
            for item in (recent_dialog or [])
        )
        context_text = json.dumps(
            decision_context or {},
            ensure_ascii=False,
            sort_keys=True,
        )
        response = self.model.invoke(
            [
                SystemMessage(content=system_prompt),
                HumanMessage(
                    content=(
                        f"阶段={phase}\n决策上下文={context_text}\n"
                        f"最近对话={history or '无'}\n"
                        f"当前消息={user_message.strip()[:300]}"
                    )
                ),
            ]
        )
        raw_text = response.content if isinstance(response.content, str) else ""
        result = self._parse_output(raw_text, phase=phase)
        if result.intent in {"start_template", "start_free"}:
            deterministic = extract_creation_preference_slots(user_message)
            result = result.model_copy(
                update={
                    "play_mode": deterministic.play_mode or result.play_mode,
                    "player_count": (
                        deterministic.player_count
                        if deterministic.player_count not in {None, 1}
                        else result.player_count
                    ),
                    "content_scale": (
                        deterministic.content_scale or result.content_scale
                    ),
                }
            )
        return IntentResponse(
            result=result,
            usage=extract_usage(response),
        )

    @staticmethod
    def _parse_output(
        raw_text: str,
        *,
        phase: str | None = None,
    ) -> IntentResult:
        if phase == "reset_scope":
            scope_map = {
                "S": "story",
                "C": "config",
                "D": "draft",
                "G": "game",
                "A": "all_games",
                "R": "restart",
                "P": "reconfigure",
                "V": "conversation",
                "U": "unclear",
            }
            code_match = re.search(r"(?:^|[^A-Z])([SCDGAPRVU])(?:[^A-Z]|$)", raw_text.upper())
            confidence_match = re.search(
                r"(0(?:\.\d+)?|1(?:\.0+)?|\d{1,3}\s*%)",
                raw_text,
            )
            confidence = 0.0
            if confidence_match:
                value = confidence_match.group(1).replace(" ", "")
                confidence = (
                    float(value[:-1]) / 100 if value.endswith("%") else float(value)
                )
            scope = scope_map.get(code_match.group(1), "unclear") if code_match else "unclear"
            return IntentResult(
                intent="reset_request" if scope != "unclear" else "unclear",
                confidence=max(0.0, min(1.0, confidence)),
                reset_scope=scope,
            )

        label_map = {
            "M": "model_identity",
            "Z": "self_identity",
            "G": "game_modes",
            "C": "template_catalog",
            "H": "help",
            "J": "join_help",
            "E": "exit_help",
            "V": "exit_game",
            "I": "image_capability",
            "P": "privacy",
            "T": "start_template",
            "F": "start_free",
            "S": "scene",
            "B": "social_bridge",
            "X": "external",
            "Y": "confirm_pending_action",
            "N": "reject_pending_action",
            "W": "pending_action_question",
            "A": "creation_advance",
            "D": "creation_modify",
            "Q": "creation_question",
            "K": "creation_cancel",
            "O": "creation_single",
            "R": "creation_multiplayer",
            "U": "unclear",
        }
        label_match = re.search(
            r"(?:^|[^A-Z])([ZYNWBMCGHJEIPSTFXUVADQKOR])(?:[^A-Z]|$)", raw_text.upper()
        )
        confidence_match = re.search(
            r"(0(?:\.\d+)?|1(?:\.0+)?|\d{1,3}\s*%)", raw_text
        )
        confidence = 0.0
        if confidence_match:
            value = confidence_match.group(1).replace(" ", "")
            confidence = (
                float(value[:-1]) / 100 if value.endswith("%") else float(value)
            )
        lifecycle_tokens = {
            "EXIT": "exit_game",
            "RESET_STATE": "reset_state",
            "RESET_CONVERSATION": "reset_conversation",
        }
        upper_text = raw_text.upper()
        system_actions = [
            action
            for token, action in lifecycle_tokens.items()
            if re.search(rf"(?:^|[^A-Z_]){token}(?:[^A-Z_]|$)", upper_text)
        ]
        if phase == "playing" and system_actions:
            return IntentResult(
                intent=(
                    "exit_game"
                    if system_actions == ["exit_game"]
                    else "system_lifecycle"
                ),
                confidence=max(0.0, min(1.0, confidence)),
                system_actions=system_actions,
            )
        if phase == "lobby" and re.search(
            r"(?:^|[^A-Z_])START_TEMPLATE(?:[^A-Z_]|$)",
            upper_text,
        ):
            single = bool(
                re.search(r"(?:^|[^A-Z_])SINGLE(?:[^A-Z_]|$)", upper_text)
            )
            multiplayer = bool(
                re.search(
                    r"(?:^|[^A-Z_])MULTIPLAYER(?:[^A-Z_]|$)",
                    upper_text,
                )
            )
            count_match = re.search(r"PLAYERS_([2-6])", upper_text)
            scale_match = re.search(r"SCALE_(SHORT|STANDARD|LONG)", upper_text)
            return IntentResult(
                intent="start_template",
                confidence=max(0.0, min(1.0, confidence)),
                play_mode=(
                    "single"
                    if single and not multiplayer
                    else (
                        "multiplayer"
                        if multiplayer or count_match is not None
                        else None
                    )
                ),
                player_count=(
                    int(count_match.group(1)) if count_match is not None else None
                ),
                content_scale=(
                    scale_match.group(1).lower() if scale_match is not None else None
                ),
            )
        label = label_match.group(1) if label_match else "U"
        player_count_match = re.search(r"(?:^|[^A-Z])R\s*([2-6])", raw_text.upper())
        template_mode_match = (
            re.search(r"(?:^|[^A-Z])T\s*([1-6])", raw_text.upper())
            if phase == "lobby"
            else None
        )
        play_mode = None
        content_scale = None
        player_count = (
            int(player_count_match.group(1))
            if label == "R" and player_count_match
            else None
        )
        if label == "T" and template_mode_match:
            mode_token = template_mode_match.group(1)
            play_mode = "single" if mode_token == "1" else "multiplayer"
            if mode_token in {"2", "3", "4", "5", "6"}:
                player_count = int(mode_token)
        if label in {"T", "F"}:
            single = bool(
                re.search(r"(?:^|[^A-Z_])SINGLE(?:[^A-Z_]|$)", upper_text)
            )
            multiplayer = bool(
                re.search(r"(?:^|[^A-Z_])MULTIPLAYER(?:[^A-Z_]|$)", upper_text)
            )
            count_match = re.search(r"PLAYERS_([2-6])", upper_text)
            scale_match = re.search(r"SCALE_(SHORT|STANDARD|LONG)", upper_text)
            if single and not multiplayer:
                play_mode = "single"
            elif multiplayer or count_match is not None:
                play_mode = "multiplayer"
            if count_match is not None:
                player_count = int(count_match.group(1))
            if scale_match is not None:
                content_scale = scale_match.group(1).lower()
        return IntentResult(
            intent=label_map.get(label, "unclear"),
            confidence=max(0.0, min(1.0, confidence)),
            player_count=player_count,
            play_mode=play_mode,
            content_scale=content_scale,
        )
