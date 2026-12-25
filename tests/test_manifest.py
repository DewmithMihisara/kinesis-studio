import pytest

from lib import graphs
from lib import manifest as M


def test_frames_are_valid_and_cover_the_audio():
    for s in (0.5, 1.9, 2.0, 3.33, 4.4):
        n = M.frames_for(s)
        assert (n - 1) % 4 == 0 and n / 16 >= s + M.PAD


def test_long_line_is_refused():
    with pytest.raises(ValueError):
        M.frames_for(4.6)


def test_changed_input_is_not_current(tmp_path):
    f = tmp_path / "a.wav"
    f.write_bytes(b"x")
    M.mark(f, M.fingerprint("hello"))
    assert M.current(f, M.fingerprint("hello"))
    assert not M.current(f, M.fingerprint("hello!"))


def test_pilot_manifest_loads():
    assert [s["id"] for s in M.load("episode_01")["shots"]] == ["s01", "s02", "s03"]


def test_talk_windows_cover_the_line():
    for frames in range(1, 400):
        w = graphs.talk_windows(frames)
        total = w[0] + sum(n - graphs.TALK_OVERLAP for n in w[1:])
        assert total >= frames and all(n <= 81 and n % 4 == 1 and n > 0 for n in w)
        assert all(n > graphs.TALK_OVERLAP for n in w[1:])
