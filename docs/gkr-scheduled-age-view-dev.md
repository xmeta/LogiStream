# #90 現在の年齢根拠と次の意味変化日を同一版で読む

合成開発用の単一照会入口。既存の [有限年齢ビュー](gkr-finite-age-view-dev.md) と
[次回変化](gkr-next-age-change-dev.md) を置き換えない。呼出側が、静止した単一の
ローカル Store、ネイティブの固定 UTC 年齢 Query、終了日、pin を明示する。

```python
from logistream.core.gkr_replay import pin
from reproduction.gkr_scheduled_age_view_dev import ScheduledAgeView

previous = pin(store)
view = ScheduledAgeView(store, previous, query, through)
print(view.read(previous).current.result.value)
# 呼出側が既存Storeへ許可された合成訂正行を追記した後:
current = pin(store)
if view.advance(previous, current).status == "UPDATED":
    row = view.read(current)
    if row is not None:
        print(row.current.result.deps, row.schedule.status, row.schedule.at)
```

固定 Query の既知日と有効日を変えない。予定を先に新pinで再計算して確認し、
失敗したら持ち合わせている AgeView を更新しない。成功時のみ通常の
`AgeView.advance` を試す。公開する値は、同じpinで読めた現在セル（完全な
GKR Result と引用順の原根拠行）と予定（意味変化日と既存の before/after
証人）の組。同じpinでの束縛は、両経路の現在値や出典を相互に照合するものではない。
`CHANGE.before` は変化の検出直前に評価した候補日、`NO_CHANGE_THROUGH.before`
は最後に評価した候補日の証人であり、前暦日や現照会日を指すものではない
（候補日がたまたま一致する場合はある）。現在セルは照会の有効日その日の答え。
初期予定が利用不能なら構築時 `ValueError`、更新の失敗は既存形式の
`Progress("UNKNOWN", ...)`。期限切れ・別pin・片側だけ検証不能なら
`read` は None。期限内に意味変化がない `NO_CHANGE_THROUGH` とは区別する。

増分なのは既存 AgeView に委ねる現在セルの選別だけで、予定は毎回組み立て直す。
版の束縛は各既存入口のルールをそのまま使う。ロックや永続化、並行更新時の
原子的なスナップショット／公開、性能優位を示すものではない。

回帰: `python3 -B -m unittest tests.test_gkr_scheduled_age_view_dev`
