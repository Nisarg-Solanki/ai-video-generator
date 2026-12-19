"""Timeline maths and FFmpeg rendering (real FFmpeg, small outputs)."""
from __future__ import annotations

import numpy as np
import pytest
from PIL import Image

from backend.providers.render.base import AssemblyItem, AssemblySpec, ClipSpec, OverlaySpec
from backend.providers.render.ffmpeg import FFmpegRenderProvider, zoompan_exprs
from backend.providers.tts.base import write_wav
from backend.services.renderer import text_render as tr
from backend.services.renderer.styles import get_style, output_size, resolve_caption_style
from backend.services.renderer.timeline import TimelineInput, compute_timeline
from backend.utils.ffmpeg import probe, run_ffmpeg, sample_frame_rgb, verify_integrity


def test_output_sizes():
    assert output_size("16:9", 720) == (1280, 720)
    assert output_size("9:16", 720) == (720, 1280)
    assert output_size("1:1", 720) == (720, 720)
    assert output_size("16:9", 1080) == (1920, 1080)


def test_timeline_overlaps_and_narration_fits():
    inputs = [TimelineInput("intro"),
              TimelineInput("scene", "a", narration_duration=5.0, transition="fade", transition_duration=0.5),
              TimelineInput("scene", "b", narration_duration=3.0, transition="cut"),
              TimelineInput("scene", "c", narration_duration=4.0, transition="slideleft", transition_duration=0.8,
                            duration_override=9.0),
              TimelineInput("outro", transition="fade", transition_duration=0.6)]
    items, total = compute_timeline(inputs)
    assert items[0].start == 0 and items[0].transition_in == "cut"
    for prev, cur in zip(items, items[1:]):
        assert cur.start == pytest.approx(prev.end - cur.transition_duration, abs=1e-3)
    assert items[2].transition_in == "cut" and items[2].transition_duration == 0
    assert items[3].duration == pytest.approx(9.0)  # override longer than narration needs
    for k, it in enumerate(items):
        if it.kind == "scene":
            t_out = items[k + 1].transition_duration if k + 1 < len(items) else 0
            narration_end = it.narration_offset + it.narration_duration
            assert narration_end <= it.duration - t_out + 1e-6  # never talks over the outgoing transition
    assert total == pytest.approx(items[-1].end)


def test_zoompan_expressions():
    z, x, y = zoompan_exprs("zoom_in", 0.1, 101)
    assert z == "1+0.1000*(on/100)"
    assert zoompan_exprs("pan_right", 0.1, 10)[1].startswith("(iw-iw/zoom)*")
    assert zoompan_exprs("static", 0.1, 10) == ("1", "0", "0")


def test_caption_and_overlay_pngs(tmp_path):
    style = resolve_caption_style("vibrant", {"mode": "word"})
    assert style["uppercase"] is True and style["highlight"]
    cues = [{"start": 0.0, "end": 1.0, "text": "Hello brave world",
             "words": [{"text": "Hello", "start": 0, "end": .3}, {"text": "brave", "start": .3, "end": .6},
                       {"text": "world", "start": .6, "end": 1.0}]}]
    playlist = tr.build_caption_track(cues, 640, 360, style, "en", offset=0.5, clip_duration=2.0, out_dir=tmp_path)
    text = playlist.read_text()
    assert text.count("cap_") == 3 and "duration 0.500" in text  # leading blank until narration starts
    with Image.open(tmp_path / "cap_0001.png") as im:
        assert im.mode == "RGBA" and im.size == (640, 360)
        alpha = np.array(im)[..., 3]
        assert alpha[:150].max() == 0 and alpha[250:].max() > 0  # text sits in the lower part
    ov = tr.render_text_overlay("Key idea", 640, 360, get_style("cinematic"), "en", tmp_path / "ov.png")
    assert ov.exists()


def _image(path, color, size=(800, 600)):
    Image.new("RGB", size, color).save(path)
    return path


