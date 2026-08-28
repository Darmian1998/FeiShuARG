from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


class NpcAccessError(ValueError):
    pass


@dataclass(frozen=True)
class VoiceProfile:
    voice_key: Literal[
        "female_bright",
        "female_calm",
        "male_warm",
        "male_deep",
    ]
    gender: Literal["female", "male"]
    style: str

    def __post_init__(self) -> None:
        expected = {
            "female_bright": "female",
            "female_calm": "female",
            "male_warm": "male",
            "male_deep": "male",
        }[self.voice_key]
        if self.gender != expected:
            raise ValueError(f"声音类型 {self.voice_key} 与角色声音性别不一致")


@dataclass(frozen=True)
class NpcProfile:
    id: str
    name: str
    emoji: str
    card_template: str
    speaker_kind: str
    entrance_cue: str
    voice: VoiceProfile
    allowed_scenes: frozenset[str]
    allowed_visibility: frozenset[str]
    knowledge_tags: frozenset[str]

    @property
    def display_name(self) -> str:
        return f"{self.emoji} {self.name}"


NPC_PROFILES: dict[str, NpcProfile] = {
    "echo_system": NpcProfile(
        id="echo_system",
        name="ECHO 舰载系统",
        emoji="🤖",
        card_template="blue",
        speaker_kind="舰载系统播报",
        entrance_cue="舰桥扬声器先响起一声短促的校验音。",
        voice=VoiceProfile("female_calm", "female", "平静 干练"),
        allowed_scenes=frozenset(
            {"main", "bridge", "reactor_gallery", "navigation_observatory"}
        ),
        allowed_visibility=frozenset({"public", "private"}),
        knowledge_tags=frozenset({"public_state", "ship_status", "public_clues"}),
    ),
    "future_signal": NpcProfile(
        id="future_signal",
        name="七分钟后的导航员",
        emoji="📡",
        card_template="purple",
        speaker_kind="异常航行信号",
        entrance_cue="通讯频道被一阵失真的电流声强行占用，随后传来与你相似的声音。",
        voice=VoiceProfile("male_deep", "male", "深沉 磁性"),
        allowed_scenes=frozenset(
            {"main", "bridge", "reactor_gallery", "navigation_observatory"}
        ),
        allowed_visibility=frozenset({"public", "private"}),
        knowledge_tags=frozenset({"future_log", "public_state"}),
    ),
    "captain_lin": NpcProfile(
        id="captain_lin",
        name="林默舰长",
        emoji="🧑‍🚀",
        card_template="orange",
        speaker_kind="飞船舰长",
        entrance_cue="头盔通讯里先传来一口压低的呼吸。",
        voice=VoiceProfile("male_deep", "male", "严肃 深沉"),
        allowed_scenes=frozenset(
            {"bridge", "reactor_gallery", "navigation_observatory"}
        ),
        allowed_visibility=frozenset({"private"}),
        knowledge_tags=frozenset({"captain_memory", "route_secret"}),
    ),
    "fog_station": NpcProfile(
        id="fog_station",
        name="雾港电台值班系统",
        emoji="🎙️",
        card_template="indigo",
        speaker_kind="电台值班系统",
        entrance_cue="调音台上的值班指示灯依次亮起。",
        voice=VoiceProfile("female_calm", "female", "平静 干练"),
        allowed_scenes=frozenset(
            {"main", "broadcast_booth", "tape_archive", "rooftop_antenna"}
        ),
        allowed_visibility=frozenset({"public", "private"}),
        knowledge_tags=frozenset({"public_state", "public_clues"}),
    ),
    "midnight_caller": NpcProfile(
        id="midnight_caller",
        name="明晚的夜班主持人",
        emoji="☎️",
        card_template="purple",
        speaker_kind="二十四小时后的主持人",
        entrance_cue="那盏早已断线的电话指示灯忽然闪烁，听筒里传来雨声。",
        voice=VoiceProfile("female_bright", "female", "紧张 空灵"),
        allowed_scenes=frozenset(
            {"main", "broadcast_booth", "tape_archive", "rooftop_antenna"}
        ),
        allowed_visibility=frozenset({"public", "private"}),
        knowledge_tags=frozenset({"public_state", "public_clues"}),
    ),
    "abyss_archive": NpcProfile(
        id="abyss_archive",
        name="深海档案管理系统",
        emoji="🌊",
        card_template="turquoise",
        speaker_kind="档案管理系统",
        entrance_cue="档案柜深处传来低沉的解锁声，控制台随后自行亮起。",
        voice=VoiceProfile("male_deep", "male", "深沉 冷漠"),
        allowed_scenes=frozenset(
            {"main", "archive_control", "memory_vault", "abyss_observation"}
        ),
        allowed_visibility=frozenset({"public", "private"}),
        knowledge_tags=frozenset({"public_state", "public_clues"}),
    ),
    "drowned_signal": NpcProfile(
        id="drowned_signal",
        name="海底城维护信标",
        emoji="🔹",
        card_template="blue",
        speaker_kind="失联城市信号",
        entrance_cue="一阵低频脉冲穿过舱壁，研究站把它还原成了声音。",
        voice=VoiceProfile("male_warm", "male", "疲惫 空灵"),
        allowed_scenes=frozenset(
            {"main", "archive_control", "memory_vault", "abyss_observation"}
        ),
        allowed_visibility=frozenset({"public", "private"}),
        knowledge_tags=frozenset({"public_state", "public_clues"}),
    ),
    "museum_clock": NpcProfile(
        id="museum_clock",
        name="时间博物馆闭馆系统",
        emoji="🕰️",
        card_template="yellow",
        speaker_kind="博物馆闭馆系统",
        entrance_cue="大厅里所有停摆的钟同时敲响了一下。",
        voice=VoiceProfile("female_calm", "female", "平静 冷漠"),
        allowed_scenes=frozenset(
            {"main", "chronology_hall", "restoration_workshop", "future_gallery"}
        ),
        allowed_visibility=frozenset({"public", "private"}),
        knowledge_tags=frozenset({"public_state", "public_clues"}),
    ),
    "cable_station": NpcProfile(
        id="cable_station",
        name="雪山缆车控制系统",
        emoji="🚠",
        card_template="blue",
        speaker_kind="缆车控制系统",
        entrance_cue="结霜的控制台发出一声旧式到站提示。",
        voice=VoiceProfile("female_calm", "female", "平静 干练"),
        allowed_scenes=frozenset(
            {"main", "cable_control", "suspended_cabin", "summit_station"}
        ),
        allowed_visibility=frozenset({"public", "private"}),
        knowledge_tags=frozenset({"public_state", "public_clues"}),
    ),
    "summit_signal": NpcProfile(
        id="summit_signal",
        name="山顶站·旧线路广播",
        emoji="🏔️",
        card_template="red",
        speaker_kind="山顶站求救信号",
        entrance_cue="停运十年的山顶站广播器亮起红灯。电流声后，先传来五个陌生人的呼吸，最后响起一个与你相同的声音。",
        voice=VoiceProfile("male_deep", "male", "紧张 深沉"),
        allowed_scenes=frozenset(
            {"main", "cable_control", "suspended_cabin", "summit_station"}
        ),
        allowed_visibility=frozenset({"public", "private"}),
        knowledge_tags=frozenset({"public_state", "public_clues"}),
    ),
    "world_guide": NpcProfile(
        id="world_guide",
        name="世界引路人",
        emoji="🌀",
        card_template="indigo",
        speaker_kind="世界状态引导",
        entrance_cue="周围的环境声忽然退远，只剩一个声音留在近处。",
        voice=VoiceProfile("female_calm", "female", "平静 神秘"),
        allowed_scenes=frozenset({"world_threshold"}),
        allowed_visibility=frozenset({"public", "private"}),
        knowledge_tags=frozenset({"public_state", "public_clues"}),
    ),
    "anomaly_signal": NpcProfile(
        id="anomaly_signal",
        name="异常回声",
        emoji="◈",
        card_template="purple",
        speaker_kind="世界异常信号",
        entrance_cue="无法定位来源的回声贴着空间边缘传来。",
        voice=VoiceProfile("male_deep", "male", "克制 空灵"),
        allowed_scenes=frozenset({"world_threshold"}),
        allowed_visibility=frozenset({"public", "private"}),
        knowledge_tags=frozenset({"public_state", "public_clues"}),
    ),
}


