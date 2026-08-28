from __future__ import annotations


SINGLE_PLAYER_COUNT = 1
MULTIPLAYER_MIN_PLAYERS = 2
MULTIPLAYER_MAX_PLAYERS = 6
MULTIPLAYER_MIN_COMPANIONS = MULTIPLAYER_MIN_PLAYERS - 1
MULTIPLAYER_MAX_COMPANIONS = MULTIPLAYER_MAX_PLAYERS - 1

CHINESE_PLAYER_COUNTS = {
    "二": 2,
    "两": 2,
    "俩": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
}
MULTIPLAYER_COUNT_TOKEN_PATTERN = r"[2-6二两俩三四五六]"
MULTIPLAYER_DIGIT_PATTERN = r"[2-6]"


def is_supported_multiplayer_count(player_count: int) -> bool:
    return MULTIPLAYER_MIN_PLAYERS <= int(player_count) <= MULTIPLAYER_MAX_PLAYERS
