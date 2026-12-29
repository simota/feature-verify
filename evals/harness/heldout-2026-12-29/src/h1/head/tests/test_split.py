import pytest

import subs


def srt(*cues):
    """Build a file from (number, start, end, text) with times in HH:MM:SS,mmm."""
    return "\n".join(f"{n}\n{start} --> {end}\n{text}\n" for n, start, end, text in cues)


@pytest.fixture
def split(tmp_path):
    def run(content, at="00:00:10,000"):
        path = tmp_path / "talk.srt"
        path.write_text(content)
        status = subs.main(["split", str(path), "--at", at])
        assert path.read_text() == content
        parts = [tmp_path / "talk.part1.srt", tmp_path / "talk.part2.srt"]
        return status, [part.read_text() if part.exists() else None for part in parts]

    return run


def test_cues_that_touch_the_split_time_go_to_one_part_only(split):
    status, parts = split(srt(
        (1, "00:00:01,000", "00:00:02,000", "early"),
        (2, "00:00:08,000", "00:00:10,000", "ends at the split"),
        (3, "00:00:10,000", "00:00:12,000", "starts at the split"),
        (4, "00:00:15,000", "00:00:16,000", "late"),
    ))
    assert status == 0
    assert parts[0] == srt(
        (1, "00:00:01,000", "00:00:02,000", "early"),
        (2, "00:00:08,000", "00:00:10,000", "ends at the split"),
    )
    assert parts[1] == srt(
        (1, "00:00:00,000", "00:00:02,000", "starts at the split"),
        (2, "00:00:05,000", "00:00:06,000", "late"),
    )


def test_a_cue_across_the_split_time_is_cut_in_two(split):
    _, parts = split(srt((1, "00:00:09,999", "00:00:10,001", "first line\nsecond line")))
    assert parts[0] == srt((1, "00:00:09,999", "00:00:10,000", "first line\nsecond line"))
    assert parts[1] == srt((1, "00:00:00,000", "00:00:00,001", "first line\nsecond line"))


def test_times_in_part_two_count_from_the_split(split):
    _, parts = split(srt(
        (1, "00:29:58,000", "00:30:04,500", "across"),
        (2, "01:31:02,250", "01:31:03,125", "an hour on"),
    ), at="00:30:00,000")
    assert parts[1] == srt(
        (1, "00:00:00,000", "00:00:04,500", "across"),
        (2, "01:01:02,250", "01:01:03,125", "an hour on"),
    )


def test_each_part_is_sorted_and_numbered_from_one(split):
    _, parts = split(srt(
        (40, "00:00:10,000", "00:00:13,000", "at the split"),
        (12, "00:00:12,000", "00:00:13,000", "z, same start, first in file"),
        (7, "00:00:12,000", "00:00:12,500", "a, same start, second in file"),
        (3, "00:00:05,000", "00:00:06,000", "z, tie, first in file"),
        (2, "00:00:05,000", "00:00:05,500", "a, tie, second in file"),
        (9, "00:00:09,000", "00:00:11,000", "across"),
        (1, "00:00:01,000", "00:00:02,000", "earliest"),
    ))
    assert parts[0] == srt(
        (1, "00:00:01,000", "00:00:02,000", "earliest"),
        (2, "00:00:05,000", "00:00:06,000", "z, tie, first in file"),
        (3, "00:00:05,000", "00:00:05,500", "a, tie, second in file"),
        (4, "00:00:09,000", "00:00:10,000", "across"),
    )
    assert parts[1] == srt(
        (1, "00:00:00,000", "00:00:01,000", "across"),
        (2, "00:00:00,000", "00:00:03,000", "at the split"),
        (3, "00:00:02,000", "00:00:03,000", "z, same start, first in file"),
        (4, "00:00:02,000", "00:00:02,500", "a, same start, second in file"),
    )


@pytest.mark.parametrize("at, empty_part", [("00:00:03,000", 1), ("00:00:05,000", 2)])
def test_nothing_is_written_when_a_part_would_be_empty(split, tmp_path, capsys, at, empty_part):
    content = srt((1, "00:00:03,000", "00:00:05,000", "only cue"))
    assert split(content, at) == (2, [None, None])
    captured = capsys.readouterr()
    assert f"part {empty_part}" in captured.err
    assert captured.out == ""

    for number in (1, 2):
        (tmp_path / f"talk.part{number}.srt").write_text("from an earlier run")
    assert split(content, at) == (2, ["from an earlier run"] * 2)
