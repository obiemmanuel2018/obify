from __future__ import annotations

import argparse
import json
from pathlib import Path
import time


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate a Depth Anything 3 depth map for Obify.")
    parser.add_argument("--image", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--device", default="auto")
    parser.add_argument("--report", required=True)
    args = parser.parse_args()

    started = time.perf_counter()
    image_path = Path(args.image)
    output_path = Path(args.output)
    report_path = Path(args.report)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.parent.mkdir(parents=True, exist_ok=True)

    report = {
        "kind": "obify.v2.depth_map_report",
        "provider": "depth_anything_v3",
        "model": args.model,
        "device": args.device,
        "source_path": image_path.as_posix(),
        "output_path": output_path.as_posix(),
    }
    try:
        import numpy as np
        from PIL import Image
        import torch
        from depth_anything_3.api import DepthAnything3

        device = _resolve_device(args.device, torch_module=torch)
        report["device"] = device
        model = DepthAnything3.from_pretrained(args.model)
        if device and hasattr(model, "to"):
            model = model.to(device)
        prediction = model.inference([image_path.as_posix()])
        depth = prediction.depth[0] if hasattr(prediction, "depth") else prediction["depth"][0]
        depth_array = np.asarray(depth, dtype=np.float32)
        finite = np.isfinite(depth_array)
        if not finite.any():
            raise RuntimeError("Depth Anything 3 returned no finite depth values.")
        values = depth_array[finite]
        low = float(np.percentile(values, 1))
        high = float(np.percentile(values, 99))
        if high <= low:
            low = float(values.min())
            high = float(values.max())
        if high <= low:
            normalized = np.zeros_like(depth_array, dtype=np.float32)
        else:
            normalized = np.clip((depth_array - low) / (high - low), 0.0, 1.0)
        depth_u16 = (normalized * 65535.0).astype(np.uint16)
        Image.fromarray(depth_u16, mode="I;16").save(output_path)
        report.update(
            {
                "status": "rendered",
                "elapsed_sec": round(time.perf_counter() - started, 3),
                "depth_min": low,
                "depth_max": high,
                "output_exists": output_path.exists(),
                "output_size": output_path.stat().st_size if output_path.exists() else 0,
            }
        )
        report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return 0
    except Exception as exc:  # pragma: no cover - exercised through subprocess integration.
        report.update(
            {
                "status": "failed",
                "elapsed_sec": round(time.perf_counter() - started, 3),
                "error": str(exc),
                "output_exists": output_path.exists(),
                "output_size": output_path.stat().st_size if output_path.exists() else 0,
            }
        )
        report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(str(exc))
        return 1


def _resolve_device(configured: str | None, *, torch_module) -> str:
    value = (configured or "auto").strip().lower()
    if value and value != "auto":
        return value
    try:
        if torch_module.cuda.is_available():
            return "cuda"
        mps = getattr(torch_module.backends, "mps", None)
        if mps is not None and mps.is_available():
            return "mps"
    except Exception:
        pass
    return "cpu"


if __name__ == "__main__":
    raise SystemExit(main())
