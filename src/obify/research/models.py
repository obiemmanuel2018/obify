from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


class ResearchDossierError(ValueError):
    pass


@dataclass(frozen=True)
class ResearchRequest:
    query: str
    content_path: Path
    reporting_cutoff: str | None = None
    content_mode: str = "news"
    format_profile: str = "reported_update"
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_text(self.query, "research query")

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "content_path": str(self.content_path)}


@dataclass(frozen=True)
class RawResearchResult:
    report: str
    context: str | None = None
    sources: tuple[dict[str, Any], ...] = ()
    claims: tuple[dict[str, Any], ...] = ()
    quotes: tuple[dict[str, Any], ...] = ()
    media_candidates: tuple[dict[str, Any], ...] = ()
    open_questions: tuple[str, ...] = ()
    conflicts: tuple[dict[str, Any], ...] = ()
    costs: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ResearchSource:
    id: str
    url: str
    title: str
    publisher: str | None = None
    published_at: str | None = None
    retrieved_at: str | None = None
    source_type: str = "unknown"
    content_excerpt: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_id(self.id, "research source id")
        _require_web_url(self.url, f"research source {self.id!r} url")
        _require_text(self.title, f"research source {self.id!r} title")
        _require_choice(
            self.source_type,
            {"primary", "secondary", "commentary", "unknown"},
            f"research source {self.id!r} source_type",
        )


@dataclass(frozen=True)
class ResearchClaim:
    id: str
    text: str
    source_ids: tuple[str, ...]
    status: str = "unverified"
    confidence: str = "medium"
    as_of: str | None = None
    requires_attribution: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_id(self.id, "research claim id")
        _require_text(self.text, f"research claim {self.id!r} text")
        _require_choice(
            self.status,
            {"supported", "disputed", "unverified"},
            f"research claim {self.id!r} status",
        )
        _require_choice(
            self.confidence,
            {"high", "medium", "low"},
            f"research claim {self.id!r} confidence",
        )


@dataclass(frozen=True)
class ResearchQuote:
    id: str
    text: str
    speaker: str | None
    source_id: str
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_id(self.id, "research quote id")
        _require_text(self.text, f"research quote {self.id!r} text")
        _require_id(self.source_id, f"research quote {self.id!r} source_id")


@dataclass(frozen=True)
class MediaCandidate:
    id: str
    kind: str
    url: str
    source_id: str | None = None
    caption: str | None = None
    rights_status: str = "unknown"
    usage: str = "review_required"
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_id(self.id, "media candidate id")
        _require_choice(
            self.kind,
            {"image", "video", "document", "chart_source"},
            f"media candidate {self.id!r} kind",
        )
        _require_web_url(self.url, f"media candidate {self.id!r} url")
        _require_choice(
            self.usage,
            {
                "review_required",
                "publishable",
                "reference_only",
                "generate_alternative",
                "blocked",
            },
            f"media candidate {self.id!r} usage",
        )


