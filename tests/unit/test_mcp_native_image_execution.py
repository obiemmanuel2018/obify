from pathlib import Path

import pytest
from PIL import Image

from obify.app.mcp.image_execution import (
    ImageCompileOptions,
    NativeImageImportError,
    confirm_native_image_batch,
    import_native_generated_image,
    prepare_native_image_batch,
)
from obify.domain import AssetReference, AssetRequest
from obify.pipeline.contracts.context import PipelineContext


def _context(tmp_path: Path) -> PipelineContext:
    return PipelineContext(
        project_root=tmp_path,
        episode_id="episode",
        settings={"output_spec": {"width": 4, "height": 4}},
    )


def _request() -> AssetRequest:
    return AssetRequest(
        request_id="visual-001",
        kind="image",
        prompt="Show the presenter in a new setting.",
        references=(
            AssetReference("character.png", "character_identity", "presenter"),
            AssetReference("previous.png", "previous_frame"),
        ),
    )


def _options() -> ImageCompileOptions:
    return ImageCompileOptions(
        model="openai/gpt-image-2",
        reference_model="openai/gpt-image-2/edit",
        generation_arguments={"image_size": {"width": 4, "height": 4}},
    )


def test_native_batch_uses_the_fal_compiled_prompt_and_reference_order(tmp_path: Path) -> None:
    batch = prepare_native_image_batch(_context(tmp_path), (_request(),), options=_options())

    payload = batch.requests[0].as_payload()

    assert "the first reference is character identity for presenter" in payload["prompt"]
    assert "the second reference is the previous-frame continuity guide" in payload["prompt"]
    assert payload["reference_images"] == ("character.png", "previous.png")
    assert payload["reference_bindings"][0]["role"] == "character_identity"


def test_native_import_uses_canonical_asset_name_and_records_provenance(tmp_path: Path) -> None:
    context = _context(tmp_path)
    request = _request()
    batch = prepare_native_image_batch(context, (request,), options=_options())
    prepared = batch.requests[0]
    image = Image.new("RGB", (4, 4), "white")
    image.save(prepared.exchange_path)
    confirm_native_image_batch(context, batch.batch_id)

    asset = import_native_generated_image(
        context,
        batch_id=batch.batch_id,
        request=request,
        request_fingerprint=prepared.request_fingerprint,
        source_path=Path(prepared.exchange_path),
    )

    assert asset.path == "cache/assets/image/visual-001.png"
    assert (tmp_path / asset.path).is_file()
    assert asset.metadata["provider"] == "codex_native"
    assert asset.metadata["image_execution_route"] == "codex_native"
    assert asset.metadata["visual_quality_approved"] is True


def test_native_import_rejects_a_path_outside_its_expected_exchange_slot(tmp_path: Path) -> None:
    context = _context(tmp_path)
    request = _request()
    batch = prepare_native_image_batch(context, (request,), options=_options())
    prepared = batch.requests[0]
    other = tmp_path / "other.png"
    Image.new("RGB", (4, 4), "white").save(other)
    confirm_native_image_batch(context, batch.batch_id)

    with pytest.raises(NativeImageImportError, match="exchange directory"):
        import_native_generated_image(
            context,
            batch_id=batch.batch_id,
            request=request,
            request_fingerprint=prepared.request_fingerprint,
            source_path=other,
        )


def test_native_import_rejects_a_stale_request_fingerprint(tmp_path: Path) -> None:
    context = _context(tmp_path)
    request = _request()
    batch = prepare_native_image_batch(context, (request,), options=_options())
    prepared = batch.requests[0]
    Image.new("RGB", (4, 4), "white").save(prepared.exchange_path)
    confirm_native_image_batch(context, batch.batch_id)

    with pytest.raises(NativeImageImportError, match="fingerprint"):
        import_native_generated_image(
            context,
            batch_id=batch.batch_id,
            request=request,
            request_fingerprint="stale",
            source_path=Path(prepared.exchange_path),
        )


def test_native_import_requires_batch_sharing_confirmation(tmp_path: Path) -> None:
    context = _context(tmp_path)
    request = _request()
    batch = prepare_native_image_batch(context, (request,), options=_options())
    prepared = batch.requests[0]
    Image.new("RGB", (4, 4), "white").save(prepared.exchange_path)

    with pytest.raises(NativeImageImportError, match="not been confirmed"):
        import_native_generated_image(
            context,
            batch_id=batch.batch_id,
            request=request,
            request_fingerprint=prepared.request_fingerprint,
            source_path=Path(prepared.exchange_path),
        )
