# S3 公式評価の実行権（#127、#292）

[S3 の事前登録](s3-context-protocol.md)は、評価集合（`test`）での公式評価を
「正本SHA・実験ID・唯一の実行環境・責任者にひもづく実行権を開始前に中央で一度だけ
消費し、失敗時も再試行しない仕組み」を別PRで実装し、承認後にのみ解禁するとしている。
本書はその仕組みだけを定める。判定基準・セル・乱数種・予算・指標は事前登録のまま変えない。

## 実行権

- **中央**: `origin`（`xmeta/logistream`）。`origin` の取得先と push 先はそれぞれ
  ちょうど1つで、同じ URL でなければならない（`insteadOf`・`pushInsteadOf` による
  書き換えは展開後の URL で照合する）。
- **消費**: 注釈付きタグ `run/s3-context-v1` を強制なしで push し、push の結果が
  新しい参照の作成（porcelain の `*`）であり、その後に中央のタグがこの試行の
  タグオブジェクトと一致したときだけ消費とみなす。タグの本文には試行ごとの乱数
  （nonce）を入れるので、二つの試行が同じオブジェクトを作ることはない。
  参照がすでにあれば push は `=`（変更なし）か拒否になり、どちらも消費失敗として止まる。
- **正本SHA**: タグが指すコミット。取得した `origin/main` の先端と HEAD が一致し、
  作業木に変更・未追跡ファイルがないときだけ消費する。
- **実験ID・責任者・唯一の実行環境**: main にコミットされた
  `reproduction/s3_run_authorization.json` が固定する。環境は Python の実装と版、
  NumPy の版、OS、CPU 種別の4項目で、実行時の値と完全一致しなければ消費しない。
  タグの本文には、これらと正本SHA・消費時刻・nonce を JSON で記録する。

## 解禁は別の判断

仕組みの査読と解禁は分ける。本PRには承認ファイルを含めないので、マージしても
公式評価は拒否のままである。解禁は、所有者が次の3点を明示的に承認したうえで、
承認ファイルだけを加える別PRで行う。

1. 責任者（GitHub のログイン）。
2. 唯一の実行環境（4項目の正確な値）。CI の固定版（NumPy 2.3.5）と違う環境にするかどうかも含む。
3. 中央のタグの保護。`run/*` のタグの削除・再作成・強制更新を禁じるサーバー側の規則
   （GitHub のタグのルールセット）を設けるかどうか。設けない場合、一回性は
   「書込み権限を持つ者がタグを消さない限り」という条件付きになる。

## 承認の記録（#376）

所有者は 2026-12-16 に次を承認し、`reproduction/s3_run_authorization.json` に固定した。

1. **責任者:** `xmeta`。
2. **唯一の実行環境:** CPython 3.13.18、NumPy 2.5.3、Linux、x86_64。CI の固定版
   （NumPy 2.3.5）とは異なる。結果は、この環境で得たものとして報告する。
3. **タグの保護:** 設ける。公式評価は、下の規則が有効であることを確かめてから実行する。

### タグのルールセット（所有者が設定する）

GitHub の画面では、リポジトリの Settings → Rules → Rulesets → New ruleset →
New tag ruleset を開き、次のとおりにして Create を押す。

- Ruleset name: `S3 run tags`
- Enforcement status: Active
- Bypass list: 空のまま（誰も規則を迂回できない）
- Target tags: Add target → Include by pattern → `run/*`
- Rules: Restrict updates、Restrict deletions、Block force pushes にチェックする。
  Restrict creations にはチェックしない（実行権の消費はタグの新規作成なので）。

同じ設定は `gh` でも作れる。

```
gh api -X POST repos/xmeta/LogiStream/rulesets --input - <<'JSON'
{"name": "S3 run tags", "target": "tag", "enforcement": "active",
 "conditions": {"ref_name": {"include": ["refs/tags/run/*"], "exclude": []}},
 "rules": [{"type": "update"}, {"type": "deletion"}, {"type": "non_fast_forward"}]}
JSON
```

設定の確認は `gh api repos/xmeta/LogiStream/rulesets` で、`S3 run tags`（target `tag`、
enforcement `active`）があることを見る。実行器はこの確認を自動では行わない。

## 信頼の境界

これは、この実行器を使う協力的な運用者の間で、誤った二度目の実行と評価集合の
誤生成を防ぐための仕組みである。悪意のある利用者に対するアクセス制御ではない。

- `--responsible` は自己申告の文字列で、GitHub の身元を認証しない。承認ファイルの
  責任者と一致するかだけを見る。
- `panel("test", …)` の検査は型名と属性を見る簡易なもので、内部関数を直接呼ぶ迂回や
  同じ形のオブジェクトの偽造は防げない。評価集合を誤って生成しないための防護である。
- 一回性を保証するのは中央のタグだけである。タグが保護されていなければ、
  削除と再作成は事故として運用記録で扱う。
- 実行環境は4項目の一致だけを見る。依存ライブラリ全体やハードウェアの同一性は保証しない。

## 手順（解禁後に一度だけ）

責任者が、承認された環境・専用のクリーンな作業木で、リポジトリ直下から次を実行する。

```
python -m reproduction.s3_context results/s3-context-v1.json --responsible <責任者のGitHubログイン>
```

1. 出力名、承認ファイル、責任者、実行環境、`origin` の取得先と push 先、HEAD と main の一致、
   作業木の清浄、結果ファイルの未存在、中央と手元のタグの未存在を確かめる。
   どれかが合わなければ実行権を消費せずに止まる。
2. nonce 入りのタグを作って push する。新しい参照の作成として報告されなければ採点しない。
3. `results/s3-context-v1.json` を排他作成してから、`train/id` で順位付けを学習し、
   `test` の `id`・`length`・`load`・`pair` と作用域を採点する。
4. 判定（INVALID を含む）、セルごとの要約、学習した重み、`load` の主比較の行、
   正本SHA、タグオブジェクト、責任者、実行環境、事前登録の4ファイルと実行権の3ファイルの
   SHA-256 を書き出す。結果は作り直さずにそのままコミットする。

消費後に失敗した場合は、タグも空・部分ファイルも残し、事故として記録して再実行しない。

## 試験

単体試験は一時的な bare リポジトリを中央の代わりに使い、採点は差し替えた関数で行う。
二つの clone がともに事前確認を通った後に、同じコミット・作成者・時刻・nonce で
同一のタグオブジェクトを作って push しても、成功は一つだけであることを確かめる。
CI は評価集合を生成・採点しない。
