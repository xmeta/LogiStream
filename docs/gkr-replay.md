# #86 ローカル日付照会結果の再照合（合成・任意利用）

[gkr-python/1](gkr.md) の Result は照会や予算を保持しない。
[#35](../logistream/core/ledger.py) と同様に、参照する版と質問は
**候補とは別に呼出側で固定する**。同じプロセスで、書込みのない区間に限る。

```python
from logistream.core.gkr_replay import pin, bind, replay
snapshot = pin(store)
candidate = bind(store, snapshot, query, 50)
checked = replay(store, snapshot, query, 50, candidate)
```

- None は照合不能・版違い・対象外。必要なら正本に戻り再照会する。
  照合成功でも返すのは再評価した Result で、UNKNOWN は UNKNOWN のまま。
- pin は Store 本体の弱参照と、全ログを順序・型込みで固定したローカルな目印。
  同内容の別 Store や認識日より後の追記でも旧候補は一致しない。
  呼出側が新しい pin を選ぶと旧候補は一致しないが、再 pin 自体は旧 pin を
  無効にしない。ログ不変なら旧 pin と旧候補の組は再生可能。
  旧日時点は新たに pin して元の Query で評価する。内部に全履歴が含まれるので
  外部に渡さない。原記録を変更せず、照合ごとに索引との一致を確認し、
  別 Store へコンストラクタと append で再構築する。
- gkr-replay/1 は主体、属性、有効日、認識日、Context 全体、走査予算、
  Result 全体（規則 ID・版、依存順、仮定、理由、信頼等）と各依存 ID の
  evidence・status を照合する。依存は evaluate の deps であり、全走査記録や
  独立証明ではない。全ログ再生の費用は走査予算外。[#90](gkr-view-dev.md)
  の部分再計算・性能評価ではない。
- 入力は通常の GKR オブジェクトに限定。値は厳密型の str、bool、int、date、
  None と浅い tuple 等の不変部分だけ。型タグで True と 1 を区別する。
  [時刻橋](gkr-clock.md) の変換後の日付だけを扱い、変換前の瞬間、
  観測時刻、単位は補完も照合もしない。
- 呼出側、実装、規則関数表、保持した目印は信頼側。並行更新、任意 Python
  オブジェクトや JSON の受入、永続 tip、暗号学的認証、版間移行、
  [#73](lean-admission-contract.md) の証明書発行や信頼昇格を行わない。

`python3 -B -m unittest tests.test_gkr_replay -v`
