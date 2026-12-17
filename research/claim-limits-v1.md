# 主張と証拠の適用範囲 v1（#104）

対象：[v0.2 の固定版](https://github.com/xmeta/LogiStream/blob/75aa95693c04c05ed5e9e0559dfdcd17036ea4eb/docs/LogiStream_Paper_v02_ja.md)
（blob `4c7081042f26861d6e3c8fa94aa247b1fa61c14f`）と[台帳](registry.json)。
以下は保存済み結果の読み分けと一部の再集計であり、新規実験、全主張の網羅検査、新たな採否判定は行わない。

## 受入と反例を分ける

* **§10.18 / [E-PHASE5](../docs/phase5.md)**：LS-DIRECT は有限範囲の既定経路を指す。
  固定文法の 73/73 は契約との一致で、うち 41 件は棄権。撤回後の単件再生は初回
  45/60 件が許容差超過。形状を合わせた再試験の 60/60 件一致は初回の反例を取り消さない。
  別担当の再実行は同一機の別チェックアウトで、外部・異機種の再現ではない。
  これらの数値が個別に LS-DIRECT で検証されたという意味ではない。

  **保存済み撤回再生ログの内訳。** [固定版](https://github.com/xmeta/LogiStream/blob/75aa95693c04c05ed5e9e0559dfdcd17036ea4eb/docs/LogiStream_Paper_v02_ja.md#L1330-L1332)と[照合版](https://github.com/xmeta/LogiStream/blob/dbd9b78da43e122fb0854c5d50a8003081ce81be/docs/LogiStream_Paper_v02_ja.md#L1330-L1332)で、§10.18 の見出しと本文は同一。
  下表は保存済み JSON の `replay` の再集計であり、実験の再実行ではない。各間隔の分母は 20 件。

  | 既存結果（実行 HEAD）と役割 | 間隔 1 | 間隔 4 | 間隔 33 |
  |---|---:|---:|---:|
  | [初回](https://github.com/xmeta/LogiStream/blob/dbd9b78da43e122fb0854c5d50a8003081ce81be/results/pilot-v1/integration-first.json#L3055-L3536)（`e41a66a`）：絶対誤差 > 1e-6 | 15/20 | 15/20 | 15/20 |
  | [形状を合わせた中間再試験](https://github.com/xmeta/LogiStream/blob/dbd9b78da43e122fb0854c5d50a8003081ce81be/results/pilot-v1/integration.json#L3055-L3536)（`a9cbedf`）：観測誤差 0 | 20/20 | 20/20 | 20/20 |
  | [#41 査読修正後の統合記録](https://github.com/xmeta/LogiStream/blob/dbd9b78da43e122fb0854c5d50a8003081ce81be/results/pilot-v1/integration-reviewed.json#L3055-L3536)（`ea90aae`）：`replay` の観測誤差 0 | 20/20 | 20/20 | 20/20 |

  45/60 は同じ 15 シード（0、5–18）が 3 間隔すべてで超過した件数で、独立な 45 シードではない。
  初回と中間再試験でシード・間隔・接頭辞位置は一致するが、記録上の保存バイト数は間隔順に
  33,792→270,336、9,216→73,728、1,024→8,192 と各 8 倍。同じ保存量での比較ではなく、実測 RSS の値でもない。
  [台帳の E-PHASE5](https://github.com/xmeta/LogiStream/blob/dbd9b78da43e122fb0854c5d50a8003081ce81be/research/registry.json#L889-L908) が直接固定するのは初回と査読修正後の記録で、中間再試験は [Phase 5 記録](https://github.com/xmeta/LogiStream/blob/dbd9b78da43e122fb0854c5d50a8003081ce81be/docs/phase5.md#L16-L17) が参照する。
  [統合条件](https://github.com/xmeta/LogiStream/blob/dbd9b78da43e122fb0854c5d50a8003081ce81be/docs/integration.md#L62-L72) のとおり変更は演算形状等にまたがり、単一の丸め要因や一般の誤差保証は確認していない。

* **§10.21 / LS-DELTA / [E-VROWS](../docs/versioned-rows.md)**：SUPPORTED は
  ENVO・PATO の版差分を 1 辺ずつ適用し毎回 32 問を解く逐次条件に限る。
  全変更後の一括照会では、軽量版の全再構築に対する時間比が両体系とも 6/6 列で
  1.25 倍を超えた。全再構築だけに行数上限がなく、索引更新と保持上限の効果を
  分離できない。A-VROWS は NOT_ADOPTED。

## 初版から継承した表の未照合部分

[旧数表の検査範囲](README.md#read-only-numerical-audit-of-inherited-tables)と
[初版目録](historical_inventory.json)を区別する。以下の表は数値照合済みとしない。
行は上記 v0.2 の表先頭。注意点も論文の記述であり、独立確認ではない。

| 節 | 行 | 残る確認と、落としてはいけない限定 |
|---|---|---|
| 10.4 | 956 | 理論費用とピーク実測は別。束縛方式の一律優位は示されない。 |
| 10.14 | 1140 | 追加ラベル監査の分母と棄権。群構成の変化と群内ラベルの変化では結論が異なる。 |
| 10.16 | 1205, 1213, 1224, 1236 | 編集の許容差一致はビット一致ではない。時間集計の除外項目、上界の緩さとランク反例を確認する。 |
| 10.17 | 1255, 1274, 1285, 1294, 1318 | 低ランクでも適応方式は全 5 条件で全再生より遅い。境界の成立と費用上の採用を分ける。 |

## #56 の時点

[2026-12-13 の基準版](https://github.com/xmeta/LogiStream/blob/03d96c035812c942ed95bb1895a62d5f20b19a09/docs/phase6-stage-c.md)
では [#104](https://github.com/xmeta/LogiStream/issues/104) にある未実行の記録を維持する。
その後 [#144](https://github.com/xmeta/LogiStream/pull/144) で適応深度の限定試験
[Stage C / E-STAGEC](../docs/phase6-stage-c.md) が記録された。
論理費用比 0.808 は目標を満たしたが、正解率差の 95% 区間下限 −1.09 ポイントは
事前基準 −1 ポイントに届かず、LS-DEPTH は UNRESOLVED。
作業領域の取引処理は別の検査対象で、[#56](https://github.com/xmeta/LogiStream/issues/56)
全体の受入には至っていない。
