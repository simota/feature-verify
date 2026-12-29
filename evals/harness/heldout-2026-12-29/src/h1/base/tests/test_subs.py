import pytest

import subs

SAMPLE = """1
00:00:01,000 --> 00:00:02,500
Hello.

2
00:00:03,000 --> 00:00:04,000
Two
lines.
"""


def test_parse_and_render_give_back_the_same_file():
    assert subs.render(subs.parse(SAMPLE)) == SAMPLE


def test_times():
    assert subs.parse_time("01:02:03,004") == 3723004
    assert subs.format_time(3723004) == "01:02:03,004"


def test_a_cue_must_end_later_than_it_starts():
    with pytest.raises(subs.SubtitleError):
        subs.parse("1\n00:00:01,000 --> 00:00:01,000\nx\n")


def test_shift_command_prints_moved_cues(tmp_path, capsys):
    path = tmp_path / "talk.srt"
    path.write_text(SAMPLE)
    assert subs.main(["shift", str(path), "--by", "1500"]) == 0
    assert "00:00:02,500 --> 00:00:04,000\nHello." in capsys.readouterr().out


def test_shift_refuses_to_go_below_zero(tmp_path, capsys):
    path = tmp_path / "talk.srt"
    path.write_text(SAMPLE)
    assert subs.main(["shift", str(path), "--by", "-1001"]) == 2
    assert "before 00:00:00,000" in capsys.readouterr().err
