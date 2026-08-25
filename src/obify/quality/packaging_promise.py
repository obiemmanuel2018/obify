from __future__ import annotations

import re
from typing import Any, Mapping

from obify.domain import ReviewFinding
from obify.intelligence.market.analysis.creative_strategy import (
    normalized_title_fingerprint,
)
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.stages.plan.strategy.handoff import episode_strategy_from_state
from obify.quality.market_creative_review import market_creative_strategy_from_state


_STOP_WORDS = {
    "about",
    "after",
    "before",
    "behind",
    "from",
    "into",
    "more",
    "that",
    "their",
    "than",
    "this",
    "through",
    "viewer",
    "what",
    "when",
    "where",
    "which",
    "with",
    "your",
}


def build_packaging_to_promise_report(state: PipelineState) -> dict[str, Any]:
    """Validate the final click promise against the selected preview and script."""

    strategy = episode_strategy_from_state(state)
    package = state.publish_package
    contract = _preview_contract(state)
    if not contract:
        return {
            "kind": "obify.v2.packaging_to_promise_validation",
            "status": "not_applicable",
            "ready": True,
            "required": False,
            "check_count": 0,
            "passed_check_count": 0,
            "score": 1.0,
            "checks": (),
            "issues": (),
        }

    preview_id = _clean(contract.get("preview_id"))
    expected_preview_id = _clean(
        package.metadata.get("selected_preview_id") if package is not None else ""
    )
    title = _clean(package.title if package is not None else "")
    title_directions = _strings(contract.get("title_directions"))
    if strategy is not None:
        title_directions = _unique((*strategy.title_directions, *title_directions))
    viewer_promise = _clean(
        strategy.viewer_promise if strategy is not None else contract.get("viewer_promise")
    )
    click_trigger = _clean(
        strategy.click_trigger if strategy is not None else contract.get("click_trigger")
    )
    payoff = _clean(strategy.payoff if strategy is not None else contract.get("payoff"))

    package_text = _package_text(package)
    thumbnail_text = _thumbnail_text(package)
    script_text = _script_text(state)
    thumbnail_references = _thumbnail_references(contract, strategy)
    exact_reference_match = _matches_public_reference_title(state, title)
    publisher_quality = _publisher_quality(package)
    creator_locked = bool(package is not None and package.metadata.get("yaml_locked_packaging") is True)

    checks = (
        _check(
            "publish_package_present",
            package is not None and bool(title),
            "error",
            "The selected opportunity has no final publish title.",
            "Create the publish package before review and keep a non-empty final title.",
            title=title,
        ),
        _check(
            "selected_preview_trace",
            bool(preview_id) and preview_id == expected_preview_id,
            "error",
            "The publish package lost the selected preview trace.",
            "Regenerate the upload package from the selected EpisodeStrategyBrief.",
            preview_id=preview_id,
            package_preview_id=expected_preview_id,
        ),
        _check(
            "title_direction_alignment",
            bool(title) and (
                not title_directions
                or _matches_any(title, title_directions, minimum_hits=2)
                or _matches_any(title, (viewer_promise, click_trigger), minimum_hits=2)
            ),
            "warning" if creator_locked else "error",
            "The final title no longer expresses the selected title direction or click promise.",
            "Rewrite the title around the selected title territory, viewer promise, and click trigger.",
            title=title,
            title_directions=title_directions,
        ),
        _check(
            "click_trigger_alignment",
            not click_trigger or _meaningful_overlap(click_trigger, package_text),
            "warning",
            "The title-thumbnail package weakly expresses the selected click trigger.",
            "Make the title or thumbnail add the selected tension, contradiction, number, or question.",
            click_trigger=click_trigger,
        ),
        _check(
            "thumbnail_direction_present",
            bool(thumbnail_text),
            "error",
            "The selected opportunity has no usable thumbnail direction.",
            "Add at least one thumbnail concept with overlay text and a concrete visual direction.",
            thumbnail_concept_count=(
                len(package.thumbnail_concepts) if package is not None else 0
            ),
        ),
        _check(
            "publisher_output_usable",
            bool(publisher_quality["usable"]),
            "error",
            "The enabled Publisher did not produce a usable final packaging pass.",
            "Repair the Publisher output or replace it with strategy-aligned title and thumbnail concepts before release.",
            **publisher_quality,
        ),
        _check(
            "thumbnail_strategy_alignment",
            not thumbnail_references
            or _matches_any(thumbnail_text, thumbnail_references, minimum_hits=1),
            "warning",
            "The final thumbnail concepts weakly reflect the selected visual direction.",
            "Reconnect the thumbnail image and overlay to the selected visual object and pairing.",
            selected_thumbnail_directions=thumbnail_references,
        ),
        _check(
            "title_thumbnail_complementarity",
            not _has_repetitive_overlay(package),
            "warning",
            "The thumbnail overlay mostly repeats the title instead of adding a second idea.",
            "Let the title state the promise and make the thumbnail add visual tension, proof, or consequence.",
        ),
        _check(
            "script_payoff_alignment",
            not (viewer_promise or payoff)
            or _matches_any(script_text, (payoff, viewer_promise), minimum_hits=2),
            "warning",
            "The script does not clearly pay off the promise made by the package.",
            "Strengthen the explanation or closing payoff so the viewer receives what the title and thumbnail promise.",
            viewer_promise=viewer_promise,
            payoff=payoff,
        ),
        _check(
            "no_copying_safeguard",
            contract.get("no_copying_required") is True and not exact_reference_match,
            "error",
            "The package either lost its no-copying safeguard or matches a public reference title.",
            "Preserve no_copying_required and rewrite any title that matches a public market reference.",
            no_copying_required=contract.get("no_copying_required") is True,
            exact_public_reference_match=exact_reference_match,
        ),
        _check(
            "differentiation_trace",
            bool(_clean(contract.get("differentiation")))
            and package is not None
            and isinstance(package.metadata.get("opportunity_preview_contract"), Mapping),
            "warning",
            "The selected differentiation case is not traceable from the final package.",
            "Carry the complete opportunity preview contract into publish-package metadata.",
            differentiation=_clean(contract.get("differentiation")),
        ),
    )
    issues = tuple(
        {
            "severity": item["severity"],
            "code": item["code"],
            "message": item["message"],
            "fix_hint": item["fix_hint"],
        }
        for item in checks
        if not item["passed"]
    )
    blocking = tuple(item for item in issues if item["severity"] == "error")
    status = "blocked" if blocking else "advisory" if issues else "ready"
    passed_count = sum(bool(item["passed"]) for item in checks)
    return {
        "kind": "obify.v2.packaging_to_promise_validation",
        "status": status,
        "ready": not blocking,
        "required": True,
        "opportunity_id": strategy.opportunity_id if strategy is not None else "",
        "preview_id": preview_id,
        "title": title,
        "check_count": len(checks),
        "passed_check_count": passed_count,
        "score": round(passed_count / len(checks), 3),
        "blocking_issue_count": len(blocking),
        "issue_count": len(issues),
        "checks": checks,
        "issues": issues,
    }


