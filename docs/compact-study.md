# Fixed-model recall and checked reachability study

Base d65a7d5. Freeze before measurement. Use the existing CPU environment and
original generated inputs only. No new training budget beyond refitting the
five archived role seeds, 100 updates each. Retain the original model and
solver as references. Keep failed trials and distinguish follow-up experiments.

## Recall

For the fixed two-role, eight-key, eight-output recall task compare

1. Original 16 by 16 state per role.
2. Left multiplication by the final linear layer, 8 by 16 per role.
3. Also project onto the eight possible queries, 8 by 8 per role.

Keep output bias outside recurrence. Require identical class decisions,
finite outputs and absolute logit discrepancy at most 1e-4. Report actual
worst error, including failures. No certification outside measured inputs.
Use new generator seeds 700000 + 10 * fit seed + condition index, 128
episodes each for IID, held, swap, random labels, long, 128 writes,
512 writes and repeated overwrites. Fixed CPU thread, float32, same fitted
weights. Check every output class, no retuning. Compare the exact dictionary
where latest write is the task. Measure construction, retained model bytes,
state bytes per stream, wall time at batch 1 and 128 for 8 and 128 writes,
median and p95 after warmup (11 paired repeats per seed, rotate order).
Count tensor storage separately from transient workspace and process peak.
Prefer smaller state when output conditions hold, total retained tensor
storage falls and median batch time improves by >=10% in each workload.
Independent repetition before use. No change to training, language model,
adaptive outputs, history or proof checker.

## Inference

On the exact eight-person parent graph, compare direct full Horn search
with a query-directed shortest witness and independent root verification.
Test all queries on all three-person graphs, all eight-person queries on
fresh fixed sparse, dense, cyclic, disconnected and empty graphs and
withdrawals. Include self-reachability via nonempty cycles. Reject schema
changes and invalid budgets. No answer on truncated negative search.
Use an independent closure oracle. Require zero wrong status or false
acceptance at sufficient budgets. Compare proof nodes, attempts (different
units), checks, paired p50/p95 wall time with construction costs and recheck
over the 20 integration inputs and larger graph suite. Keep as a separate
API if budget semantics differ. A speed claim requires >=10% median savings
in both suites and unchanged outcomes. No general Horn or OS resource claim.

## 記憶の測定結果

計画 a45e8e6、測定 fc08bb1。入力局所のキーを行とする行列 K、読み出し
重み W、役割別状態 S に対し、T = W S Kᵀ を保持する。キー i で書くと
T ← T + β (Wv − T[:,i]) (KKᵀ)[i,:]。照会時は列を選んで出力バイアスを
一度だけ加える。実数演算では積の結合性と更新の線形性から帰納的に一致する。
ペイロードも線形なので入力のアドレス成分と値成分の射影を別々に保存できる。
学習後に重みやキー集合が変われば再変換する。非線形の読み出し、未知キー、
中間特徴や勾配を必要とする処理には適用しない。

5 学習シード × 8 条件 × 128 系列で両射影とも最大ロジット差は 2.87e-6 未満、
予測変更 0 件。判定は同じ重みでの差であり正答率の改善を意味しない。
以下は 55 回の中央値 / 95 パーセンタイル（ms）。変換と学習は別計上。

|バッチ × 書込数|元モデル|出力のみ|出力とキー|
|---|---|---|---|
|1 × 8|1.56 / 2.36|1.40 / 2.12|1.15 / 1.76|
|1 × 128|19.60 / 25.12|18.43 / 23.70|15.51 / 19.71|
|128 × 8|4.17 / 5.72|2.45 / 3.41|1.81 / 2.60|
|128 × 128|56.48 / 74.03|32.15 / 41.66|22.85 / 32.21|

元モデル、出力のみ、出力とキーの順に固定テンソルは 4004、1824、1568 バイト、
系列ごとの再帰状態は 2048、1024、512 バイト。変換後に元モデルを解放した場合の
数値で、Python オブジェクト、一時領域、入力全体、プロセス RSS を含まない。
同一機の別担当の再試験で出力とキーの射影は 4 条件の中央値を 22.95–60.27%
短縮し、変換中央値は 0.72 ms。短い単発処理は変換費を回収できない。
出力のみの方式は単系列 128 書込で 10% に届かなかった。

**追試と反例**　別担当の追加試験 175,440 件では、書き込まれていないキーの
照会で出力とキーの射影が 1 件だけ予測を逆転した。元の上位差は約 2.24e-8。
出力のみでは逆転なし。書込済みキーを照会する追加 655,360 件では両方式で
逆転なし、上位差 2e-4 以下は各 6 件。未書込を含む無条件の置換は不採用。

繰り返し使う固定想起モデルに限り `CompactRecall(model.eval()).predict(ids, values)`
を試験用に提供する。反例を受けて追加したこの API は書込履歴がない場合と
上位差が許容差の 2 倍以下の場合に -1（棄権）を返す。測定した時間はガード前の
生ロジット計算で、この選択的な判定の費用や品質を含まない。
推論案内では `neural_rank` に変換済みモデルを渡すと 16 通りの照会を一括で読む。
この追加経路の総時間は上表に含めない。順位は探索の補助だけに使う。
厳密な最新値を求める場合は辞書、証明では検査付き直接探索を維持する。
浮動小数点での全入力一致や僅差の判定を保証しない。

再現は [Phase 5](phase5.md) の任意学習環境で、クリーンなルートから
`python -m reproduction.compact_study reproduced/new-compact.jsonl`。
保存結果の再集計は `python -m reproduction.check_compact`。

## 探索の第 2 試験計画

初回 a23b772 はグラフ試験の中央値が全探索 5.944 ms、逆探索 4.563 ms。
プロファイルで規則の検証・直列化が繰り返されていた。検証済みの不変規則と
正準 JSON の末尾を共有し、同一入力で両経路を再測定する。初期化費は別記。
初回の全照会で版識別子、答え、検査結果が一致し、既存の再現試験に通ること。
同じ規則の参照でない場合は再検証する。事実・版の検証や証明検査は省略しない。
