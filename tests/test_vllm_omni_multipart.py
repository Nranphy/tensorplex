"""Unit tests for vLLM-Omni video multipart/form-data payload conversion."""

from __future__ import annotations

import base64

from engines.vllm_omni.runner import build_video_multipart


def test_build_video_multipart_maps_image_and_last_image() -> None:
    png_bytes = b"\x89PNG\r\n\x1a\nfakepng"
    b64 = base64.b64encode(png_bytes).decode("ascii")

    data, files = build_video_multipart(
        {
            "prompt": "a cat running",
            "fps": 24,
            "seconds": 5,
            "image": f"data:image/png;base64,{b64}",
            "last_image": f"data:image/jpeg;base64,{b64}",
        }
    )

    assert data["prompt"] == "a cat running"
    assert data["fps"] == "24"
    assert data["seconds"] == "5"
    assert "image" not in data

    file_map = {field: upload for field, upload in files}
    assert "input_reference" in file_map
    assert file_map["input_reference"] == ("input_reference.png", png_bytes, "image/png")
    assert "last_image" in file_map
    assert file_map["last_image"] == ("last_image.jpg", png_bytes, "image/jpeg")
