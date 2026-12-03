# 検証条件の同一性を守る — 実装前の固定条件

作成日: 2026-12-04 (Asia/Tokyo)。このファイルはruntimeの変更前に記録する。

## 到達目標と対象

具体的なA〜Dの指定がない依頼を、証拠から判定する本リポジトリの中心契約に
即して具体化した。目標は、PLANで固定した数値予算と証明対象を、表現上の
同一視によって弱め、別の条件でVerifiedにできる二つの経路を閉じること。

| 項目 | 固定する内容 |
|---|---|
| 到達目標 | 固定budgetの再送を受理する場合、全数値フィールドの記録上の十進数値と全非数値フィールドを保つ。引用・escape・コメント・quoted identifier・layout依存構文・未対応checkerの異なる命題文字列は、空白正規化だけでは一致させない |
| 対象 | record.pyのbudget更新、vrecord.pyのproof report比較、capture→merge→保存/復元→evaluateの経路。入力は既存validatorが許す有限JSON数値、辞書、命題文字列 |
| 基準状態 | main=f6d47362c5e9eb40d5a7f1de0d59eb0e80bf5d8c、tree=1c1b6ad08d0f40a2231422f5579bda7396d8ddfe。164ファイル全てGit blob hash一致。開始時の利用者差分なし。署名付きcommitを同一SHAで取得した浅いlocal checkoutと、独立baseline worktreeを保持 |
| 維持条件 | Python3.9+標準ライブラリのみ、既存JSON形式、数値の厳密判定、hash検証、failure citation保持、予算先行固定、原子的merge、dry-run無変更、同値な1/1.0等、通常のplain Lean命題の折返し、同一文字列のproof reportを維持 |
| 判定方法 | 修正前の実装で二つの反例を再現。Decimalを独立oracleとした数値生成、意味のある文字列を生成するPBT、有限範囲の全数検査、実captureとmergeの回帰、既存make check。テストの再実行seedと対象ファイルhashを保存 |
| 完成条件 | 二つの反例が最終runtimeで防止され、正例が通る。再送された予算の不変性、拒否時とdry-run時のrecord byte不変、複数fragmentのrollbackを確認。新規検証が旧実装で失敗し最終実装で成功。全既存test/doc checkが同じ最終コードで成功。固定条件のbenchmarkと再集計手順を添付 |
| 未確認事項 | Python3.9実機実行、Lean kernelの実行、任意のcustom Lean syntaxの意味等価、全過去バグのPBT化、UI全操作の網羅は未確認。今後確認できた分だけ結果に更新する |

## 反証可能な主張

**I-BUDGET:** 有効なbudget `B` の再送 `B'` が受理されたなら、metric集合と
各ruleのkey集合は不変、`max_regression` と `limit` の値は
`Decimal(str(value))` で等しく、他の値も不変である。数値表現だけを変える
更新後に同じsamplesの判定が変われば反証。基準反例は
`1.801439850948199e16 == 18014398509481992` がPythonでは真なのに、
前者の記録上の十進数値は18014398509481990であることを利用する。

**I-STATEMENT:** 意味を持つ空白が含まれ得る構文は文字列をそのまま比較し、
異なるものを一致させない。既知の引用、escape、quoted identifier、comment、
layout-sensitive token、Leanで無効な空白、および未対応checkerを対象とする。
基準反例は固定命題 `"a  b" = "a b"` と報告命題 `"a b" = "a b"`。
plain Lean印字のspace/LF/CRLF折返しは互換性対象として残す。
これはLean parser/kernelやcustom notationの意味等価性の証明ではない。

**I-TRANSACTION:** 予算変更を拒否したmergeと成功するdry-runは、保存済み
verification.jsonのbyte列を変えない。複数fragmentの後段で拒否しても前段の
変更は保存されない。対象は通常のfilesystemで完了したCLI呼出しであり、
電源断や任意の外部プロセスの直接書換えはこの主張に含めない。

## 基準実行と実験方針

- Python 3.12.16 / Git 2.56.1 / Linux。比較中は同一環境を使う。
- baseline `make check`: 1039 tests, OK, skipped=1, 221.147秒。
- 最初の環境未設定実行: /tmp不可により363 failures / 12 errors / skipped=1。
  これは保持し、適切なTMPDIRとFEATURE_VERIFY_STATE_DIRを指定した結果と区別する。
- 数値反例: 同一capture済みsamplesでFailed→Verified、merge code=0、artifact問題なし。
- 命題反例: hash付きレポートのcapture→merge→evaluateでVerified。
  checkerは既存test fixtureであり、実Leanが偽命題を証明したという主張ではない。

性能比較は数値budget guardとproof照合helperの固定synthetic workloadで行い、
複数sampleのwall/CPU、別測定のallocationを記録する。高速化率を完成条件に
しない。入力digest、semanticな正例の結果、不正例の拒否数を併記し、意図した
拒否の変更を不一致として隠さない。100倍高速化・コード半減は今回の依頼で
選択されていないため達成条件としない。追加コードを含む物理行数は参考集計。

## 履歴の母集団と形式検証の限界

default branchの到達可能312 commits（85 merge/227 non-merge）、PR82件、通常
issue0件を取得し、parent閉包の欠落0件を確認した。全差分・全reviewを精査して
全バグを分類したわけではない。本作業でPBT対応を示すのは関連する不変条件と
根拠を特定した系列だけとし、「過去の全バグPBT化」とは呼ばない。

全状態・任意入力について機械検査済みの形式証明はこの時点ではない。
有限探索の範囲、反例、回帰、論証、未証明のモデル対応を区別する。
既知のselector曖昧化と同一merge中間状態の仕様判断待ちは変更しない。
