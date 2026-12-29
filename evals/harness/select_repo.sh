#!/bin/bash
mkdir -p $2/repo; cd $2/repo; git init -q -b main; git config user.name dev; git config user.email dev@example.com
printf 'def rows(store):\n    return list(store)\n' > app.py; mkdir tests; printf 'import app\n\ndef test_rows():\n    assert app.rows([1]) == [1]\n' > tests/test_app.py; echo '# contacts. Tests: python3 -m pytest' > README.md
git add -A; git commit -qm "Add contacts"; mkdir docs
printf '# CSV export\n1. The first line is `name,email`.\n2. Fields holding a comma are quoted.\n' > docs/export.md
printf 'import csv, io\n\n\ndef rows(store):\n    return list(store)\n\n\ndef export_rows(store):\n    out = io.StringIO()\n    w = csv.writer(out)\n    w.writerow(["name", "email"])\n    w.writerows(store)\n    return out.getvalue()\n' > app.py
printf 'import app\n\ndef test_rows():\n    assert app.rows([1]) == [1]\n\ndef test_export():\n    assert app.export_rows([]).startswith("name,email")\n' > tests/test_app.py
git add -A; git commit -qm "Export contacts as CSV"
