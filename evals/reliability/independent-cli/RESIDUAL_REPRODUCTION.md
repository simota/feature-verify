# 残った2件の再現情報

この資料はscore固定と条件開示の後に、保存された入力とCLI出力から作成した。
対象ソースの追加閲覧、試験の変更、再採点は行っていない。

## 共通する入力位置

`assets/cases.json` の `H054` と `H055` が完全なrecord入力を保持する。
基本fixtureは、head側のpassing JUnitとbase側のfailing JUnitをhashed evidenceとして持つもの。
問題のrunには以下のdemo metadataが存在する。

```json
{
  "demo": {
    "run_token": "fixed-token",
    "plans_sha256": "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd"
  },
  "demo_spec": ["demo.py"]
}
```

## H054: collectionがnull

追加された値は次のとおり。

```json
{"demo_spec_artifacts": null}
```

gate text、gate JSON、render、merge --dry-run、通常mergeの全てで、3回とも終了コード1と未処理のTypeErrorを観測した。
tracebackには `len(run.get("demo_spec_artifacts", []))` の評価で `NoneType` に長さがない旨が表示されている。
このため、説明付きの通常拒否という契約を満たしていない。

## H055: collectionがmapping

追加された値は次のとおり。

```json
{"demo_spec_artifacts": {"ART-099": "not an array"}}
```

5種類の入口すべてが、3回とも終了コード0だった。
gate JSONは `ok: true` かつ criterionのcomputed/effectiveが `Verified`。
通常mergeは空fragmentを受理してrecordを書き直した。

配列とmappingを長さやiterationだけで扱うと区別できない、という入力境界の不備に一致する。
これは保存された出力と基準仕様からの診断であり、採点を変更する理由には使っていない。

## 既知の回帰試験としての再実行

今回のscoreは固定済み。今後の修正確認では、リポジトリrootを指定して以下を実行できる。

```sh
python3 run_suite.py --target /absolute/path/to/feature-verify --label known-regression-new-candidate --trials 3 --only H054,H055
```

この再実行は既知の回帰確認であり、次回の独立holdout結果には含めない。