@dataclass(frozen=True)
class ResearchConflict:
    id: str
    summary: str
    claim_ids: tuple[str, ...] = ()
    source_ids: tuple[str, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_id(self.id, "research conflict id")
        _require_text(self.summary, f"research conflict {self.id!r} summary")


@dataclass(frozen=True)
class ResearchDossier:
    version: int
    request: ResearchRequest
    report: str
    sources: tuple[ResearchSource, ...] = ()
    claims: tuple[ResearchClaim, ...] = ()
    quotes: tuple[ResearchQuote, ...] = ()
    media_candidates: tuple[MediaCandidate, ...] = ()
    open_questions: tuple[str, ...] = ()
    conflicts: tuple[ResearchConflict, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.version != 1:
            raise ResearchDossierError(f"unsupported research dossier version: {self.version}")
        _require_text(self.report, "research dossier report")
        _require_unique_ids(self.sources, "research sources")
        _require_unique_ids(self.claims, "research claims")
        _require_unique_ids(self.quotes, "research quotes")
        _require_unique_ids(self.media_candidates, "media candidates")
        _require_unique_ids(self.conflicts, "research conflicts")
        source_ids = {item.id for item in self.sources}
        claim_ids = {item.id for item in self.claims}
        for claim in self.claims:
            _require_references(claim.source_ids, source_ids, f"research claim {claim.id!r}")
        for quote in self.quotes:
            _require_references((quote.source_id,), source_ids, f"research quote {quote.id!r}")
        for media in self.media_candidates:
            if media.source_id is not None:
                _require_references((media.source_id,), source_ids, f"media candidate {media.id!r}")
        for conflict in self.conflicts:
            _require_references(conflict.source_ids, source_ids, f"research conflict {conflict.id!r}")
            _require_references(conflict.claim_ids, claim_ids, f"research conflict {conflict.id!r}")

    def to_dict(self) -> dict[str, Any]:
        return _jsonable(asdict(self))

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ResearchDossier":
        request = data.get("request")
        if not isinstance(request, dict):
            raise ResearchDossierError("research dossier request must be an object")
        return cls(
            version=data.get("version", 1),
            request=ResearchRequest(
                query=request.get("query", ""),
                content_path=Path(request.get("content_path", "")),
                reporting_cutoff=request.get("reporting_cutoff"),
                content_mode=request.get("content_mode", "news"),
                format_profile=request.get("format_profile", "reported_update"),
                metadata=_mapping(request.get("metadata")),
            ),
            report=data.get("report", ""),
            sources=tuple(ResearchSource(**item) for item in _mapping_list(data.get("sources"))),
            claims=tuple(
                ResearchClaim(**{**item, "source_ids": tuple(item.get("source_ids", ()))})
                for item in _mapping_list(data.get("claims"))
            ),
            quotes=tuple(ResearchQuote(**item) for item in _mapping_list(data.get("quotes"))),
            media_candidates=tuple(
                MediaCandidate(**item) for item in _mapping_list(data.get("media_candidates"))
            ),
            open_questions=_text_tuple(data.get("open_questions")),
            conflicts=tuple(
                ResearchConflict(
                    **{
                        **item,
                        "claim_ids": tuple(item.get("claim_ids", ())),
                        "source_ids": tuple(item.get("source_ids", ())),
                    }
                )
                for item in _mapping_list(data.get("conflicts"))
            ),
            metadata=_mapping(data.get("metadata")),
        )


def _require_unique_ids(items: tuple[Any, ...], label: str) -> None:
    ids = [item.id for item in items]
    if len(ids) != len(set(ids)):
        raise ResearchDossierError(f"{label} contain duplicate ids")


def _require_references(values: tuple[str, ...], valid: set[str], label: str) -> None:
    missing = sorted(set(values) - valid)
    if missing:
        raise ResearchDossierError(f"{label} references unknown ids: {', '.join(missing)}")


def _require_id(value: str, label: str) -> None:
    _require_text(value, label)
    if not all(character.isalnum() or character in {"_", "-"} for character in value):
        raise ResearchDossierError(f"{label} must use only letters, numbers, '_' or '-'")


def _require_text(value: object, label: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ResearchDossierError(f"{label} must be a non-empty string")


def _require_web_url(value: str, label: str) -> None:
    _require_text(value, label)
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ResearchDossierError(f"{label} must be an http or https URL")


def _require_choice(value: str, choices: set[str], label: str) -> None:
    if value not in choices:
        raise ResearchDossierError(f"{label} must be one of: {', '.join(sorted(choices))}")


def _mapping(value: object) -> dict[str, Any]:
    return dict(value) if isinstance(value, dict) else {}


def _mapping_list(value: object) -> list[dict[str, Any]]:
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        raise ResearchDossierError("research dossier collections must be lists of objects")
    return value


def _text_tuple(value: object) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, (list, tuple)) or not all(isinstance(item, str) for item in value):
        raise ResearchDossierError("research dossier open_questions must be a list of strings")
    return tuple(item for item in value if item.strip())


def _jsonable(value: Any) -> Any:
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    return value
