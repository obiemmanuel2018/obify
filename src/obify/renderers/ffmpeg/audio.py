from __future__ import annotations


def voiceover_cleanup_filter(*, highpass_hz: float, noise_floor_db: float) -> str:
    """Light cleanup for steady voiceover noise without changing timing."""
    return f"highpass=f={highpass_hz:g},afftdn=nf={noise_floor_db:g}"


def music_chunk(*, input_label: str, out_label: str,
                volume_db: float, fade_in_sec: float, fade_out_sec: float,
                total_duration_sec: float, start_sec: float = 0.0) -> str:
    """Return a single chained filter chunk for the music track.

    Order: trim, volume, fade-in, fade-out, adelay. Empty fades are skipped to
    keep the graph minimal and let ffmpeg short-circuit.

    total_duration_sec — the cue's playback window; used to compute where the
        fade-out starts (relative to the cue, not the overall timeline).
    start_sec — when non-zero, appends adelay to shift the cue forward in
        the output timeline.
    """
    parts = [f"atrim=0:{total_duration_sec:g}", "asetpts=N/SR/TB", f"volume={volume_db:g}dB"]
    if fade_in_sec > 0:
        parts.append(f"afade=t=in:st=0:d={fade_in_sec:g}")
    if fade_out_sec > 0:
        st = max(0.0, total_duration_sec - fade_out_sec)
        parts.append(f"afade=t=out:st={st:g}:d={fade_out_sec:g}")
    if start_sec > 0:
        ms = int(start_sec * 1000)
        parts.append(f"adelay={ms}|{ms}")
    return f"{input_label}{','.join(parts)}{out_label}"
