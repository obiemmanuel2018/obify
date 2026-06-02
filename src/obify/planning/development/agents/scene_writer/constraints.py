from __future__ import annotations

from typing import Any

from obify.core.settings import PlanningSettings


def constraints(settings: PlanningSettings) -> dict[str, Any]:
    del settings
    return {
        "opening": {
            "rules": [
                "The first scene must be a concise hook that creates immediate curiosity or stakes before any channel announcement.",
                "If channel.opening.channel_announcement.enabled is true, return data.channel_announcement.voiceover as one natural sentence after the hook.",
                "The channel announcement voiceover must mention the channel name and frame what this episode is about.",
                "Do not add a channel announcement scene to data.scenes; Obify inserts it with the configured intent image.",
            ],
            "expected_channel_announcement": {
                "voiceover": "string or null",
            },
        }
    }
