#!/usr/bin/env python3
"""Archive the manager's original CLI diagnostics and development trials.

Independent suites are published separately. This never changes a score.
"""
import argparse
import hashlib
import json
import lzma
from pathlib import Path
import tarfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    archive = args.output / 'runtime-study.tar.xz'
    if archive.exists():
        raise SystemExit('refusing to overwrite an existing archive')
    rows = []
    with tarfile.open(archive, 'w:xz', preset=6) as target:
        for root_name in ('evidence', 'runtime-audit'):
            root = args.workspace / root_name
            for path in sorted(root.rglob('*')):
                relative = path.relative_to(root)
                if '.git' in relative.parts or '__pycache__' in relative.parts:
                    continue
                if root_name == 'evidence' and relative.parts[0] in ('runtime-state', 'tmp'):
                    continue
                if path.is_dir() and not path.is_symlink():
                    continue
                info = target.gettarinfo(str(path), arcname=root_name + '/' + relative.as_posix())
                info.uid = info.gid = 0
                info.uname = info.gname = ''
                info.mtime = 0
                row = {'path': info.name, 'bytes': info.size, 'link': info.linkname or None}
                if info.isfile():
                    data = path.read_bytes()
                    row['sha256'] = hashlib.sha256(data).hexdigest()
                    with path.open('rb') as stream:
                        target.addfile(info, stream)
                else:
                    target.addfile(info)
                rows.append(row)
    with tarfile.open(archive, 'r:xz') as saved:
        members = {m.name: m for m in saved.getmembers()}
        if len(members) != len(rows):
            raise RuntimeError('archive member count changed')
        for row in rows:
            member = members[row['path']]
            if row['link']:
                assert member.linkname == row['link']
            else:
                data = saved.extractfile(member).read()
                assert len(data) == row['bytes'] and hashlib.sha256(data).hexdigest() == row['sha256']
    (args.output / 'runtime-study-inventory.json').write_text(json.dumps({
        'files': rows, 'all_members_verified': True,
        'excluded': ['ephemeral port/temp registry', 'fixture .git directories', '__pycache__'],
        'note': 'Fixture builders recreate Git state. Independent qualification archives are separate.'}, indent=2) + '\n')
    compressed = []
    for path in sorted(args.output.glob('*results.json')):
        raw = path.read_bytes()
        packed = path.with_suffix(path.suffix + '.xz')
        packed.write_bytes(lzma.compress(raw, preset=6))
        assert lzma.decompress(packed.read_bytes()) == raw
        compressed.append({'file': packed.name, 'decoded_bytes': len(raw),
                           'decoded_sha256': hashlib.sha256(raw).hexdigest()})
        path.unlink()
    (args.output / 'result-compression.json').write_text(json.dumps(compressed, indent=2) + '\n')
    print(json.dumps({'archive_bytes': archive.stat().st_size, 'members': len(rows),
                      'all_members_verified': True, 'compressed_result_files': len(compressed)}))


if __name__ == '__main__':
    main()
