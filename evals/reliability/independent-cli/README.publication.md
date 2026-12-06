# 公開アーカイブの案内

このパッケージはCycle 1の固定済みCLI受入試験の記録です。旧106ケースは以後、既知の回帰試験として扱い、新しい未見評価には数えません。

## アーカイブ

| ファイル | 内容 |
|---|---|
| [qualification-all-trials.tar.xz](qualification-all-trials.tar.xz) | 全636試行の入力、出力、例外、終了コード、所要時間、前後snapshot、固定score |
| [preparation-and-interrupted-runs.tar.xz](preparation-and-interrupted-runs.tar.xz) | 初版資産、準備実行、中断分 |
| [frozen-subject-snapshots.tar.gz](frozen-subject-snapshots.tar.gz) | 評価した2条件の固定snapshot。小さいこのアーカイブの圧縮形式は変更していない |

大きいgzipアーカイブ2本を、既存tarバイト列のままxzへ再圧縮しました。tarの展開・再生成やheader変更は行っていません。
元gzipとxzをそれぞれ最後まで解凍し、tar全体のSHA-256とバイト数が一致することを確認しています。

- [COMPRESSION.json](COMPRESSION.json): 圧縮形式だけを変更した記録、圧縮前後のサイズとhash、解凍tarの同一性。
- [PUBLICATION_MANIFEST.json](PUBLICATION_MANIFEST.json): 現在の出版形式に対応したファイルmanifest。
- [PUBLICATION_MANIFEST.original.json](PUBLICATION_MANIFEST.original.json): gzip版の元manifestをバイト単位で保持したもの。

採点、入力、観測出力、試験・採点器、実行順序、固定scoreは変更していません。
元のprivateパッケージにはgzipと旧manifestを保持しています。

[README.md](README.md)は封印された試験資産の一部なので、元の内容を維持しています。この公開向けREADMEに現在のarchive参照を分離し、封印確認を引き続き実行できるようにしています。
