# #98 合成監査を明示的に1周期だけ呼ぶ

既存の UTC 座席数監査に、同じ Store・pin・既知日を使う有限の照会リストを
渡す開発用入口。対象と表示順は呼出側が選ぶ。例（`store` には既存の合成報告を登録）：

```python
from datetime import date
from logistream.core.gkr import Context, Query
from logistream.core.gkr_replay import pin
from reproduction.amc_report_audit_cycle_dev import audit_cycle

known = date(2026, 1, 3)
requests = (
    ("hall-jan01", Query("hall", "seat_count", date(2026, 1, 1), known, Context("UTC"))),
    ("hall-jan02", Query("hall", "seat_count", date(2026, 1, 2), known, Context("UTC"))),
)
report = audit_cycle(store, pin(store), known, requests)
for entry in report.entries:
    print(entry.query_id, entry.status)
```

照会は 1〜32 件のタプル、ID は前後空白のない 1〜64 文字で重複不可。
各照会に別 pin を渡す欄はなく、別の既知日や不正なバッチ形は、監査前に
`ValueError` で全体を拒否する。正しい形なら順に既存監査を1回ずつ呼ぶ。
有効日は照会ごとに指定可能で、異なる有効日の値同士は比較しない。

* `CONFLICT` は未撤回報告の値の不一致。未解決の根拠が共存していても優先し、
  不一致への根拠と未解決行を共に残す。
* `UNKNOWN_NO_REPORTS` は照会に当てはまる未撤回報告がない場合。
* `UNKNOWN_UNRESOLVED` は不一致がなくても、報告の一部または全部の根拠が
  未解決の場合。
* `NO_CONFLICT_OBSERVED` は、報告が残り、根拠に未解決行がなく、不一致を
  検出しなかった場合だけ。根拠解決は合成 fixture 内の宣言照合であり、
  元の GKR 応答が `VALUE` でも真偽・真正性・独立性を承認しない。
* `UNSUPPORTED_OR_STALE` は既存監査が `None` を返した場合。両理由は元の入口で
  区別されないため、証拠は付けず `NO_CONFLICT_OBSERVED` と区別する。
* 証拠付きの行は既存の `Audit` 全体（元の `BoundResult`、報告、撤回、未解決根拠）を返す。

pin は Store 全体の読み取り時点、既知日は各行が参照する知識の上限。
この2つは独立で、既知日より後の追記でも古い pin は再利用しない。
すべて同じ静止したローカルの合成 Store で一度に呼ぶ。ロックやトランザクションは
追加せず、実行中に Store を変える呼出しの原子的な一貫性は保証しない。
生ログには書き込まず、スケジュール、外部通知、確信度・校正、改訂を実行しない。

回帰: `python3 -B -m unittest tests.test_amc_report_audit_cycle_dev`
