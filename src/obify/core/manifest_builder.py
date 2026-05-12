from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import yaml

from pydantic import ValidationError

from obify.core.manifest import ManifestModel
from obify.core.settings import Settings


StatusCallback = Callable[[str], None]


@dataclass(frozen=True)
class ManifestBuildResult:
    output_path: Path
    notes: list[str]


class ManifestBuilderError(RuntimeError):
    pass


def build_manifest_prompt(video_dir: Path) -> str:
    video_dir = Path(video_dir)
    prompt_sections = _read_prompt_sections(video_dir)
    asset_inventory = _asset_inventory(video_dir)
    whisper_summary = _whisper_summary(video_dir)

    return "\n\n".join([
        _producer_direction_section(),
        _hard_constraints_section(),
        _timing_rules_section(),
        _music_rules_section(),
        f"Episode source prompts:\n{prompt_sections}",
        f"Asset inventory:\n{asset_inventory}",
        f"Whisper timing summary:\n{whisper_summary}",
        _response_format_section(),
    ]) + "\n"


def _producer_direction_section() -> str:
    return """You are the senior producer, story editor, and post-production
lead for an Obify documentary storytelling video. Build a cinematic,
emotionally coherent manifest that renders into a strong film — not a
template fill-in.

Direction:
- Emotional arc: open with a hook, build curiosity or tension, land the
  ending with weight.
- Visual rhythm: match shot length and Ken Burns motion to the narration's
  energy. Hold meaningful moments; tighten cuts when momentum rises.
- Continuity and motifs: reuse meaningful visuals when they strengthen the
  story thread. Avoid lazy repetition.
- Transitions: mostly `cut`, `fade`, `dissolve`; reserve wipes/slides for
  deliberate chapter-like shifts.
- Overlays: title cards, captions, or labels only when they clarify
  structure or meaning."""


def _hard_constraints_section() -> str:
    return """Hard constraints:
- Set `duration_sec` on every visual.
- Set `ken_burns` on every still visual.
- For each scene, the sum of every visual's `duration_sec` MUST equal
  the voiceover **audio total** shown on that scene's Whisper summary
  header — the parenthesised value, e.g. `## 02-ident.mp3 (audio total:
  5.64s)` means the budget is 5.64s. This is the rendered file
  duration including any trailing silence after the last word, NOT the
  end-time of the last spoken word. Match the audio total to within
  0.05s. This rule overrides any aesthetic preference. For
  single-visual scenes — including short idents, phrase reveals, and
  buttons — `duration_sec` equals the audio total exactly. Never pad
  to make a short scene feel longer; never trim to make a long scene
  tighter.
- Do not include `pace` fields.
- Do not include `cue` fields.
- Use only file paths from the asset inventory. Do not invent assets,
  scenes, or voiceover files."""


def _timing_rules_section() -> str:
    return """Timing heuristics (subordinate to the sum rule above):
- Within a scene's voiceover-duration budget, bias toward slightly
  longer holds for emotional, reflective, or revelatory lines.
- Bias toward shorter cuts for lists, tension, movement, or quick
  factual turns.
- Distribute visuals across the full voiceover; do not under-cover.
  Tally your visuals as you go — every scene's durations sum to the
  voiceover total, no exceptions.
- Small rounding is acceptable; target exact scene totals."""


def _music_rules_section() -> str:
    return """Music heuristics:
- Music should support the emotional arc, not fill silence.
- Use `extend_to: end` when a cue should run to the final frame; pair with
  `loop: true` if the source is shorter than the playback window.
- Use `loop_count` only when finite looping is intentional; otherwise omit
  it and let the cue loop open-ended within the playback window.
- Typical music volume under narration is -8 to -18 dB; bias toward
  voiceover intelligibility first."""


def _response_format_section() -> str:
    return """Response format — call the `submit_manifest` tool with a single
JSON object that matches its input schema. The tool call IS the response;
do not return any text content."""


