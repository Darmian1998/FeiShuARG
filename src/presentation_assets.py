from __future__ import annotations


FREE_WORLD_PRESET_ID = "free_world"


PRESET_PRESENTATIONS: dict[str, dict[str, str]] = {
    "echo_ship": {
        "scene_id": "bridge",
        "scene_name": "驾驶舱",
        "opening_speaker_id": "echo_system",
        "broadcast_speaker_id": "future_signal",
        "image_asset": "echo_ship",
    },
    "fog_harbor_radio": {
        "scene_id": "broadcast_booth",
        "scene_name": "午夜播音间",
        "opening_speaker_id": "fog_station",
        "broadcast_speaker_id": "midnight_caller",
        "image_asset": "fog_harbor_radio",
    },
    "deep_sea_archive": {
        "scene_id": "archive_control",
        "scene_name": "深海档案控制室",
        "opening_speaker_id": "abyss_archive",
        "broadcast_speaker_id": "drowned_signal",
        "image_asset": "deep_sea_archive",
    },
    "time_museum": {
        "scene_id": "chronology_hall",
        "scene_name": "时间陈列大厅",
        "opening_speaker_id": "museum_clock",
        "broadcast_speaker_id": "museum_clock",
        "image_asset": "time_museum",
    },
    "snow_cable_car": {
        "scene_id": "cable_control",
        "scene_name": "缆车控制室",
        "opening_speaker_id": "cable_station",
        "broadcast_speaker_id": "summit_signal",
        "image_asset": "snow_cable_car",
    },
    FREE_WORLD_PRESET_ID: {
        "scene_id": "world_threshold",
        "scene_name": "世界交界处",
        "opening_speaker_id": "world_guide",
        "broadcast_speaker_id": "anomaly_signal",
        "image_asset": "free_world",
    },
}


SCENE_IMAGE_ASSETS = {
    "echo_ship": "assets/images/echo-ship-cockpit-v1.png",
    "fog_harbor_radio": "assets/images/fog-harbor-radio-v1.png",
    "deep_sea_archive": "assets/images/deep-sea-archive-v1.png",
    "time_museum": "assets/images/time-museum-v1.png",
    "snow_cable_car": "assets/images/snow-cable-car-v1.png",
    "free_world": "assets/images/free-world-threshold-v1.png",
}


CLUE_IMAGE_ASSETS = {
    "echo_ship": "echo-future-log-v1.png",
    "fog_harbor_radio": "fog-midnight-call-v1.png",
    "deep_sea_archive": "deep-city-blueprint-v1.png",
    "time_museum": "time-closing-record-v1.png",
    "snow_cable_car": "snow-passenger-record-v1.png",
    FREE_WORLD_PRESET_ID: "free-world-anomaly-v1.png",
}


PRESET_SCENES: dict[str, list[dict[str, str]]] = {
    "echo_ship": [
        {
            "id": "bridge",
            "name": "驾驶舱",
            "visual_brief": "受损驾驶舱面向断裂星轨，蓝色导航投影和琥珀应急灯照亮空座椅。",
            "image_path": "assets/images/echo-ship-cockpit-v1.png",
        },
        {
            "id": "reactor_gallery",
            "name": "反应堆维护廊",
            "visual_brief": "狭长维护廊环绕密封反应堆，冷蓝能量柱与湿润金属栈道延伸进黑暗。",
            "image_path": "assets/images/echo-ship-reactor-gallery-v1.png",
        },
        {
            "id": "navigation_observatory",
            "name": "导航观测舱",
            "visual_brief": "圆形观测舱面对分裂星路，两条发光航线映在空置导航台上。",
            "image_path": "assets/images/echo-ship-navigation-observatory-v1.png",
        },
    ],
    "fog_harbor_radio": [
        {
            "id": "broadcast_booth",
            "name": "午夜播音间",
            "visual_brief": "雨夜播音间俯瞰雾港，模拟调音台与波形屏在深青阴影中发出暖光。",
            "image_path": "assets/images/fog-harbor-radio-v1.png",
        },
        {
            "id": "tape_archive",
            "name": "磁带档案室",
            "visual_brief": "地下档案室排列着成墙磁带和旧播放机，雨水映在地面，唯一设备仍亮着。",
            "image_path": "assets/images/fog-harbor-tape-archive-v1.png",
        },
        {
            "id": "rooftop_antenna",
            "name": "屋顶天线平台",
            "visual_brief": "湿冷屋顶布满天线与拉索，海雾吞没港口，远处灯塔和异常脉冲同时闪烁。",
            "image_path": "assets/images/fog-harbor-rooftop-antenna-v1.png",
        },
    ],
    "deep_sea_archive": [
        {
            "id": "archive_control",
            "name": "深海档案控制室",
            "visual_brief": "冷蓝控制室隔窗俯瞰发光海底城，档案柜和扫描台仍在低功率运行。",
            "image_path": "assets/images/deep-sea-archive-v1.png",
        },
        {
            "id": "memory_vault",
            "name": "记忆档案库",
            "visual_brief": "密封库房排列透明记忆圆筒和深色档案箱，一处发光空位显示记录被取走。",
            "image_path": "assets/images/deep-sea-memory-vault-v1.png",
        },
        {
            "id": "abyss_observation",
            "name": "深渊观测廊",
            "visual_brief": "弧形观测廊面向沉睡海底城，远处信标依次亮起，湿润金属地面映出青光。",
            "image_path": "assets/images/deep-sea-abyss-observation-v1.png",
        },
    ],
    "time_museum": [
        {
            "id": "chronology_hall",
            "name": "时间陈列大厅",
            "visual_brief": "午夜蓝大厅悬挂无数时钟，中央怀表展柜散发黄铜金光，拱门通往不同时代。",
            "image_path": "assets/images/time-museum-v1.png",
        },
        {
            "id": "restoration_workshop",
            "name": "钟表修复室",
            "visual_brief": "深色木质工作台铺满黄铜齿轮和拆开的怀表，玻璃罩中未完成机芯持续发光。",
            "image_path": "assets/images/time-museum-restoration-workshop-v1.png",
        },
        {
            "id": "future_gallery",
            "name": "未开放展厅",
            "visual_brief": "空展柜沿长廊排列，密封黄铜门和拱窗通向不同城市，一座空展台提前投下影子。",
            "image_path": "assets/images/time-museum-future-gallery-v1.png",
        },
    ],
    "snow_cable_car": [
        {
            "id": "cable_control",
            "name": "缆车控制室",
            "visual_brief": "冷月照亮结霜控制室和停在半空的缆车，红色警示灯映在黑色设备表面。",
            "image_path": "assets/images/snow-cable-car-v1.png",
        },
        {
            "id": "suspended_cabin",
            "name": "悬停车厢",
            "visual_brief": "空车厢悬在雪谷上方，结霜车窗透出月光，暖色应急灯照亮无人长椅。",
            "image_path": "assets/images/snow-cable-suspended-cabin-v1.png",
        },
        {
            "id": "summit_station",
            "name": "封闭山顶站",
            "visual_brief": "积雪覆盖的山顶站台空无一人，索道机械沉默，红色信标在低云中闪烁。",
            "image_path": "assets/images/snow-cable-summit-station-v1.png",
        },
    ],
}


LOCATION_SCENE_IMAGE_ASSETS = {
    preset_id: {scene["id"]: scene["image_path"] for scene in scenes}
    for preset_id, scenes in PRESET_SCENES.items()
}
