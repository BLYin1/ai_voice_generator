"""Keep the Windows bundle small without restricting personal recordings."""
import hashlib
import json
from pathlib import Path

from mlx_indextts import webui


ROOT = Path(__file__).resolve().parents[1]
FILENAMES = ["温暖少女.mp3", "温暖闺蜜.mp3", "voice_01.wav"]


def test_no_voice_downloads_and_exact_packaged_files():
    assets = json.loads((ROOT / "windows/assets.json").read_text("utf8"))
    clips = json.loads((ROOT / "windows/samples.json").read_text("utf8"))
    assert all(item["path"].startswith("models/") for item in assets)
    assert [Path(item["path"]).name for item in clips] == FILENAMES
    assert [item[1] for item in webui.SAMPLES.values()] == FILENAMES
    for item in clips:
        data = (ROOT / item["path"]).read_bytes()
        assert len(data) == item["size"]
        assert hashlib.sha256(data).hexdigest() == item["sha256"]


def test_upgrade_ignores_old_samples_but_preserves_personal_library(tmp_path, monkeypatch):
    monkeypatch.setattr(webui, "ASSETS", tmp_path / "static")
    bundled = webui.ASSETS / "samples"
    bundled.mkdir(parents=True)
    for name in FILENAMES + ["voice_02.wav", "旧音色.mp3"]:
        (bundled / name).touch()
    personal = tmp_path / "ref_audios"
    personal.mkdir()
    for i in range(5):
        (personal / f"自定义{i}.wav").touch()
    app = webui.WebUI(tmp_path / "models", tmp_path / "outputs", personal)
    assert [k for k, sample in app.samples.items() if not sample.local] == ["girl", "friend", "voice01"]
    assert sum(sample.local for sample in app.samples.values()) == 5
    app.models["m"] = webui.Model(tmp_path, "2.5", 8, None)
    job = webui.Job("job", "generate", "m", tmp_path / "out.wav")
    for key in ("girl", "friend"):
        path, _ = app.reference({"kind": "preset", "id": key}, job)
        assert path == app.samples[key].path
