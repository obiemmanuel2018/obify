from __future__ import annotations

from obify.domain import ScenePlan

SFX_PROMPT_MAX_CHARS = 450


def default_music_prompt(*, title: str, tone: str | None) -> str:
    parts = [
        f"subtle background score for {title}", "cinematic documentary", "slow evolving bed",
        "instrumental only", "no vocals", "no singing", "no lyrics", "no spoken words",
        "support narration", "do not overpower voiceover",
    ]
    if tone:
        parts.append(tone)
    return ", ".join(parts)


def default_ambience_prompt(scene: ScenePlan | None) -> str:
    if scene is None:
        return "subtle neutral room tone, low-volume texture, support voiceover"
    return ", ".join((
        f"subtle ambience for scene: {scene.title}",
        f"narration context: {scene.narration}", "natural low-volume texture", "support voiceover",
    ))


def default_sfx_prompt(scene: ScenePlan | None) -> str:
    if scene is None:
        return "subtle soft transition accent, cinematic documentary, do not overpower narration"
    return ", ".join((
        f"subtle sound accent for scene: {scene.title}", "short cinematic texture", "support voiceover",
    ))


def instrumental_music_prompt(prompt: str) -> str:
    policy = "Instrumental score only. No vocals, no singing, no lyrics, no spoken words, no choir, no humming."
    lower = prompt.lower()
    if "instrumental score only" in lower and "no vocals" in lower and "no lyrics" in lower:
        return prompt
    return f"{prompt.strip()}. {policy}"


def fit_provider_text(value: str, *, max_chars: int = SFX_PROMPT_MAX_CHARS) -> str:
    text = " ".join(value.split()).strip()
    if len(text) <= max_chars:
        return text
    suffix = "..."
    return text[: max_chars - len(suffix)].rstrip(" ,.;:-") + suffix
