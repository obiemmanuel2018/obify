from __future__ import annotations

import yaml

from obify.planning.development.models import DevelopedScript


def render_developed_script(script: DevelopedScript) -> str:
    lines: list[str] = []
    frontmatter = dict(script.frontmatter)
    if script.music_arcs:
        frontmatter["music_arcs"] = [
            {
                "id": arc.id,
                "prompt": arc.prompt,
                "start_scene_id": arc.start_scene_id,
                "end_scene_id": arc.end_scene_id,
                "purpose": arc.purpose,
                "duck_under_voiceover": arc.duck_under_voiceover,
                **({"mix": _mix_payload(arc.mix)} if arc.mix else {}),
            }
            for arc in script.music_arcs
        ]
    if script.sfx_cues:
        frontmatter["sfx_cues"] = [
            {
                "id": cue.id,
                "prompt": cue.prompt,
                "start_clip_id": cue.start_clip_id,
                **({"end_clip_id": cue.end_clip_id} if cue.end_clip_id else {}),
                **({"mix": _mix_payload(cue.mix)} if cue.mix else {}),
            }
            for cue in script.sfx_cues
        ]
    if script.ambience_cues:
        frontmatter["ambience_cues"] = [
            {
                "id": cue.id,
                "prompt": cue.prompt,
                "start_scene_id": cue.start_scene_id,
                **({"end_scene_id": cue.end_scene_id} if cue.end_scene_id else {}),
                "starts_before_scene_sec": cue.starts_before_scene_sec,
                "ends_after_scene_sec": cue.ends_after_scene_sec,
                **({"mix": _mix_payload(cue.mix)} if cue.mix else {}),
            }
            for cue in script.ambience_cues
        ]
    if frontmatter:
        lines.append("---")
        lines.extend(
            yaml.safe_dump(frontmatter, sort_keys=False, allow_unicode=True).strip().splitlines()
        )
        lines.append("---")
    lines.append("")
    lines.append(f"# {script.title}")
    for index, scene in enumerate(script.scenes, start=1):
        lines.append("")
        lines.append(f"## Scene {index:02d}: {scene.title}")
        if scene.duration:
            lines.append(f"Duration: {scene.duration}")
            lines.append("")
        if scene.characters:
            lines.append("Characters:")
            lines.append(", ".join(scene.characters))
            lines.append("")
        if scene.voiceover:
            lines.append("Voiceover:")
            lines.append(scene.voiceover.strip())
        if scene.voiceover and scene.voiceover_tts:
            lines.append("")
            lines.append("Voiceover TTS:")
            lines.append(scene.voiceover_tts.strip())
        if scene.voiceover and scene.voiceover_direction:
            lines.append("")
            lines.append("Voiceover Direction:")
            lines.append(scene.voiceover_direction.strip())
        lines.append("")
        if scene.visual_clips:
            lines.append("Visual Clips:")
            clip_payload = [
                {
                    **({"id": clip.id} if clip.id else {}),
                    "type": clip.type,
                    "prompt": clip.prompt,
                    **({"motion": clip.motion} if clip.motion else {}),
                    **({"duration": clip.duration} if clip.duration else {}),
                    **({"anchor": clip.anchor} if clip.anchor else {}),
                    **({"ken_burns": clip.ken_burns} if clip.ken_burns else {}),
                    **({"fit": clip.fit} if clip.fit else {}),
                    **({"shot_type": clip.shot_type} if clip.shot_type else {}),
                    **({"edit": clip.edit} if clip.edit else {}),
                    **({"camera": clip.camera} if clip.camera else {}),
                    **({"grade": clip.grade} if clip.grade else {}),
                    **({"priority": clip.priority} if clip.priority else {}),
                    **({"media_preference": clip.media_preference} if clip.media_preference else {}),
                    **({"ideal_media_type": clip.ideal_media_type} if clip.ideal_media_type else {}),
                    **({"selection_reason": clip.selection_reason} if clip.selection_reason else {}),
                    **({"fallback_media_type": clip.fallback_media_type} if clip.fallback_media_type else {}),
                    **({"cost_priority": clip.cost_priority} if clip.cost_priority else {}),
                    **({"source_path": clip.source_path} if clip.source_path else {}),
                    **({"media_candidate_id": clip.media_candidate_id} if clip.media_candidate_id else {}),
                    **({"media_source_id": clip.media_source_id} if clip.media_source_id else {}),
                    **({"media_usage": clip.media_usage} if clip.media_usage else {}),
                    **({"media_attribution": clip.media_attribution} if clip.media_attribution else {}),
                }
                for clip in scene.visual_clips
            ]
            clip_lines = yaml.safe_dump(
                clip_payload,
                sort_keys=False,
                allow_unicode=True,
            ).strip().splitlines()
            lines.extend(f"  {line}" if line else "" for line in clip_lines)
        elif scene.visual:
            lines.append("Visual:")
            lines.append(scene.visual.strip())
        if scene.visual_ken_burns:
            lines.append("")
            lines.append("Ken Burns:")
            lines.append(scene.visual_ken_burns.strip())
        if scene.visual_fit:
            lines.append("")
            lines.append("Fit:")
            lines.append(scene.visual_fit.strip())
        if scene.transition_in:
            lines.append("")
            lines.append("Transition In:")
            lines.append(scene.transition_in.strip())
        if scene.motion:
            lines.append("")
            lines.append("Motion:")
            lines.append(scene.motion.strip())
        if scene.sfx and not script.sfx_cues:
            lines.append("")
            lines.append("SFX:")
            lines.append(scene.sfx.strip())
            if scene.sfx_start_clip_id:
                lines.append("")
                lines.append("SFX Start Clip ID:")
                lines.append(scene.sfx_start_clip_id.strip())
            if scene.sfx_end_clip_id:
                lines.append("")
                lines.append("SFX End Clip ID:")
                lines.append(scene.sfx_end_clip_id.strip())
        if scene.music:
            lines.append("")
            lines.append("Music:")
            lines.append(scene.music.strip())
    lines.append("")
    return "\n".join(lines)


def _mix_payload(mix) -> dict:
    return {
        "role": mix.role,
        "base_gain_db": mix.base_gain_db,
        "duck_under_voiceover": mix.duck_under_voiceover,
        **({"ducked_gain_db": mix.ducked_gain_db} if mix.ducked_gain_db is not None else {}),
        "fade_in_sec": mix.fade_in_sec,
        "fade_out_sec": mix.fade_out_sec,
        "priority": mix.priority,
    }