# Authored reactions keep fixed-template NPCs present in the deterministic game
# loop.  They are selected only after the corresponding Runtime event commits.
NPC_EVENT_BEATS: dict[str, dict[str, dict[str, str]]] = {
    "echo_ship": {
        "clue_unlocked:C01": {
            "speaker": "opening",
            "text": "日志签名没有伪造痕迹。导航员，它确实由你的生物密钥在七分钟后写成。",
        },
        "clue_unlocked:C04": {
            "speaker": "opening",
            "text": "生命维持系统没有故障。第二组呼吸来自舰长席，只是它比我们先活到了七分钟后。",
        },
        "clue_unlocked:C05": {
            "speaker": "broadcast",
            "text": "舰长划掉的不是一条航线，而是一次让两艘回声号重新重合的机会。",
        },
        "clue_unlocked:C02": {
            "speaker": "opening",
            "text": "反应堆没有故障。它正在为一段尚未发生的跃迁持续供能。",
        },
        "clue_unlocked:C03": {
            "speaker": "broadcast",
            "text": "两条星路都存在。真正不同的，是哪一艘回声号会先抵达终点。",
        },
        "clue_revealed:C01": {
            "speaker": "broadcast",
            "text": "你终于让所有人看见了那份日志。现在，七分钟后的我们也会听见。",
        },
        "timed_event_fired": {
            "speaker": "broadcast",
            "text": "别让反应堆完成那次跃迁。两个版本已经占据同一坐标，下一次启动只能留下一个。",
        },
    },
    "fog_harbor_radio": {
        "clue_unlocked:C01": {
            "speaker": "opening",
            "text": "转写没有经过外部线路。那通电话像是从电台自己的明天倒灌进来的。",
        },
        "clue_unlocked:C04": {
            "speaker": "opening",
            "text": "第二监听灯早在你开口前就录到了你的声音。今晚的节目可能已经播过一次。",
        },
        "clue_unlocked:C05": {
            "speaker": "broadcast",
            "text": "失踪名单不是预测。港务局把你的广播当成了案件生效的时间戳。",
        },
        "clue_unlocked:C02": {
            "speaker": "opening",
            "text": "备份机没有故障。那段标记为明晚的节目，确实使用了你的声纹。",
        },
        "clue_unlocked:C03": {
            "speaker": "broadcast",
            "text": "别只盯着来电号码。屋顶天线正在把明晚的声音送回今晚。",
        },
        "clue_revealed:C01": {
            "speaker": "broadcast",
            "text": "既然所有人都听见了，就请记住那个港口仓库编号。明晚会有人需要它。",
        },
        "timed_event_fired": {
            "speaker": "broadcast",
            "text": "我这边也在播放你此刻的节目。你接下来公开的每个字，都会成为我明夜打回这通电话的原因。",
        },
    },
    "deep_sea_archive": {
        "clue_unlocked:C01": {
            "speaker": "opening",
            "text": "建造签名属于你，但记录年代早于你的出生。档案没有损坏，它只是记得另一位你。",
        },
        "clue_unlocked:C04": {
            "speaker": "opening",
            "text": "没有人进入研究站。是观察窗的维护膜按城市保存的生物模板复现了这枚手印，而模板与你完全一致。",
        },
        "clue_unlocked:C05": {
            "speaker": "broadcast",
            "text": "研究站识别的不是你的姓名，而是一套已经使用了数十年的维护员模板。",
        },
        "clue_unlocked:C02": {
            "speaker": "opening",
            "text": "缺失的圆筒不是被盗走的。系统记录显示，是你亲手申请了取出权限。",
        },
        "clue_unlocked:C03": {
            "speaker": "broadcast",
            "text": "城市信标正在模仿你的生命节律。它等的不是救援，而是维护员归位。",
        },
        "clue_revealed:C01": {
            "speaker": "broadcast",
            "text": "这份建造记录终于重新出现了。海底城一直记得是谁关闭了它。",
        },
        "timed_event_fired": {
            "speaker": "broadcast",
            "text": "我们寻找的不是某一个名字，而是仍愿意替这座城市保管记忆的人。现在，选择属于你。",
        },
    },
    "time_museum": {
        "clue_unlocked:C01": {
            "speaker": "opening",
            "text": "这不是从未来送回的文件，而是中央校准器生成的零点历史预演。异常之处在于：你还没有确认，它却已经绑定了你的签名。",
        },
        "clue_unlocked:C04": {
            "speaker": "opening",
            "text": "第二道影子没有登记在馆藏里。它每次都比你更早看向未开放展厅。",
        },
        "clue_unlocked:C05": {
            "speaker": "broadcast",
            "text": "馆长本人十八年前已经离任。仍在批准重置的，是把你的签字当作启动条件的自动授权程序。",
        },
        "clue_unlocked:C02": {
            "speaker": "opening",
            "text": "这些齿轮被修复过很多次。五套工具痕迹分别对应五次被系统覆盖的校准结果。",
        },
        "clue_unlocked:C03": {
            "speaker": "broadcast",
            "text": "访客册上的签名还没有写下，可他们留下的影子已经进入展厅。",
        },
        "clue_revealed:C01": {
            "speaker": "broadcast",
            "text": "预演记录提交后，系统生成的零点结果发生改写。你的调查已经改变了本次校准会保留的历史。",
        },
        "timed_event_fired": {
            "speaker": "broadcast",
            "text": "五扇门都是可能成立的历史，但自动授权程序只会保留它最熟悉的那一版。别让它替你选择。",
        },
    },
    "snow_cable_car": {
        "clue_unlocked:C01": {
            "speaker": "opening",
            "text": "载重传感器没有失灵。前五条记录停在十年前，第六条属于十七分钟后的你。",
        },
        "clue_unlocked:C04": {
            "speaker": "opening",
            "text": "前五处热痕和旧乘客的体型一致。第六处站在车门控制杆旁，姿态和你完全相同。",
        },
        "clue_unlocked:C05": {
            "speaker": "broadcast",
            "text": "附页不是十年前留下的。它会在十七分钟后生效，签名来自完成选择后的你。",
        },
        "clue_unlocked:C02": {
            "speaker": "opening",
            "text": "五张车票都来自停运之夜。霜层上的第六个工号还没在今晚写下，却已经出现在车厢里。",
        },
        "clue_unlocked:C03": {
            "speaker": "broadcast",
            "text": "呼叫里的六个声音从未减少：五名旧乘客，加上一个周期后读出启动校验码的你。",
        },
        "clue_revealed:C01": {
            "speaker": "broadcast",
            "text": "六条记录接进来了。五个名字属于我们，第六条写的是你；下一次重叠请别让车再次错过站台。",
        },
        "timed_event_fired": {
            "speaker": "broadcast",
            "text": "站台已经和今晚重叠。我们五个人都在，而你的声音正在广播里倒数下一次十七分钟。",
        },
    },
}


