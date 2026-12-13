# 役割実験の環境差検証（#47）

実行前の契約。基準 e0afe3d の #45 の実装、[固定条件](role-controls.md)、
初回 101–120 と追試 201–220、NumPy 2.3.5、OpenBLAS 1 スレッドを固定する。
Windows Python 3.13.12 と GitHub Actions Ubuntu 24.04 Python 3.13.5
で 440 セルを再学習する。各環境 10 分以内を目安とする。
データハッシュ、全 1,320 正答数、追試の割当を完全一致で要求する。
係数の最大絶対差は 1e-10 以下。非有限値や欠損を拒否する。キーと経路の
浮動小数点ハッシュ差は別に記録する。プラットフォームと数学ライブラリの
違いが同時に存在するため特定の命令や BLAS を単独の原因と断定しない。
各セルの実測係数、正答数、時刻ではなく所要時間、Python・CPU・BLAS 情報、
コミット、入力ファイルのハッシュを残す。外部利用許諾の方針は変更しない。
CI と開発側の別担当による再実行は外部研究者による追試とは区別する。

## 観測

両方の実行ツリーは abf84e0a7316533acc3bde1cad9eba81139d8ba4。
[Windows](../results/platform-win/manifest.json) は 9cef39d、
[Linux](../results/platform-linux/manifest.json) は PR の合成マージ 24e6ba9
（[実行ログ](https://github.com/xmeta/LogiStream/actions/runs/49005498570)）。
OpenBLAS 0.3.30、Windows AMD64 Family 23、Linux Xeon Platinum 8573C。
ビルドの MAX_THREADS は各 24 と 64。実行時には環境変数で 1 を指定した。

|項目|Windows|Linux|
|---|---:|---:|
|元の正答数と一致したセル別・分割別集計|1320/1320|1320/1320|
|最小干渉割当の一致|40/40|40/40|
|係数の最大絶対差|0|1.34e-15 未満|
|キー表のハッシュ差|0|0|
|経路表のハッシュ差|0|24|

差があったのは角度を sin と cos で変換する circle のみ。初回 11/20、
追試 13/20 シードでバイト列が異なる。両試験とも circle を各 40 セルで
学習した。Linux では circle の全 80 セルで少なくとも 1 個の係数が元の
Windows 記録と異なり、最大差は初回 1.23e-15 未満、追試 1.12e-15 未満。
個々の入力の予測一致やビット完全一致は結論に含めない。
外部研究者からの独立報告・利用許諾は未取得。#47 はこの点で未完了。

## 再現手順

指定した Python と NumPy を使用し、クリーンなルートで
`OPENBLAS_NUM_THREADS=1 python -m reproduction.platform_replay reproduced/new-platform`
を実行する。PowerShell では先に `$env:OPENBLAS_NUM_THREADS='1'` を設定する。
保存済み比較の検証は `python -m unittest tests.test_platform_replay`。
CI では実行ごとの role-replay 成果物を 7 日間保持する。上記 2 環境の記録は
manifest と同じフォルダに残した。公開用合成データだけを対象とする。

## 追加環境（実行前の契約、2026-12-13）

上記 2 環境では CPU アーキテクチャと BLAS がともに x86-64 の OpenBLAS
だった。そこで GitHub Actions の
[マトリクス](../.github/workflows/platform-matrix.yml)で、OS
（Ubuntu 24.04、macOS 15、Windows 2025/11）、CPU（x86-64、arm64）、
Python（3.11、3.13.5、3.14）の 18 組を同じソースで再学習する。NumPy は
2.3.5 に固定し、macOS arm64 の wheel が Accelerate を使う場合も含め、
BLAS は wheel の既定に従う。スレッド数は `OPENBLAS_NUM_THREADS=1` と
`VECLIB_MAXIMUM_THREADS=1` で指定する。合否基準は上記と同じで、
データハッシュ、1,320 件の正答数、40 件の割当の完全一致と、係数の最大絶対差
1e-10 以下を要求する。キー表と経路表のハッシュ差は合否に使わず記録する。
不合格の組や、ランナーを確保できず実行できなかった組も負の結果として残し、
成功扱いしない。これらはいずれも開発側の CI であり、第三者による追試ではない。

## インストール失敗と再試行（2026-12-13）

初回 [run 49093363048](https://github.com/xmeta/LogiStream/actions/runs/49093363048)
では 17/18 組が成功した。Windows ARM64 / Python 3.13.5 のみ、
[setup-python のインストール工程](https://github.com/xmeta/LogiStream/actions/runs/49093363048/job/151014673513)
で既設 3.13.17 の削除後に失敗し、再学習・検査には到達しなかった。
インストーラー内部の根本原因は未確定である。この失敗は保存する。
再試行ではこの1組だけ、CI向けの公式 CPython
[pythonarm64 3.13.5 NuGet パッケージ](https://www.nuget.org/packages/pythonarm64/3.13.5)
を専用ディレクトリに並置し、既設 Python を変更しない。全18組で
実際の CPython バージョンとアーキテクチャを依存導入前に検査する。
環境名・バージョン・NumPy 固定・再学習条件・合否基準は変更しない。
ただし配布形式が異なるため、元の setup-python インストーラーの成功とは
区別する。

## 再試行の観測（2026-12-13）

[PR #132](https://github.com/xmeta/LogiStream/pull/132) の head
[`fa7bf4ff56765027be100952b15f592b9ebe477f`](https://github.com/xmeta/LogiStream/commit/fa7bf4ff56765027be100952b15f592b9ebe477f)
に対応する [run 49096342064](https://github.com/xmeta/LogiStream/actions/runs/49096342064)
では、[18 ジョブすべてが成功](https://api.github.com/repos/xmeta/LogiStream/actions/runs/49096342064/jobs?per_page=100)した。
初回に失敗した [Windows ARM64 / Python 3.13.5](https://github.com/xmeta/LogiStream/actions/runs/49096342064/job/151024104252)
も、上記 NuGet 版を用いた再試行で成功した。
[成果物一覧](https://api.github.com/repos/xmeta/LogiStream/actions/runs/49096342064/artifacts?per_page=100)
では 18 件すべてのサイズが 0 バイトを超えていた。マトリクスの保存設定は 30 日間。
ここで確認したのは実行結果と成果物のメタデータで、18 件の中身をダウンロードして
再検算したものではない。開発側の CI であり、外部研究者による独立追試ではない。
後続コミットの CI や main への統合後の回帰試験とも区別する。

保存済みの各フォルダは、例えば次のように検査する。対象は 1 件以上必須で、
対象なし・空文字・空白のみのパスは検査成功とせず、終了コード 2 を返す。

```sh
python -m reproduction.platform_replay --verify results/platform-linux results/platform-win
```
