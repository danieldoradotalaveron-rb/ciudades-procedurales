import json
from pathlib import Path

import pytest

from src.deliver import ProbeError, check_profile, load_profile, probe


ROOT = Path(__file__).resolve().parents[2]


def compliant_probe():
    return {
        "streams": [
            {
                "codec_type": "video",
                "codec_name": "h264",
                "width": 1080,
                "height": 1920,
                "pix_fmt": "yuv420p",
                "avg_frame_rate": "30/1",
                "color_space": "bt709",
                "color_transfer": "bt709",
                "color_primaries": "bt709",
            },
            {"codec_type": "audio", "codec_name": "aac", "sample_rate": "48000", "channels": 2},
        ],
        "format": {"format_name": "mov,mp4,m4a,3gp,3g2,mj2"},
    }


def test_instagram_profile_accepts_matching_ffprobe_document():
    profile = load_profile(ROOT / "presets/deliver/ig_story_reel.json")
    assert check_profile(compliant_probe(), profile) == []


def test_all_four_profiles_load_and_accept_matching_documents():
    preset_dir = ROOT / "presets/deliver"
    documents = {
        "ig_story_reel": compliant_probe(),
        "tiktok": compliant_probe(),
        "youtube_16x9": compliant_probe(),
        "gif_loop": {
            "streams": [
                {"codec_type": "video", "codec_name": "gif", "pix_fmt": "bgra"}
            ],
            "format": {"format_name": "gif"},
        },
    }
    documents["youtube_16x9"]["streams"][0].update(
        {"width": 1920, "height": 1080, "avg_frame_rate": "60000/1000"}
    )
    for name, document in documents.items():
        profile = load_profile(preset_dir / f"{name}.json")
        assert profile["name"] == name
        assert check_profile(document, profile) == []


def test_profile_reports_localized_mismatches():
    document = compliant_probe()
    document["streams"][0]["width"] = 720
    document["streams"][0]["avg_frame_rate"] = "25/1"
    document["streams"] = document["streams"][:1]
    issues = check_profile(document, ROOT / "presets/deliver/ig_story_reel.json")
    assert {issue.code for issue in issues} == {"video.width", "video.fps", "audio.missing"}
    assert all(issue.severity == "error" for issue in issues)


def test_probe_uses_json_and_reports_subprocess_errors(tmp_path, monkeypatch):
    media = tmp_path / "clip.mp4"
    media.write_bytes(b"not actually media")

    class Completed:
        returncode = 0
        stdout = json.dumps({"streams": [], "format": {}})
        stderr = ""

    monkeypatch.setattr("src.deliver.qc.subprocess.run", lambda *args, **kwargs: Completed())
    result = probe(media)
    assert result["streams"] == []
    assert result["probe_command"][0] == "ffprobe"

    Completed.returncode = 1
    Completed.stderr = "invalid data"
    with pytest.raises(ProbeError, match="invalid data"):
        probe(media)


def test_probe_rejects_json_without_streams(tmp_path, monkeypatch):
    media = tmp_path / "clip.mp4"
    media.write_bytes(b"placeholder")

    class Completed:
        returncode = 0
        stdout = json.dumps({"format": {}})
        stderr = ""

    monkeypatch.setattr("src.deliver.qc.subprocess.run", lambda *args, **kwargs: Completed())
    with pytest.raises(ProbeError, match="no streams array"):
        probe(media)


@pytest.mark.parametrize(
    "profile, message",
    [
        ({"name": "bad", "video": "h264"}, "video must be an object"),
        ({"name": "bad", "video": {"fps": 0}}, "video.fps must be a positive"),
        ({"name": "bad", "video": {"width": 1080.5}}, "video.width must be an integer"),
        ({"name": "bad", "audio": {"required": "yes"}}, "audio.required must be boolean"),
        ({"name": "bad", "format": {"allowed_names": "mp4"}}, "allowed_names must be an array"),
    ],
)
def test_check_profile_rejects_malformed_profiles(profile, message):
    with pytest.raises(ValueError, match=message):
        check_profile(compliant_probe(), profile)


def test_check_profile_rejects_malformed_probe_documents():
    profile = {"name": "video", "video": {"codec_name": "h264"}}
    with pytest.raises(ValueError, match="streams array"):
        check_profile({}, profile)
    with pytest.raises(ValueError, match="format must be an object"):
        check_profile({"streams": [], "format": []}, profile)
    with pytest.raises(ValueError, match="probe result must be an object"):
        check_profile([], profile)
