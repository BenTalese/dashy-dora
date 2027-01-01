"""Piper must write its WAV to a file, never stdout.

The pip-installed Piper rewrites the WAV header after the second sentence. A
pipe can't seek, so it crashed on anything longer than one sentence.
"""
import sys
from pathlib import Path

import pytest

from dora_api.features.tts.tts_synthesize import _run_piper

# Opens its output the way piper-tts 1.2.0 does: one write per sentence.
_FAKE_PIPER = """#!{python}
import sys, wave
target = sys.argv[sys.argv.index("--output_file") + 1]
with wave.open(sys.stdout.buffer if target == "-" else target, "wb") as out:
    out.setnchannels(1)
    out.setsampwidth(2)
    out.setframerate(22050)
    for _ in sys.stdin.read().split(". "):
        out.writeframes(bytes(200))
"""


@pytest.mark.skipif(sys.platform == "win32", reason="the stand-in is a shebang script")
def test__run_piper__speaks_more_than_one_sentence(tmp_path: Path) -> None:
    piper = tmp_path / "piper"
    piper.write_text(_FAKE_PIPER.format(python=sys.executable))
    piper.chmod(0o755)

    wav = _run_piper(str(piper), tmp_path / "voice.onnx", [], "Hi, I'm Dora. Dinner is sorted.")

    assert wav[:4] == b"RIFF"
    assert len(wav) == 44 + 400