def test_render_image_and_video_clips(env, tmp_path):
    r = FFmpegRenderProvider()
    img = _image(tmp_path / "a.jpg", (200, 30, 30))
    clip = r.render_clip(ClipSpec(tmp_path / "a.mp4", 640, 360, 25, 2.0, img, "image", "pan_left", 0.1,
                                  get_style("cinematic")["grade"]))
    info = probe(clip)
    assert (info.width, info.height) == (640, 360) and info.duration == pytest.approx(2.0, abs=0.05)
    assert not info.has_audio
    src = tmp_path / "src.mp4"
    run_ffmpeg(["-f", "lavfi", "-i", "testsrc2=s=320x240:d=1:r=25", "-pix_fmt", "yuv420p", str(src)])
    clip2 = r.render_clip(ClipSpec(tmp_path / "b.mp4", 360, 640, 25, 3.0, src, "video", source_duration=1.0))
    info2 = probe(clip2)
    assert (info2.width, info2.height) == (360, 640) and info2.duration == pytest.approx(3.0, abs=0.05)


def test_assembly_with_transitions_audio_and_subtitles(env, tmp_path):
    r = FFmpegRenderProvider()
    colors = [(220, 20, 20), (20, 200, 20), (20, 20, 220)]
    clips = []
    for i, c in enumerate(colors):
        img = _image(tmp_path / f"{i}.jpg", c)
        ov = tr.render_text_overlay("Title", 640, 360, get_style("minimal"), "en", tmp_path / f"ov{i}.png")
        clips.append(r.render_clip(ClipSpec(tmp_path / f"c{i}.mp4", 640, 360, 25, 3.0, img, "image", "static",
                                            overlays=[OverlaySpec(ov, 0.2, 2.0)])))
    sr = 44100
    write_wav(tmp_path / "a.wav", (0.2 * np.sin(np.arange(int(8.0 * sr)) / sr * 2 * np.pi * 300)).astype(np.float32), sr)
    (tmp_path / "s.srt").write_text("1\n00:00:00,500 --> 00:00:02,000\nHello\n")
    spec = AssemblySpec(items=[AssemblyItem(clips[0], 3.0), AssemblyItem(clips[1], 3.0, "fade", 0.5),
                               AssemblyItem(clips[2], 3.0, "cut", 0.0)],
                        audio_path=tmp_path / "a.wav", out_path=tmp_path / "final.mp4", width=640, height=360,
                        fps=25, total_duration=8.5, srt_path=tmp_path / "s.srt", preset="ultrafast")
    progress = []
    out = r.assemble(spec, on_progress=progress.append)
    info = probe(out)
    assert info.duration == pytest.approx(8.5, abs=0.1)
    assert info.has_audio and info.has_subtitles and info.video_codec == "h264" and info.audio_codec == "aac"
    assert verify_integrity(out) == []
    assert progress and max(progress) > 4
    # order: red, then green (after the 0.5s crossfade), then blue after the hard cut at 5.5s
    centre = lambda t: sample_frame_rgb(out, t)[14:18, 14:18].reshape(-1, 3).mean(axis=0)  # noqa: E731
    assert np.argmax(centre(1.0)) == 0 and np.argmax(centre(4.0)) == 1 and np.argmax(centre(7.0)) == 2


def test_headline_moves_to_lower_third_when_captions_are_on_top(tmp_path):
    from PIL import Image

    from backend.services.renderer import text_render as tr
    from backend.services.renderer.styles import STYLES

    style = {**STYLES["minimal"], "font": STYLES["minimal"].get("font", "")}
    top = tr.render_text_overlay("Light bends in raindrops", 1280, 720, style, "en", tmp_path / "top.png")
    low = tr.render_text_overlay("Light bends in raindrops", 1280, 720, style, "en", tmp_path / "low.png", position="lower")
    top_box = Image.open(top).getchannel("A").getbbox()
    low_box = Image.open(low).getchannel("A").getbbox()
    assert top_box[3] < 720 * 0.3            # headline in the top band (where top captions sit at 15%)...
    assert low_box[1] > 720 * 0.45 and low_box[3] < 720 * 0.7  # ...or in the lower third, clear of them
