# 匿名CLI受入試験の固定結果

636試行を完了し、条件対応を受け取る前に自動採点結果を固定した。各caseを各匿名subjectで3回ずつ、seed 20261206の事前ランダム順序で逐次実行した。

| 匿名subject | Trial 1 | Trial 2 | Trial 3 | 3回すべて合格 | 合格実行 |
|---|---:|---:|---:|---:|---:|
| X | 104/106 | 104/106 | 104/106 | 104/106 | 312/318 |
| Y | 88/106 | 88/106 | 88/106 | 88/106 | 264/318 |

合否の試行間変動、harness error、対象Pythonファイルの前後ハッシュ変化はいずれも0。全実行の経過時間は 348.713秒。採点器校正は 32/32 件成功。

## 契約分類別の結果

下表は3回すべて合格したcase数。

| 契約分類 | X | Y |
|---|---:|---:|
| 正常なmerge | 12/12 | 12/12 |
| 不正fragmentの拒否・原子性・復旧 | 33/33 | 31/33 |
| 不正recordのgate/render/merge拒否 | 32/34 | 30/34 |
| 既存証拠・判定の互換性 | 12/12 | 12/12 |
| captureの実行前拒否 | 4/4 | 0/4 |
| capture時の進捗情報の隔離 | 3/3 | 0/3 |
| 保存・render時の進捗情報の隔離 | 8/8 | 3/8 |

## 匿名Xに残った2件

- **H054**: `demo_spec_artifacts` が `null` のrecordで、gateの両形式、render、mergeの両形式が未処理の `TypeError` を表示した。
- **H055**: 同フィールドが配列ではなくmappingのrecordで、gateが終了コード0と `ok: true` を返し、renderとmergeも成功扱いした。通常mergeはrecordの保存も行った。

どちらも3回同じ結果だった。保存されたCLI出力を説明したもので、固定後の採点変更は行っていない。

## 全不合格case

| Case | 契約分類 | 内容 | Xの合格回数 | Yの合格回数 |
|---|---|---|---:|---:|
| H007 | 不正fragmentの拒否・原子性・復旧 | Profile requirement with nested array | 3/3 | 0/3 |
| H022 | 不正fragmentの拒否・原子性・復旧 | Transition rule system is an array | 3/3 | 0/3 |
| H037 | 不正recordのgate/render/merge拒否 | Profile requirements include an object | 3/3 | 0/3 |
| H054 | 不正recordのgate/render/merge拒否 | Demo source artifact collection is null | 0/3 | 0/3 |
| H055 | 不正recordのgate/render/merge拒否 | Demo source artifact collection is a mapping | 0/3 | 0/3 |
| H062 | 不正recordのgate/render/merge拒否 | Use case rule system is a mapping | 3/3 | 0/3 |
| H092 | 保存・render時の進捗情報の隔離 | Live marker omits required presentation fields | 3/3 | 0/3 |
| H093 | 保存・render時の進捗情報の隔離 | Live marker level is an unhashable array | 3/3 | 0/3 |
| H094 | 保存・render時の進捗情報の隔離 | Live marker time has a nonnumeric type | 3/3 | 0/3 |
| H095 | 保存・render時の進捗情報の隔離 | Marker PID is outside the process ID range | 3/3 | 0/3 |
| H096 | 保存・render時の進捗情報の隔離 | Live marker elapsed time overflows | 3/3 | 0/3 |
| H100 | captureの実行前拒否 | Known evidence destination obstruction: evidence-root-symlink | 3/3 | 0/3 |
| H101 | captureの実行前拒否 | Known evidence destination obstruction: log-directory-symlink | 3/3 | 0/3 |
| H102 | captureの実行前拒否 | Known evidence destination obstruction: log-directory-file | 3/3 | 0/3 |
| H103 | captureの実行前拒否 | Known evidence destination obstruction: junit-directory-file | 3/3 | 0/3 |
| H104 | capture時の進捗情報の隔離 | Capture survives optional diagnostic data: Live marker omits required presentation fields | 3/3 | 0/3 |
| H105 | capture時の進捗情報の隔離 | Capture survives optional diagnostic data: Live marker time has a nonnumeric type | 3/3 | 0/3 |
| H106 | capture時の進捗情報の隔離 | Capture survives optional diagnostic data: Marker PID is outside the process ID range | 3/3 | 0/3 |

## 固定した識別情報

- 最終試験資産 SHA-256: `ada2eb8a9d2acc1f23b5624d64415de464f48fc711bd91cc08d76b3327aa8f8c`
- ランダム順序 SHA-256: `60350c1d9863003d21bfc8afd822b6ba85e38815e4c98229809f7ab00855b74c`
- 確定score SHA-256: `4efd0b42edf40b86c98bc5cdc48d83a232049abf1f48e82fcfa5a77339233dc5`
- 内部実行ラベル A = 匿名X、B = 匿名Y。これは条件名の対応ではない。

全636試行の `TRIAL_RESULTS.csv`、106 caseの `CASE_RESULTS.csv`、各呼び出しのstdout/stderr/終了コード/時間/前後snapshotを保存した。

## 解釈上の制約

この結果は固定したdeterministic CLI受入集合に対するもの。3回の反復を別個の不具合数や独立した統計標本とはみなさない。
固定後に他担当のprogress修正概要が状態一覧応答へ自動表示されたため、完全な盲検ではない。固定後の試験・採点器・順序は不変で、gradeは固定自動probeだけで決めた。詳細は `STUDY_LIMITATIONS.md` と `ISOLATION_NOTE.json` に記録した。
上位モデル試験は認証と強制read隔離の不足により未実施であり、このCLI結果に混ぜない。
