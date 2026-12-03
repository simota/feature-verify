# CIで初めて実行できたUI検査の失敗を閉じる

主目標の数値budget・命題の同一性は変更しない。既存UI workflowの起動設定を
修正した後、実Chromiumで34 passed / 14 failedを観測したため、統合検証を
完了させる追加の対象をここへ固定する。検査やCSPを弱めて成功させない。

| 項目 | 固定条件 |
|---|---|
| 基準 | remote e37c9c2e3ab0497adc376c5355983bd8f3e7e76b、tree fdf42381244a670c698460e06a32417d3359f6ab。UI run 47146332536、artifact 15746411900 |
| 環境 | Chromium 151.0.7922.34 / Playwright 1.62.0 / Ubuntu 24.04 / Python 3.12.16 |
| 反例 | 幅768/721/720/390/320のlight/darkでflow documentが横にはみ出す10件。lightbox desktop/touchがhiddenのまま2件。file reloadの位置確認1件。動画wait_for_functionのCSP拒否1件 |
| 到達目標 | 同じ48 browser checksを全て実行して失敗0。主目標の21生成・回帰、全make checkも同じ最終runtimeで成功 |
| 維持条件 | 図の全情報と図内部の横スクロール。画像の拡大、Escape/戻る/フォーカス復帰、touch、非JS。file reloadの読み位置・focus・pause保持。動画の実時間進行・pause・実decode。CSP、権限、48検査のアサーションは削除・緩和しない |
| 切り分け | before/after生成HTMLとbase sourceを比較し、既存製品バグと検査プログラムの不備を分ける。変化するDOM/CSS/操作時刻を対象に修正 |
| 検証方法 | 元のfailure log・観測JSON・source hashを保存。既存48操作を新しい最終headでCI再実行。個別selectorや待機を変える場合も検査するユーザー契約を保持 |
| 未確認 | ローカルChromiumはwrapperのみで実行ファイルがなく起動不可。CIの実操作が判定基準。ブラウザー全種、読み上げ、人によるユーザーテストは対象外のまま |

UI起動設定とこのUI検査の発見は、主目標2件のPBT件数へ加算しない。
数値・proofの生成器、基準、seed、benchmark workloadも維持する。

証拠: [失敗run](https://github.com/simota/feature-verify/actions/runs/47146332536)、
[artifact](https://github.com/simota/feature-verify/actions/runs/47146332536/artifacts/15746411900)。
