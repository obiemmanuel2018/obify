from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from obify.presentation.contract import PresentationOperatingContract
from obify.presentation.models import PresentationIntent, PresentationPlan
from obify.presentation.qa import PresentationQAReport


def write_presentation_artifacts(
    output_dir: Path,
    *,
    intent: PresentationIntent,
    plan: PresentationPlan,
    qa: PresentationQAReport,
    contract: PresentationOperatingContract | None = None,
) -> tuple[Path, ...]:
    """Write the inspectable presentation contract under cache/presentation."""

    paths = (
        output_dir / "intent.json",
        output_dir / "plan.json",
        output_dir / "qa.json",
    )
    _write_json(paths[0], intent.to_dict())
    _write_json(paths[1], plan.to_dict())
    _write_json(paths[2], qa.to_dict())
    if contract is None:
        return paths
    contract_path = output_dir / "contract.json"
    _write_json(contract_path, contract.to_dict())
    return (*paths, contract_path)


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)