def generate_manifest(
    video_dir: Path,
    settings: Settings,
    *,
    output_name: str = "manifest.generated.yaml",
    status_cb: StatusCallback | None = None,
) -> ManifestBuildResult:
    video_dir = Path(video_dir)
    if settings.agent.api_key is None:
        raise ManifestBuilderError(
            "manifest agent requires settings.agent.api_key or ANTHROPIC_API_KEY"
        )

    def _emit(label: str) -> None:
        if status_cb is not None:
            status_cb(label)

    _ensure_transcripts(video_dir, status_cb=status_cb)
    _emit("building prompt")
    prompt = build_manifest_prompt(video_dir)
    model = _agent_round_trip(prompt, settings=settings, status_cb=status_cb)
    _emit("validating manifest")
    output_path = video_dir / output_name
    draft_path = output_path.with_name(
        f"{output_path.stem}.draft{output_path.suffix}"
    )
    _write_manifest(model, draft_path)
    _emit("auditing manifest")
    _audit_draft_or_raise(draft_path)
    draft_path.replace(output_path)
    return ManifestBuildResult(
        output_path=output_path,
        notes=[f"wrote generated manifest: {output_path.name}"],
    )


def _audit_draft_or_raise(draft_path: Path) -> None:
    """Run manifest_audit on the draft. On any error-level issue, leave
    the draft on disk for inspection and raise ManifestBuilderError so
    the bad manifest never lands at the final output name.
    """
    from obify.core.manifest_audit import audit_manifest

    report = audit_manifest(draft_path)
    errors = [i for i in report.issues if i.level == "error"]
    if not errors:
        return
    summary = "; ".join(i.message for i in errors)
    raise ManifestBuilderError(
        f"generated manifest failed audit ({len(errors)} error"
        f"{'s' if len(errors) != 1 else ''}): {summary}. "
        f"Draft kept at {draft_path}"
    )


def _ensure_transcripts(
    video_dir: Path,
    *,
    status_cb: StatusCallback | None = None,
) -> None:
    """Make sure every voiceover MP3 has a Whisper transcript cached.

    Files with a valid hash-keyed cache return instantly; missing or stale
    ones are re-transcribed. This is what lets `obify manifest generate`
    run without first calling `obify transcribe`.
    """
    from obify.core.transcription import transcribe

    vo_dir = video_dir / "assets" / "voiceover"
    if not vo_dir.exists():
        return
    mp3s = sorted(vo_dir.glob("*.mp3"))
    if not mp3s:
        return

    cache_dir = video_dir / "cache" / "whisper"
    for i, mp3 in enumerate(mp3s, start=1):
        if status_cb is not None:
            status_cb(f"transcribing {mp3.name} ({i}/{len(mp3s)})")
        try:
            transcribe(mp3, cache_dir=cache_dir)
        except ImportError as exc:
            raise ManifestBuilderError(
                f"transcription requires the openai-whisper package: {exc}"
            ) from exc
        except Exception as exc:
            raise ManifestBuilderError(
                f"transcription failed for {mp3.name}: {exc}"
            ) from exc


def _read_prompt_sections(video_dir: Path) -> str:
    candidates = [
        ("voiceover", video_dir / "assets" / "voiceover" / "prompt.md"),
        ("stills", video_dir / "assets" / "stills" / "prompt.md"),
        ("music", video_dir / "assets" / "music" / "prompt.md"),
    ]
    lines: list[str] = []
    for label, path in candidates:
        if not path.exists():
            lines.append(f"## {label}\n(missing {path.relative_to(video_dir).as_posix()})")
            continue
        lines.append(
            f"## {label}\n```markdown\n{path.read_text(encoding='utf-8')}\n```"
        )
    return "\n\n".join(lines)


def _asset_inventory(video_dir: Path) -> str:
    roots = [
        video_dir / "assets" / "voiceover",
        video_dir / "assets" / "stills",
        video_dir / "assets" / "motion",
        video_dir / "assets" / "music",
    ]
    channel = video_dir.parent.parent if video_dir.parent.name == "videos" else None
    if channel is not None:
        roots.append(channel / "brand")

    entries: list[str] = []
    for root in roots:
        if not root.exists():
            continue
        for path in sorted(p for p in root.rglob("*") if p.is_file()):
            try:
                rel = path.relative_to(video_dir).as_posix()
            except ValueError:
                rel = path.relative_to(video_dir.parent.parent).as_posix()
                rel = f"../../{rel}"
            entries.append(f"- {rel}")
    return "\n".join(entries) if entries else "(no assets found)"


