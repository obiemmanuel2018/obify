from pathlib import Path

from obify.domain import AssetRequest
from obify.pipeline.stages import (
    AssetDecisionStage,
    AssetProvider,
    AssetStage,
    DeterministicImageProvider,
    ImportedImageProvider,
    ImportedVideoProvider,
    PlaceholderAssetProvider,
    RoutedAssetProvider,
)


def test_asset_public_exports_remain_available() -> None:
    assert AssetStage.__name__ == "AssetStage"
    assert AssetDecisionStage.__name__ == "AssetDecisionStage"
    assert AssetProvider is not None
    assert ImportedImageProvider is not None
    assert ImportedVideoProvider is not None
    assert PlaceholderAssetProvider is not None
    assert RoutedAssetProvider is not None


def test_deterministic_image_provider_writes_placeholder(tmp_path: Path) -> None:
    request = AssetRequest(request_id="image-1", kind="image")
    asset = DeterministicImageProvider().generate(request, tmp_path / "image.png")

    assert Path(asset.path).exists()
    assert asset.metadata["placeholder"] is True
    assert asset.width == 1280
    assert asset.height == 720
