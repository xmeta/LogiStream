# #208 合成試験の旧版と現行版の分離

旧 `gkr-dry-208-v3` は `e2295a709c65d1a6d3b7bd02768bedfe5b4fc201` の tree
`728c6a215cf9a57de0fd68530290ec2fcb95a441` から、実行に必要な公開コード・
空のパッケージマーカー・LICENSE の10ファイル（58,093バイト）だけをコピーした。
元の `REV=cdecf3ae6f8b79691694122b3ff0859bb7a20f91`、BLOBS、INPUT、DIRECT、試行順、
旧12件の試験ID・コード・期待値はそのまま。旧版の結果に新しい識別子を貼らない。

`python -B -I -S reproduction/run_gkr208_frozen_v3.py` は、実行前後にファイル集合、
モード、byte数、Git blob SHA-1、raw SHA-256 を照合する。固定cwdから同一Pythonの
`-B -E -S` で先に別のロード元プローブ、次に元の unittest モジュールを実行する。
旧v3自身の子起動を変更せず、子の直接ファイル追跡、敵対的ホストからの隔離、
Python標準ライブラリの固定は主張しない。旧 `environment_gate=not_implemented` は不変。

現行 `gkr-current-correctness-v1` は通常の unittest discover で、現行コードの固定
公開20照会を4経路で確認する。独立に記した値・状態・順序を基準に、同値でも古い
出典や回答欠落は拒否する。旧版の成功を現行版の成功には数えない。#208の費用比較・
正式受入・独立評価は NO_GO のまま。
