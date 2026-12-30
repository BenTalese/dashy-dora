"""Voice links must name an exact upstream commit.

The checksums are fixed, but the upstream repo retrains voices in place on
`main`, so a link to a branch starts failing its checksum without any change
here (FU-1012).
"""
import re

import pytest

from dora_api.features.tts.voice_catalog import VOICE_CATALOG, VoiceDef


@pytest.mark.parametrize("voice", VOICE_CATALOG, ids=lambda v: v.id)
def test__voice_urls__name_an_exact_commit(voice: VoiceDef) -> None:
    pinned = re.compile(r"/resolve/[0-9a-f]{40}/")
    assert pinned.search(voice.onnx_url)
    assert pinned.search(voice.json_url)