def packaging_to_promise_findings(
    report: Mapping[str, Any],
) -> tuple[ReviewFinding, ...]:
    return tuple(
        ReviewFinding(
            severity=str(item.get("severity") or "warning"),
            category="publishability",
            message=str(item.get("message") or "Packaging promise validation failed."),
            fix_hint=str(item.get("fix_hint") or "Realign the final package to the selected promise."),
        )
        for item in report.get("issues", ())
        if isinstance(item, Mapping)
    )


def _publisher_quality(package: Any) -> dict[str, Any]:
    if package is None or not isinstance(package.metadata, Mapping):
        return {"usable": True, "publisher_used": False}
    metadata = package.metadata
    publisher_used = metadata.get("publisher_used") is True
    if not publisher_used:
        return {"usable": True, "publisher_used": False}
    finding_values = (
        metadata.get("publisher_copy_quality_findings"),
        metadata.get("publisher_repair_remaining_findings"),
    )
    codes = tuple(
        str(item.get("code") or "")
        for value in finding_values
        if isinstance(value, (list, tuple))
        for item in value
        if isinstance(item, Mapping) and item.get("code")
    )
    repair_status = _clean(metadata.get("publisher_repair_status"))
    final_status = _clean(metadata.get("publisher_final_quality_status"))
    final_ready = metadata.get("publisher_final_quality_ready") is True
    usable = repair_status != "not_repaired" and final_ready
    return {
        "usable": usable,
        "publisher_used": True,
        "publisher_repair_status": repair_status or "missing",
        "publisher_final_quality_status": final_status or "missing",
        "publisher_final_quality_ready": final_ready,
        "publisher_finding_codes": codes,
    }


