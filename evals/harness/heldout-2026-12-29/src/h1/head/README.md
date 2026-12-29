# subs

Small command line tool for SubRip (`.srt`) subtitle files.

    python3 subs.py shift talk.srt --by 1500     # print the file, 1.5 s later
    python3 subs.py split talk.srt --at 00:30:00,000   # see docs/split.md

Run the tests with `python3 -m pytest`.
