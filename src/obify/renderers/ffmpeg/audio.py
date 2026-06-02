from __future__ import annotations


def voiceover_cleanup_filter(*, highpass_hz: float, noise_floor_db: float) -> str:
    """Light cleanup for steady voiceover noise without changing timing."""
    return f"highpass=f={highpass_hz:g},afftdn=nf={noise_floor_db:g}"


def music_chunk(*, input_label: str, out_label: str,
                mix, total_duration_sec: float,
                start_sec: float = 0.0,
                source_offset_sec: float = 0.0,
                voiceover_windows: list[tuple[float, float]] | None = None) -> str:
    """Return a single chained filter chunk for the music track.

    Order: trim, volume, adelay.

    total_duration_sec — the cue's playback window; used to compute where the
        fade-out starts (relative to the cue, not the overall timeline).
    start_sec — when non-zero, appends adelay to shift the cue forward in
        the output timeline.
    """
    parts = [
        f"atrim={source_offset_sec:g}:{source_offset_sec + total_duration_sec:g}",
        "asetpts=N/SR/TB",
        f"volume={mix.base_gain_db:g}dB",
    ]
    if mix.fade_in_sec > 0:
        parts.append(f"afade=t=in:st=0:d={min(mix.fade_in_sec, total_duration_sec):g}")
    if mix.fade_out_sec > 0 and total_duration_sec > 0:
        fade_out_start = max(0.0, total_duration_sec - mix.fade_out_sec)
        parts.append(f"afade=t=out:st={fade_out_start:g}:d={min(mix.fade_out_sec, total_duration_sec):g}")
    if start_sec > 0:
        ms = int(start_sec * 1000)
        parts.append(f"adelay={ms}|{ms}")
    ducked_gain_db = mix.ducked_gain_db
    if mix.duck_under_voiceover and ducked_gain_db is not None:
        delta_db = ducked_gain_db - mix.base_gain_db
        for start, end in voiceover_windows or []:
            if end <= start:
                continue
            parts.append(f"volume={delta_db:g}dB:enable='between(t,{start:g},{end:g})'")
    return f"{input_label}{','.join(parts)}{out_label}"