def npc_delivery_from_card(card: dict) -> tuple[NpcProfile, str] | None:
    """Recover authored voice metadata from a rendered NPC card."""
    title = str(
        ((card.get("header") or {}).get("title") or {}).get("content") or ""
    )
    profile = next(
        (item for item in NPC_PROFILES.values() if item.display_name == title),
        None,
    )
    if profile is None:
        return None
    dialogue = next(
        (
            str(element.get("content") or "").strip()
            for element in card.get("elements") or []
            if element.get("tag") == "markdown"
            and str(element.get("content") or "").strip()
        ),
        "",
    )
    return (profile, dialogue) if dialogue else None


def resolve_npc(
    speaker_id: str,
    *,
    scene_id: str,
    visibility: str,
    available_knowledge: set[str],
) -> NpcProfile:
    profile = NPC_PROFILES.get(speaker_id)
    if profile is None:
        raise NpcAccessError(f"未知 NPC：{speaker_id}")
    if scene_id not in profile.allowed_scenes:
        raise NpcAccessError(f"NPC {speaker_id} 不能出现在场景 {scene_id}")
    if visibility not in profile.allowed_visibility:
        raise NpcAccessError(f"NPC {speaker_id} 不允许发送 {visibility} 消息")
    if not available_knowledge <= profile.knowledge_tags:
        forbidden = sorted(available_knowledge - profile.knowledge_tags)
        raise NpcAccessError(f"NPC {speaker_id} 不知道这些信息：{forbidden}")
    return profile