def _whisper_summary(video_dir: Path) -> str:
    from obify.core.duration import FFprobeError, probe_duration_sec

    cache_dir = video_dir / "cache" / "whisper"
    if not cache_dir.exists():
        return "(no cache/whisper directory found)"

    voiceover_dir = video_dir / "assets" / "voiceover"
    suffix = ".transcription.json"

    blocks: list[str] = []
    for cache_file in sorted(cache_dir.glob("*.transcription.json")):
        audio_name = cache_file.name[: -len(suffix)]
        mp3_path = voiceover_dir / audio_name
        total_label = "audio total: unknown"
        if mp3_path.exists():
            try:
                total_label = f"audio total: {probe_duration_sec(mp3_path):.2f}s"
            except FFprobeError:
                pass

        header = f"## {cache_file.name} ({total_label})"
        try:
            data = json.loads(cache_file.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            blocks.append(f"{header}\n(unreadable: {exc})")
            continue
        words = data.get("words", [])
        if not words:
            blocks.append(f"{header}\n(no words)")
            continue
        blocks.append(f"{header}\n{_sentence_lines(words)}")
    return "\n\n".join(blocks) if blocks else "(no Whisper cache files found)"


def _sentence_lines(words: list[dict[str, Any]]) -> str:
    lines: list[str] = []
    current: list[str] = []
    start: float | None = None
    end = 0.0
    for raw in words:
        text = str(raw.get("text", "")).strip()
        if not text:
            continue
        if start is None:
            start = float(raw.get("start", 0.0))
        end = float(raw.get("end", start))
        current.append(text)
        if text[-1:] in {".", "?", "!"}:
            lines.append(f"- {start:.2f}-{end:.2f}: {' '.join(current)}")
            current = []
            start = None
    if current:
        lines.append(f"- {(start or 0.0):.2f}-{end:.2f}: {' '.join(current)}")
    return "\n".join(lines)


_MANIFEST_TOOL_NAME = "submit_manifest"
_MANIFEST_TOOL_DESCRIPTION = (
    "Submit the completed Obify video manifest. Provide every required field — "
    "this is the canonical record of the producer's decisions for this episode."
)
_STATUS_CHAR_STEP = 1000  # emit a progress update every ~N streamed JSON chars
_MAX_VALIDATION_RETRIES = 2  # initial call + this many corrective follow-ups


def _manifest_tool_schema() -> dict:
    return ManifestModel.model_json_schema()


def _agent_round_trip(
    prompt: str,
    *,
    settings: Settings,
    status_cb: StatusCallback | None = None,
    max_retries: int = _MAX_VALIDATION_RETRIES,
) -> ManifestModel:
    """Call Claude with the manifest tool, validate the response, and on
    Pydantic failure send a corrective tool_result back so Claude can fix
    its own output. Up to ``max_retries`` follow-up turns.
    """
    def _emit(label: str) -> None:
        if status_cb is not None:
            status_cb(label)

    messages: list[dict[str, Any]] = [{"role": "user", "content": prompt}]
    last_error: ValidationError | None = None

    for attempt in range(max_retries + 1):
        tool_use_block, payload = _call_manifest_agent(
            messages, settings=settings, status_cb=status_cb
        )
        try:
            return ManifestModel.model_validate(payload)
        except ValidationError as exc:
            last_error = exc
            if attempt >= max_retries:
                break
            _emit(
                f"validation failed (attempt {attempt + 1}/{max_retries + 1}); "
                f"requesting correction"
            )
            messages = _retry_messages_for_validation_error(
                prompt, tool_use_block, payload, exc
            )

    raise ManifestBuilderError(
        f"generated manifest did not validate after "
        f"{max_retries + 1} attempts: {last_error}"
    )


def _call_manifest_agent(
    messages: list[dict[str, Any]],
    *,
    settings: Settings,
    status_cb: StatusCallback | None = None,
) -> tuple[Any, dict]:
    """Send ``messages`` to Claude with the submit_manifest tool pinned.

    Returns ``(tool_use_block, payload_dict)``. The block exposes ``id``,
    ``name``, and ``input`` — the caller needs ``id`` to build a
    ``tool_result`` if it wants to send a corrective follow-up turn.
    """
    try:
        import anthropic
    except ImportError as exc:
        raise ManifestBuilderError(
            "the anthropic package is required for manifest generation"
        ) from exc

    def _emit(label: str) -> None:
        if status_cb is not None:
            status_cb(label)

    _emit(f"calling Claude ({settings.agent.model})")

    try:
        client = anthropic.Anthropic(api_key=settings.agent.api_key)
        # tool_choice pins to one tool, so the SDK returns exactly one tool_use block.
        with client.messages.stream(
            model=settings.agent.model,
            max_tokens=12000,
            tools=[{
                "name": _MANIFEST_TOOL_NAME,
                "description": _MANIFEST_TOOL_DESCRIPTION,
                "input_schema": _manifest_tool_schema(),
            }],
            tool_choice={"type": "tool", "name": _MANIFEST_TOOL_NAME},
            messages=messages,
        ) as stream:
            chars = 0
            next_milestone = _STATUS_CHAR_STEP
            for event in stream:
                if getattr(event, "type", None) != "content_block_delta":
                    continue
                delta = getattr(event, "delta", None)
                if getattr(delta, "type", None) != "input_json_delta":
                    continue
                partial = getattr(delta, "partial_json", "") or ""
                chars += len(partial)
                if chars >= next_milestone:
                    _emit(f"Claude drafting manifest ({chars:,} chars)")
                    next_milestone += _STATUS_CHAR_STEP
            response = stream.get_final_message()
    except Exception as exc:
        raise ManifestBuilderError(f"manifest agent call failed: {exc}") from exc

    for block in response.content:
        if getattr(block, "type", None) != "tool_use":
            continue
        if getattr(block, "name", None) != _MANIFEST_TOOL_NAME:
            continue
        payload = getattr(block, "input", None)
        if not isinstance(payload, dict):
            raise ManifestBuilderError(
                "manifest agent tool_use block had no input dict"
            )
        return block, payload

    raise ManifestBuilderError("manifest agent did not return a tool_use block")


def _retry_messages_for_validation_error(
    original_prompt: str,
    tool_use_block: Any,
    payload: dict,
    error: ValidationError,
) -> list[dict[str, Any]]:
    """Build the message list for a retry turn. The assistant message
    replays the original tool_use call so Anthropic accepts the
    tool_result that follows."""
    tool_use_id = getattr(tool_use_block, "id", None) or "submit_manifest_call"
    tool_name = getattr(tool_use_block, "name", None) or _MANIFEST_TOOL_NAME
    return [
        {"role": "user", "content": original_prompt},
        {
            "role": "assistant",
            "content": [
                {
                    "type": "tool_use",
                    "id": tool_use_id,
                    "name": tool_name,
                    "input": payload,
                }
            ],
        },
        {
            "role": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": tool_use_id,
                    "is_error": True,
                    "content": _format_validation_error(error),
                }
            ],
        },
    ]


def _format_validation_error(error: ValidationError) -> str:
    """Render a Pydantic ValidationError as actionable feedback for Claude."""
    errors = error.errors()
    lines = [
        f"Your submit_manifest call had {len(errors)} validation "
        f"error{'s' if len(errors) != 1 else ''}:",
        "",
    ]
    for err in errors:
        loc = ".".join(str(p) for p in err.get("loc", []))
        msg = err.get("msg", "")
        bad_input = err.get("input")
        lines.append(f"- {loc}: {msg} (received: {bad_input!r})")
    lines.extend(
        [
            "",
            "Call submit_manifest again with corrected values that match the "
            "tool's input schema exactly. Keep the rest of the manifest "
            "unchanged unless a correction requires touching it.",
        ]
    )
    return "\n".join(lines)


def _write_manifest(model: ManifestModel, output_path: Path) -> None:
    output_path.write_text(
        yaml.safe_dump(
            model.model_dump(mode="json", exclude_none=True),
            sort_keys=False,
            allow_unicode=True,
        ),
        encoding="utf-8",
    )
