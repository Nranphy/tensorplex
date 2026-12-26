"""Unit tests for vLLM-Omni video multipart/form-data payload conversion."""

from __future__ import annotations

import base64
import os
import threading
import time

from engines.vllm_omni.runner import VLLMOmniRunner, build_video_multipart, parse_tqdm_progress
from serving.core.config import Settings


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


def test_parse_tqdm_progress_ignores_partial_eta() -> None:
    assert parse_tqdm_progress("  2%|▏         | 1/50 [00:15<12:1") is None
    parsed = parse_tqdm_progress("  2%|▏         | 1/50 [00:15<12:15, 15.00s/it]")
    assert parsed == {
        "stage": "denoising",
        "percent": 2,
        "step": 1,
        "total_steps": 50,
        "elapsed": "00:15",
        "eta": "12:15",
    }


def test_drain_stderr_emits_small_tqdm_chunks_immediately() -> None:
    runner = VLLMOmniRunner(Settings())
    received: list[dict] = []
    event_step1 = threading.Event()
    event_step2 = threading.Event()

    def on_progress(data: dict) -> None:
        received.append(data)
        if data.get("step") == 1:
            event_step1.set()
        if data.get("step") == 2:
            event_step2.set()

    with runner._progress_lock:
        runner._active_progress_callbacks[1] = on_progress

    r_fd, w_fd = os.pipe()
    # Test with buffered reader (default Popen) AND small <4096B chunks without trailing newline
    r_stream = os.fdopen(r_fd, "rb")
    reader = threading.Thread(target=runner._drain_stderr, args=(r_stream,), daemon=True)
    reader.start()

    try:
        # Write a single ~46-byte tqdm update with leading \r and NO trailing \r or \n
        os.write(w_fd, b"\r  2%|          | 1/50 [00:15<12:15, 15.00s/it]")
        assert event_step1.wait(timeout=2.0), "step 1 was buffered instead of emitted immediately"

        # Split step 2 across two writes mid-ETA to verify partial chunk safety
        os.write(w_fd, b"\r  4%|          | 2/50 [00:30<12:0")
        time.sleep(0.05)
        assert not event_step2.is_set()
        os.write(w_fd, b"0, 15.00s/it]")
        assert event_step2.wait(timeout=2.0), "step 2 was not emitted after ETA completed"
    finally:
        os.close(w_fd)
        reader.join(timeout=2.0)

    assert [item["step"] for item in received] == [1, 2]
    assert received[0]["eta"] == "12:15"
    assert received[1]["eta"] == "12:00"
