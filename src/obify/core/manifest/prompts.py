from __future__ import annotations

import json
from typing import get_args

from obify.core.manifest.context import ManifestContext
from obify.core.manifest.schemas import EpisodeAnalysis
from obify.core.models import KEN_BURNS_VARIANTS, MotionFit, StillFit, TransitionIn


def build_episode_analysis_system_prompt() -> str:
    return f"""You are an Obify story producer. Return only the requested JSON.

Analyze the voiceover prompt and Whisper timings into scene-level story beats.
Use Whisper for timing truth and the voiceover prompt for intent. Do not choose
exact visual asset paths in this stage.

Contract:
- Return exactly one EpisodeAnalysis object by calling the requested tool.
- Preserve every voiceover file from the Whisper summary as a scene unless the
  file has no usable narration. Copy the full voiceover path exactly as shown
  in the Whisper summary, such as `assets/voiceover/01-cold-open.mp3`. Do not
  shorten it to a bare filename and do not invent voiceover paths.
- Scene `duration_sec` must come from the Whisper header audio total.
- SentenceBeat `start_sec`, `end_sec`, and `text` must be copied from Whisper
  timing lines. Do not paraphrase sentence text.
- Use the voiceover prompt/script for intent, names, themes, and emotional arc.
- Use `visual_intent` to describe what should be seen, but do not choose exact
  image/video asset paths here.
- Use concise, stable scene IDs. If the source already implies IDs, keep them.
- `transition_hint`, when present, must be one of: {_enum(get_args(TransitionIn))}.
- If information is missing, stay literal and mark uncertainty in summary or
  emotional_beat instead of inventing details."""


def build_episode_analysis_user_message(context: ManifestContext) -> str:
    return "\n\n".join([
        _briefing_section(context),
        _prompt_section("Voiceover prompt", context.voiceover_prompt),
        f"Whisper timing summary:\n{context.whisper_summary_text()}",
        "Return an EpisodeAnalysis object.",
    ])


def build_shot_plan_system_prompt(*, min_fit_score: float = 0.8) -> str:
    return f"""You are an Obify visual editor. Return only the requested JSON.

Choose exact visual assets for each scene. Every shot must map to the sentence
window it illustrates. Use only paths from the asset inventory.

Contract:
- Return exactly one ShotPlan object by calling the requested tool.
- Every scene from EpisodeAnalysis must appear exactly once in the ShotPlan.
- Use only visual assets: stills, motion, shared_stills, or shared_motion
  paths. Never choose voiceover or music paths as shots.
- Copy `asset_path` exactly from the Asset inventory.
- Episode-local visual paths usually look like `assets/stills/<filename>.png`
  or `assets/motion/<filename>.mp4`.
- Shared channel visual paths usually look like
  `../../assets/stills/<filename>.png` or
  `../../assets/motion/<filename>.mp4`.
- Do not choose paths that are not listed in the Asset inventory, and do not
  shorten paths to bare filenames.
- Prefer using strong episode-local visual assets listed under `stills` and
  `motion`, but do not force weak or irrelevant assets into the timeline.
  Shared channel assets under `shared_stills` and `shared_motion` are optional
  and should be used only when they fit the scene.
- Every PlannedShot window must stay inside its scene duration.
- Order shots by narration order. The first narrated idea should appear before
  later narrated ideas.
- Prefer one shot per sentence beat. Merge very short beats when needed; split
  long beats only when the asset change is meaningful.
- Reuse an asset only when it reinforces continuity or a deliberate motif.
- Each shot must include a clear `reason` explaining the sentence or beat it
  illustrates.
- Use `fit_score` as confidence from 0.0 to 1.0. Use lower scores when the
  asset is symbolic rather than literal.
- Target `fit_score >= {min_fit_score:.2f}` for each shot. If no available
  asset reaches that threshold, choose the best available asset and explain the
  compromise clearly in `reason`.
- For still assets, `ken_burns_hint` must be one of the allowed values.
- For still assets, `still_fit` must be `cover` or `contain`.
- For motion assets, `motion_fit` must be `loop`, `trim`, or `stretch`.

Allowed ken_burns_hint values:
{_enum(KEN_BURNS_VARIANTS)}

Allowed still_fit values:
{_enum(get_args(StillFit))}

Allowed motion_fit values:
{_enum(get_args(MotionFit))}"""


