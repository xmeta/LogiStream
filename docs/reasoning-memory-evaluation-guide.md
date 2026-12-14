# 推論と記憶の改善7案：接続図と比較条件

[着手順は #123](https://github.com/xmeta/LogiStream/issues/123) を参照してください。R-A〜R-G は案の識別子で、矢印はデータの流れです。実装順や採用を示しません。

```text
規則・事実の固定版と照会
  → R-D: 束縛に合う規則インスタンスを列挙
  → R-A: 循環と未解決前提を処理
      ↑ R-B: どの候補を先に進めるか、検査費込みで選ぶ
  → 独立した証明検査 → 結果（VERIFIED / NONDERIVED / UNKNOWN）
      ↕ R-C: 複数の証明候補を出典・規則・版につないで保持
        R-E: 更新・時間境界・欠測回復で必要な結果を失効／再評価
        R-F: 別の仮説版で変更候補を試し、影響を報告（正本へは書かない）
        R-G: 検索や計画が使う近似候補を保持（正本・証明検査の外）
```

## 個別の比較条件・一次資料

- **探索**：[R-A 循環時の待機と再開](https://github.com/xmeta/LogiStream/issues/204) と [R-B 検査費込みの探索順](https://github.com/xmeta/LogiStream/issues/205) は別々に比較する。[R-D 関係IRと結合](https://github.com/xmeta/LogiStream/issues/207) は候補の列挙段階を扱う。
- **保持と更新**：[R-C 証明の共有](https://github.com/xmeta/LogiStream/issues/206) は代替経路を扱う（[原著PDF](https://www.cs.ucdavis.edu/~green/papers/pods07.pdf)）。共有しても証拠は独立にならない。[R-E 時点別の失効と再評価](https://github.com/xmeta/LogiStream/issues/208) は全再計算を対照に単独で検証できる。
- **候補の隔離**：[R-F 修復候補](https://github.com/xmeta/LogiStream/issues/209) では変更の縮約と原因の特定を区別する（[Delta Debugging 著者ページ](https://www.st.cs.uni-saarland.de/publications/details/zeller-tse-2002/)）。[R-G 近似記憶](https://github.com/xmeta/LogiStream/issues/210) の候補も正本や証明の代わりには使わない。

## 比較の共通契約

- 固定するもの：問題ID、照会・事実・規則と各版、実効時点と認識時点（関係する実験のみ）、部品の版、証明要件、論理予算。独立評価の負荷と判定条件は結果を見る前に登録し、開発用とは分離する。
- 記録するもの：全入力数、検査済みの正決定（導出と非導出を別集計）、誤決定、保留（候補列挙・探索・検査・更新など理由別）、対照方式から回収／失った問題ID。非導出は指定した事実・規則から導けないことで、現実で偽という意味ではない。
- 費用の境界：索引作成、版・同値の確認、候補列挙、探索・再開、証拠の構築と検査、失効・復旧のうち該当工程を分けて計上。訪問単位は実時間と換算しない。時間・ピークメモリを比較する場合は固定した環境で別報告。
- 停止条件：誤受理・旧版の現版誤用・正本喪失は不可。予算不足や完全性未確認を理由に検査を省略しない。非支配の範囲が見つからなければ、研究結果は報告しても実装採用はしない。

## 開発例の位置付け

[PR #199](https://github.com/xmeta/LogiStream/pull/199) の開発比較は固定版 `b0f46ef6` を対象とし、main への統合や採用を前提としない。
[提案](https://github.com/xmeta/LogiStream/blob/b0f46ef6a0230ea3d3d10fdcbf0368f808fa7001/docs/reasoning-memory-proposals.md)と[開発比較](https://github.com/xmeta/LogiStream/blob/b0f46ef6a0230ea3d3d10fdcbf0368f808fa7001/docs/horn-suspension-dev.md)は同じ候補版の記録で、実時間・ピークメモリ・独立評価の根拠ではない。
[#201 の索引比較](https://github.com/xmeta/LogiStream/pull/201)は別の負荷であり、件数を合算しない。

書誌・訂正履歴・比較条件の正本は各案の Issue です。論文と実装依存の利用条件は別々に確認し、文献の性能値を LogiStream の実測値として扱いません。
