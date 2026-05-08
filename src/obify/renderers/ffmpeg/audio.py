from __future__ import annotations


def music_chunk(*, input_label: str, out_label: str,
                volume_db: float, fade_in_sec: float, fade_out_sec: float,
                total_duration_sec: float) -> str:
    """Return a single chained filter chunk for the music track.

    Order: volume, fade-in, fade-out. Empty fades are skipped to keep the graph
    minimal and let ffmpeg short-circuit.
    """
    parts = [f"volume={volume_db:g}dB"]
    if fade_in_sec > 0:
        parts.append(f"afade=t=in:st=0:d={fade_in_sec:g}")
    if fade_out_sec > 0:
        st = max(0.0, total_duration_sec - fade_out_sec)
        parts.append(f"afade=t=out:st={st:g}:d={fade_out_sec:g}")
    return f"{input_label}{','.join(parts)}{out_label}"
