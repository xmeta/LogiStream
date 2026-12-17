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

## #87 月精度を保った訂正の対照

月精度用の照会と票（`gkr_month_age`）を使い、日付版の入口や票とは
区別する。合成の同一 Store に 2000 年 2 月の出生記録を入れ、翌知識日に
取り消して 2000 年 3 月の記録を登録する。5 有効日 × 閏日方針 2 種 ×
知識日 2 日 × 追記前後の 2 履歴で、40 照会の期待を候補日ごとの独立計算
（1,180 件）と照合する。未出生の候補が一つでもあれば年齢は返さず、
全候補が未出生の場合と、一部だけ未出生の場合を区別する。

2100 年 3 月末の可能年齢は両方とも `(100,)` だが、訂正後の照会では
撤回と新記録が根拠に含まれる。追記前の票の pin だけを現行の pin に
置き換えた場合も、現行の票の依存入力だけを旧入力に置き換えた場合も、
照合は拒否する。新しい pin で訂正前の知識日を再照会することはできる。
日付版には月精度の回答を持ち込まず、厳密な日付からの年齢は
引き続き整数を返す。

`python3 -B -m unittest tests.test_gkr_month_correction_dev -v`

[月から日への訂正](https://github.com/xmeta/LogiStream/pull/359)、
[別プロセスでの復元](https://github.com/xmeta/LogiStream/pull/361)、
[固定時計規則の切替え](gkr-clock-month-restart-dev.md)とは別の対照。
UTC 日粒度の固定合成履歴だけを扱い、永続化・時区変換・法的年齢・
性能や #87 全体の受入は示さない。
