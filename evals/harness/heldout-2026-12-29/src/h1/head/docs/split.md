# Splitting a subtitle file

    python3 subs.py split talk.srt --at 00:30:00,000

cuts `talk.srt` at the given time and writes `talk.part1.srt` and
`talk.part2.srt` next to it, replacing files of those names. It is meant for a
video that is itself cut in two at that time. The input file is not changed.
(As everywhere in this tool, every cue in the input must end later than it
starts.)

## Requirements

1. A cue that ends at or before the split time is written only to part 1, with
   its times unchanged. A cue that starts at or after the split time is written
   only to part 2.
2. A cue that starts before the split time and ends after it is written to both
   parts with its full text: in part 1 it ends at the split time, in part 2 it
   starts at `00:00:00,000`.
3. Start and end times in part 2 count from the split time. With a split at
   `00:30:00,000`, a cue ending at `00:30:04,500` ends at `00:00:04,500` in
   part 2.
4. In each part the cues are in the order of their start times in the input
   file, and are numbered 1, 2, 3 and so on, whatever order and numbers the
   input file used. Cues with the same start time in the input file keep the
   order they have there.
5. If either part would have no cues, the command writes neither part (part
   files that already exist stay as they are), prints a message to standard
   error and exits with status 2.
