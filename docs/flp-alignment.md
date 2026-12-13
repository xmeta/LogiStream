# #73 FLP-0 の出現位置と基底 IR の手動対応

[局所検査](../reproduction/flp_alignment.py)は信頼側が指定した対応表と提出バイト列の
整合性だけを検査する。既存の交換プロトコルでも自動翻訳でもない。
成功は `AlignedOnly`、確信度は常に `UNKNOWN`。PEG・Lean・相手の実装を
実行せず、証明書の発行や知識登録は行わない。

## 観測した仕様

[固定版 profile.rs](https://github.com/xmeta/lojban-proof/blob/d0eaa120df517b707b73a8533d44215665542ed8/experiments/flp0/src/profile.rs)
は broda / brode / brodi と含意を扱い、正規表記と構文木の検査後に出現範囲を
バイト位置に変換する。
[bridge.rs](https://github.com/xmeta/lojban-proof/blob/d0eaa120df517b707b73a8533d44215665542ed8/experiments/flp0/src/bridge.rs#L116-L132)
の説明出力は id、bytes、source、ir、lean の5列の TSV。出現単位で子が先、
最後が目標全体、範囲は UTF-8 の0始まり・終端非包含。IR の表示は
[Type の Debug 形式](https://github.com/xmeta/lojban-proof/blob/d0eaa120df517b707b73a8533d44215665542ed8/src/lib.rs)
に依存し、永続的な標準ではない。
[説明と証明検査は別モード](https://github.com/xmeta/lojban-proof/blob/d0eaa120df517b707b73a8533d44215665542ed8/docs/flp0-auto-proof.md)
であり、説明だけでは証明の存在を示さない。

## LogiStream 側で追加した条件

1. 信頼済み呼出し側が提出物と独立に `Alignment` を選ぶ。局所の `PINS` は
   リポジトリ・commit・profile.rs と bridge.rs のパスと内容の SHA-256。
   対応表と `Observation` の双方に同じ版を要求する。これは相手の TSV に
   含まれないメタデータであり、同じ値の申告は生成元の認証ではない。
2. 対応表に入力の SHA-256 と[段階1の封筒](lean-preflight.md)の SHA-256 を固定。
   信頼側の理論・発行元・方針・版・スナップショット・仮定・質問・テンプレートから
   封筒を再生成する。監査報告や証明の受理は行わない。
3. 各使用原子にちょうど1変数、各使用変数にちょうど1原子を明示する。
   同じ対応行の重複も拒否する。反復出現は別IDでも同じ変数・原子を使う。
   語の類似や出現順から対応を推定しない。
4. 対応範囲は原子または H₁ → (H₂ → … → Q) の右結合形。仮定は最大16、
   異なる原子は最大3。信頼側 IR と表から正規テキストと説明全体を再構成し、
   両方をバイト一致で検査する。正規表記が ASCII なのでこの範囲に限り
   文字位置とバイト位置が一致する。入力4,096バイト、説明65,536バイトを上限とし、
   左辺が含意、余分な行、別の範囲、未対応記号などは受け取らない。
5. 成功結果に葉の (出現ID, 開始, 終端, 変数番号, IR原子) と、版・両入力・封筒・
   対応表・葉列に結び付くダイジェストを残す。再照合には元の資料も必要。

[手作りの合成試験](../tests/test_flp_alignment.py)では broda が二度現れる恒等形で、
ID 0 の 8..13 と ID 1 の 35..40 が同じ P0 と同じ原子に対応する。
3原子例では仮定順、重複、範囲、版の差替えを拒否する。実パーサ出力との
往復試験でも、現実の意味の同一性検証でもない。

```sh
python3 -B -m unittest tests.test_flp_alignment tests.test_lean_preflight -v
```
