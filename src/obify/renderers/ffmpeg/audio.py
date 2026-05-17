from __future__ import annotations


def voiceover_cleanup_filter(*, highpass_hz: float, noise_floor_db: float) -> str:
    """Light cleanup for steady voiceover noise without changing timing."""
    return f"highpass=f={highpass_hz:g},afftdn=nf={noise_floor_db:g}"


def music_chunk(*, input_label: str, out_label: str,
                volume_db: float, total_duration_sec: float,
                start_sec: float = 0.0) -> str:
    """Return a single chained filter chunk for the music track.

    Order: trim, volume, adelay.

    total_duration_sec — the cue's playback window; used to compute where the
        fade-out starts (relative to the cue, not the overall timeline).
    start_sec — when non-zero, appends adelay to shift the cue forward in
        the output timeline.
    """
    parts = [f"atrim=0:{total_duration_sec:g}", "asetpts=N/SR/TB", f"volume={volume_db:g}dB"]
    if start_sec > 0:
        ms = int(start_sec * 1000)
        parts.append(f"adelay={ms}|{ms}")
    return f"{input_label}{','.join(parts)}{out_label}"
