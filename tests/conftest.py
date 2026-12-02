import json
from pathlib import Path

import pytest

from krillion_mcp.storage import Store


def daily():
    return {
        "date": "2026-07-16",
        "dayNumber": 1,
        "resetsAt": "2026-07-17T04:00:00Z",
        "prompts": [{"id": f"p{i}", "text": f"Synthetic prompt {i}"} for i in range(1, 8)],
    }


def completion(tier="rare", number=1):
    from datetime import date, timedelta

    from krillion_mcp.contracts import TIERS

    return {
        "kind": "daily",
        "scope": (date(2026, 7, 16) + timedelta(days=number - 1)).isoformat(),
        "game": number,
        "score": 7 * TIERS[tier],
        "tiers": [tier] * 7,
        "results": [
            {
                "promptId": f"p{i}",
                "promptText": f"Synthetic prompt {i}",
                "rawAnswer": f"raw {i}",
                "answer": f"canonical {i}",
                "displayAnswer": f"Display {i}",
                "tier": None if tier == "miss" else tier,
                "score": TIERS[tier],
            }
            for i in range(1, 8)
        ],
    }


def history(record=None, next_cursor=None):
    return json.dumps({"records": [record or completion()], "next": next_cursor}).encode()


def friends():
    return {
        "date": "2026-07-16",
        "unlocked": True,
        "profile": {"username": "synthetic_self", "invite": "SECRET_INVITE"},
        "leaderboard": [
            {
                "username": "synthetic_friend",
                "self": False,
                "rank": 1,
                "score": 420,
                "answers": [
                    {
                        "prompt": f"Synthetic prompt {i}",
                        "answer": f"Display {i}",
                        "tier": "rare",
                        "score": 60,
                    }
                    for i in range(1, 8)
                ],
            },
            {"username": "not_played", "self": False, "rank": None, "score": None},
        ],
    }


@pytest.fixture
def store(tmp_path: Path):
    return Store(tmp_path / "data" / "test.sqlite")


class MemoryVault:
    def __init__(self, saved=None):
        self.value = saved

    def get(self):
        return self.value

    def set(self, value):
        self.value = value

    def delete(self):
        self.value = None