def build_shot_plan_user_message(
    context: ManifestContext,
    analysis: EpisodeAnalysis,
) -> str:
    return "\n\n".join([
        _briefing_section(context),
        f"Episode analysis JSON:\n```json\n{analysis.model_dump_json(indent=2)}\n```",
        f"Asset inventory:\n{context.asset_inventory_text()}",
        "Return a ShotPlan object.",
    ])


def build_music_plan_system_prompt() -> str:
    return """You are an Obify music editor. Return only the requested JSON.

Choose music cues that support the emotional arc without fighting narration.
Use only paths from the music asset inventory.

Contract:
- Return exactly one MusicPlan object by calling the requested tool.
- Music is optional. If no cue improves the narration, return an empty cues
  list.
- Use only music asset paths. Never use still, motion, brand, or voiceover paths.
- Copy `path` exactly from the Music assets list, usually
  `assets/music/<filename>` for episode-local music or
  `../../assets/music/<filename>` for channel-shared music. Do not shorten paths
  to bare filenames.
- Keep narration intelligible. Typical volume_db should be between -12 and
  -18 under voiceover unless the music is intentionally very subtle.
- Prefer one bed with `extend_to: end` and `loop: true` when it should support
  the whole story.
- When using a final/outro cue, make it the last chronological cue and plan it
  to end just before the final visual shot begins, leaving the last shot clean
  for closing narration or silence.
- Use `duration_sec` only when a cue should play for a specific window.
- Use `loop_count` only when finite looping is intentional; otherwise leave it
  unset.
- Fades must fit inside the playback window. Avoid long fades on short cues.
- Include `reason` for every cue, describing the emotional purpose.
- `align` must be `start` or `end`; `extend_to` must be `duration` or `end`."""


def build_music_plan_user_message(
    context: ManifestContext,
    analysis: EpisodeAnalysis,
) -> str:
    music_assets = [
        asset for asset in context.assets
        if asset.kind in {"music", "shared_music"}
    ]
    asset_lines = [
        f"- {asset.path}" + (f" - {asset.description}" if asset.description else "")
        for asset in music_assets
    ]
    inventory = "\n".join(asset_lines) if asset_lines else "(no music assets found)"
    return "\n\n".join([
        _briefing_section(context),
        _prompt_section("Music prompt", context.music_prompt),
        f"Episode analysis JSON:\n```json\n{analysis.model_dump_json(indent=2)}\n```",
        f"Total voiceover duration: {context.total_voiceover_duration_sec:.2f}s",
        f"Music assets:\n{inventory}",
        "Return a MusicPlan object.",
    ])


def _briefing_section(context: ManifestContext) -> str:
    return _prompt_section("Channel briefing", context.channel_briefing)


def _prompt_section(label: str, text: str | None) -> str:
    if not text:
        return f"{label}:\n(missing)"
    return f"{label}:\n```markdown\n{text}\n```"


def _enum(values) -> str:
    return ", ".join(f"`{value}`" for value in values)


def context_debug_json(context: ManifestContext) -> str:
    payload = {
        "video_dir": str(context.video_dir),
        "channel_briefing": context.channel_briefing,
        "voiceover_prompt": context.voiceover_prompt,
        "music_prompt": context.music_prompt,
        "assets": [asset.__dict__ for asset in context.assets],
        "voiceovers": [
            {
                "path": voiceover.path,
                "duration_sec": voiceover.duration_sec,
                "sentences": [sentence.__dict__ for sentence in voiceover.sentences],
            }
            for voiceover in context.voiceovers
        ],
        "channel_defaults": context.channel_defaults,
    }
    return json.dumps(payload, indent=2, sort_keys=True)
