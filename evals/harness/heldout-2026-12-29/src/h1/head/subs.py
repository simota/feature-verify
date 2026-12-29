"""Read, change and write SubRip (.srt) subtitle files."""
import argparse
import re
import sys
from dataclasses import dataclass, replace
from pathlib import Path

TIME = re.compile(r"(\d{2,}):([0-5]\d):([0-5]\d),(\d{3})")


class SubtitleError(ValueError):
    """The subtitle file, or what was asked of it, makes no sense."""


@dataclass(frozen=True)
class Cue:
    number: int
    start: int  # milliseconds
    end: int
    text: str


def parse_time(value):
    match = TIME.fullmatch(value.strip())
    if not match:
        raise SubtitleError(f"not a time (HH:MM:SS,mmm): {value!r}")
    hours, minutes, seconds, millis = map(int, match.groups())
    return ((hours * 60 + minutes) * 60 + seconds) * 1000 + millis


def format_time(value):
    seconds, millis = divmod(value, 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02},{millis:03}"


def parse(content):
    cues = []
    for block in re.split(r"\n[ \t]*\n+", content.strip("\n")):
        if not block.strip():
            continue
        lines = block.split("\n")
        if len(lines) < 2 or not lines[0].strip().isdigit() or "-->" not in lines[1]:
            raise SubtitleError(f"not a cue: {block!r}")
        start, end = map(parse_time, lines[1].split("-->", 1))
        if end <= start:
            raise SubtitleError(f"cue {lines[0]} must end later than it starts")
        cues.append(Cue(int(lines[0]), start, end, "\n".join(lines[2:])))
    return cues


def render(cues):
    return "\n".join(
        f"{cue.number}\n{format_time(cue.start)} --> {format_time(cue.end)}\n{cue.text}\n"
        for cue in cues
    )


def shift(cues, by):
    moved = [replace(cue, start=cue.start + by, end=cue.end + by) for cue in cues]
    if any(cue.start < 0 for cue in moved):
        raise SubtitleError("a cue would start before 00:00:00,000")
    return moved


def split(cues, at):
    """Return the cues before `at` and the cues after it, as two files' worth."""
    ordered = sorted(cues, key=lambda cue: cue.start)
    first = [replace(cue, end=min(cue.end, at)) for cue in ordered if cue.start < at]
    second = [
        replace(cue, start=max(cue.start, at) - at, end=cue.end - at)
        for cue in ordered
        if cue.end > at
    ]
    return renumber(first), renumber(second)


def renumber(cues):
    return [replace(cue, number=number) for number, cue in enumerate(cues, 1)]


def split_file(path, at):
    path = Path(path)
    parts = split(read_file(path), at)
    for number, cues in enumerate(parts, 1):
        if not cues:
            raise SubtitleError(f"part {number} would have no cues, nothing written")
    for number, cues in enumerate(parts, 1):
        target = path.with_name(f"{path.stem}.part{number}.srt")
        target.write_text(render(cues), encoding="utf-8")
        print(target)


def read_file(path):
    return parse(Path(path).read_text(encoding="utf-8-sig"))


def main(argv=None):
    parser = argparse.ArgumentParser(prog="subs")
    commands = parser.add_subparsers(dest="command", required=True)
    shift_command = commands.add_parser("shift", help="move every cue")
    shift_command.add_argument("file")
    shift_command.add_argument("--by", type=int, required=True, metavar="MS")
    split_command = commands.add_parser("split", help="cut a file into two parts")
    split_command.add_argument("file")
    split_command.add_argument("--at", required=True, metavar="HH:MM:SS,mmm")
    args = parser.parse_args(argv)
    try:
        if args.command == "split":
            split_file(args.file, parse_time(args.at))
        else:
            print(render(shift(read_file(args.file), args.by)), end="")
    except (SubtitleError, OSError) as error:
        print(f"subs: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