def _preview_contract(state: PipelineState) -> Mapping[str, Any]:
    strategy = episode_strategy_from_state(state)
    if strategy is not None:
        value = strategy.metadata.get("opportunity_preview_contract")
        if isinstance(value, Mapping):
            return value
    package = state.publish_package
    if package is not None and isinstance(package.metadata, dict):
        value = package.metadata.get("opportunity_preview_contract")
        if isinstance(value, Mapping):
            return value
    return {}


def _package_text(package: Any) -> str:
    if package is None:
        return ""
    return " ".join(
        (
            package.title,
            *package.alternate_titles,
            *(
                f"{item.overlay_text} {item.visual_direction} {item.rationale or ''}"
                for item in package.thumbnail_concepts
            ),
        )
    )


def _thumbnail_text(package: Any) -> str:
    if package is None:
        return ""
    return " ".join(
        f"{item.overlay_text} {item.visual_direction} {item.rationale or ''}"
        for item in package.thumbnail_concepts
        if _clean(item.overlay_text) and _clean(item.visual_direction)
    )


def _script_text(state: PipelineState) -> str:
    if state.script is None:
        return ""
    return " ".join(
        (state.script.synopsis or "", *(segment.text for segment in state.script.segments))
    )


def _thumbnail_references(contract: Mapping[str, Any], strategy: Any) -> tuple[str, ...]:
    references: list[str] = []
    if strategy is not None:
        references.extend((strategy.thumbnail_concept, strategy.title_thumbnail_relationship))
    for item in contract.get("thumbnail_concepts", ()):
        if isinstance(item, Mapping):
            references.extend(
                (
                    _clean(item.get("overlay_text")),
                    _clean(item.get("visual_direction")),
                    _clean(item.get("title_pairing")),
                )
            )
    return _unique(tuple(references))


def _matches_public_reference_title(state: PipelineState, title: str) -> bool:
    if not title:
        return False
    market = market_creative_strategy_from_state(state)
    if market is None:
        return False
    fingerprint = normalized_title_fingerprint(title)
    return any(item.title_fingerprint == fingerprint for item in market.references)


def _has_repetitive_overlay(package: Any) -> bool:
    if package is None:
        return False
    title_tokens = _tokens(package.title)
    repetitive: list[bool] = []
    for concept in package.thumbnail_concepts:
        overlay_tokens = _tokens(concept.overlay_text)
        if not overlay_tokens:
            continue
        shared = title_tokens & overlay_tokens
        repetitive.append(
            overlay_tokens <= title_tokens
            or len(shared) / len(overlay_tokens) >= 0.8
        )
    return bool(repetitive) and all(repetitive)


def _matches_any(text: str, values: tuple[str, ...], *, minimum_hits: int) -> bool:
    return any(
        value and _meaningful_overlap(value, text, minimum_hits=minimum_hits)
        for value in values
    )


def _meaningful_overlap(left: str, right: str, *, minimum_hits: int = 2) -> bool:
    left_tokens = _tokens(left)
    right_tokens = _tokens(right)
    if not left_tokens or not right_tokens:
        return False
    required = 1 if len(left_tokens) <= 2 else minimum_hits
    return len(left_tokens & right_tokens) >= min(required, len(left_tokens))


def _tokens(value: Any) -> set[str]:
    return {
        token
        for token in re.findall(r"[a-z0-9]+", _clean(value).lower())
        if len(token) > 2 and token not in _STOP_WORDS
    }


def _strings(value: Any) -> tuple[str, ...]:
    if isinstance(value, str):
        return (_clean(value),) if _clean(value) else ()
    if isinstance(value, (list, tuple)):
        return tuple(_clean(item) for item in value if _clean(item))
    return ()


def _unique(values: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(_clean(item) for item in values if _clean(item)))


def _clean(value: Any) -> str:
    return " ".join(str(value or "").split()).strip()


def _check(
    code: str,
    passed: bool,
    severity: str,
    message: str,
    fix_hint: str,
    **evidence: Any,
) -> dict[str, Any]:
    return {
        "code": code,
        "passed": bool(passed),
        "severity": severity,
        "message": message,
        "fix_hint": fix_hint,
        "evidence": evidence,
    }
