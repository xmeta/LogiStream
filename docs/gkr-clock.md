# #87 固定オフセットでの有効日照会 v1

合成例のための [日付 API](gkr.md) への入口。
`query_at_utc_v1` は UTC の**有効時点だけ**を指定オフセットの日付に変え、
通常の `Query` を作る。`evaluate` と既存の記録は変更しない。

```python
from datetime import date, datetime, timezone
from logistream.core.gkr import Context
from logistream.core.gkr_clock import query_at_utc_v1

q = query_at_utc_v1("p", "age",
                    valid_utc=datetime(2026, 12, 19, 15, tzinfo=timezone.utc),
                    known_through=date(2021, 1, 1),
                    context=Context("UTC+09:00"))
assert q.t_valid == date(2026, 12, 20)
assert q.t_known == date(2021, 1, 1)
```

- `valid_utc` は Python の datetime（tzinfo は timezone.utc、fold=0）。文字列、
  ローカル時刻、曖昧な時刻を推測しない。浮動小数点の Unix 時刻や OS の既定時区を使わない。
- `context.tz` は UTC または ASCII の UTC±HH:MM（分 00〜59、絶対値14時間以下）。
  UTC-00:00 は不明オフセットと区別できないので拒否する。UTC と UTC+00:00 は同じ
  日付を与えるが、既存記録との照合はラベルの完全一致のまま。±14時間はこの実験の
  数値範囲であり、その地域・年代に実在する時区だという証明ではない。
- `known_through` は同じ時区の **当日分をすべて含む** date を呼出し側が明示する。
  原記録に登録時分秒がないので、知識の瞬間を日付に丸めて同日の後続記録まで含める
  変換は提供しない。日中の特定時刻までに知った内容を問う用途には使えない。
- 不正入力と日付範囲外は Query 作成前または作成時に ValueError。既存の照会時点の
  欠測・記録との時区不一致等は evaluate の UNKNOWN。エラーを推定値で補わない。
- 標準ライブラリ datetime のみで換算。地域名と DST は規則データの版を固定していないため
  非対応。閏秒、法的年齢、実時計の正確性、#35 の acquired からの移行、#90 の
  増分更新・失効、証明書の発行は対象外。

`python -B -m unittest tests.test_gkr_clock -v` は閏日翌日と年初の現地午前0時を
全1,681個の整数分オフセットから逆算し、直前1µsと境界の計6,724件を照合する。
加えて合成の生年月日を使い、誕生日前後の満年齢、登録日前の棄権、依存・信頼と
原記録の不変性を確認する。全時点・全時区の検証ではない。
