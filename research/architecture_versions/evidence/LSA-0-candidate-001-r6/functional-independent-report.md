# _same_key 早期不一致版の独立機能査読（2026-12-27 JST）

**PRIVATE_FUNCTIONAL_PASS、P1/P2指摘なし。** 物理計測・物理非劣化・既定採用・版昇格はNOT_RUN/未受入。私は旧selector独立機能検証と2arm独立物理再測定・3arm独立静的再集計の担当。今回新版の設計/実装/作者runner作成/作者検証には非関与。作者のコードと結果を確認したうえで再実行および独立追加検証を行った（盲検ではない）。

## 原本
元 private note functional-author.md (public relative derivative of the original note) (47,356 B) SHA256 16976d5e36daaef22877a229ff6cfcc23e66bc5a37b3850e7e246c2c50e681aa。payload exact two parts 76,060 B SHA d65a58e1fec50258b9dbf486c00da7938fd24458a510f902899ceafca867ac47、author runner 17,572 B SHA b8955ff881f69881b5752135d61d0613fa042a8e940011f4793dfac4595cc5a7、author stdout 13,459 B SHA 6436ee28c31c07a9f508a104f1acbb2f3f13ae8c9c63667bb1fa05977adb070b。旧5636 B SHA963589357110c697698fc778e0753eeb205c6338d23e90a193d581c3431ec165/blob 3cf4aec557ccef44792a4fce63c4dfe983bcc872、新6373 B SHA0dec9caeac0ad2c9339711d639934bf7a89c3465e79dc92bcaf117f0b056b6bc/blob 55eb827ac82d448fb3c93ed680b5e508b5b62b76、test20623 B SHA81d750136b1ec4d6bee0ac85443ab44d376e394ee074959dcf763b67955e1847/blob fa8cc2a4fcd6e6c38bafd9e4229a9a6efce8525e を独立計算照合。_same_key外の全ASTおよびprefix/suffix bytes一致。旧private draftも読み戻しSHA2d325eca27679d9a31457d0bafe157c0380d1a00037195574acb066c86311acd・byte一致。private r5 manifest SHA18ae9ca6c5f0d4d02de847662e3a11ca2d91926802b01d117a19bbf208538860 のselector/test2path materialization原文も旧/旧testと完全一致。r5は未公開、他全31新pathの再査読は今回の対象外。新候補はr5を上書きしない。
固定main 8b6563569619293e07e4c111ed198d2b5f88cc09 から6原ソースをread-only GitHub接続で取得し、全byte+blobが歴史固定f06caa62で一致。新2pathは固定mainで404（r5未公開）。公開r3 plan canonical SHA621494c1d370a4b80d0e4456a5c448124424afdc7b908932cb29a923174c8ce6、cap4096一致。専用read-only Linux Cloud attach、CPython3.12.16 -I -S -B、メモリ実行。書込み/pycache/依存/外部ネット実行なし。GitHub接続は原本確認読取のみ。

## 査読
両入力がexact tupleの時のみlen==7。各要素比較直前に各側型検査。schema/tissue exact str、organism/value exact str又はNone、Presence/Availability exact native enum、profile_complete exact bool。enum/boolはidentity、他は組込みstring/None比較。早期不同で後方異物の型確認を省くが、Trueは全7欄の検査・比較を通過した場合のみ。現在キーの旧_exact_key/_key_shape全欄検査は維持。任意オブジェクトの eq/hash/str/repr/len/item/iter/bool呼び出しなし。クラス/私的メモリへの任意改変や並行利用は元のtrust範囲外。
一致はrecheck試行の選別、証明/認証/ACLではない。_same_key以外のbyte+AST同一。actual native recheckで原binding/証拠確認し、UNKNOWN時は残予算evaluate。不同/不明はevaluate。scope不一致/不正cap/最終UNKNOWN時state消去、直前自分の決定receiptのみ保有。後方異物の省略で不正Trueは発生しない。

## 実機能再実行
- 作者runnerを同じ固定source/payloadで実際に再実行。旧6/6、新6/6、失敗/skip0。111直接比較、207対actual steps（setup含む）、42境界の後方型未検査、AST instrument件数を全確認、結果JSON全文が作者原JSONと完全一致。unittest偶発的時間は性能結果ではない。
- 独立実装Pythonで公開r3計画72要求をdirect/従来常時再検査/旧selector/新selectorで実際に呼び、手事実+closure、元 positive proof/negative cut、完全binding bytes、UNKNOWN理由・証拠なし、各回cap/残額、actual native trace順序/引数/決定/費用、route/decision/count/stateの旧新一致を確認。各54 ALLOW/12 DENY/6 UNKNOWN、誤受理0。row digest 30f506c1c9998cfc09c2e1efcaf975c28d0f5f4edf306a1ecbcc3df4b3200930。direct22,371 ticks、従来/旧/新15,806ずつ。recheck従来57、旧/新24、full48。新版で追加logical tick減少0。
- 追加独立手組:
- exact_typed_cartesian_pairs: 16384
- foreign_slot_side: 56
- foreign_shape: 14
- early_distinct_late_poison: 42
- skip_late_type_observed: 42
- different_slot_step: 21
- poison_current: 21
- poison_prior: 21
- scope: 12
- bad_scope_cap: 12
- initial_boundary: 9
- recheck_boundary: 9
- bad_receipt_fallback: 48
- early_mismatch_malformed_prior: 3
- post_fault_normal: 3
合法typed値128キーの全16,384組、oracle/旧新一致。左右異物56、tuple外形14、42先行不同・後方Poisonでnewのtypeを委譲ラッパにして後方type参照なしを直接観測。任意Poisonメソッド呼0。各mode7欄不同/異物、prior毒、scope、不正cap、0/必要−1/必要境界、破損proof/cut/binding/objectの4×4cap×3mode=48 fallbackで残額と出力をnative traceで照合。全PASS、予算不足の誤受理なし。

## 構造件数
作者AST instrumentation再実行と独立actual function entry trace+有効fixtureの最初の不同位置による算術導出が一致。
| 系列（各mode） | field predicates旧→新 | shape calls旧→新 | same_key calls | value comparisons |
|---|---|---|---|---|
| A |154→154|22→8|7→7|49→49|
| B |154→78|22→8|7→7|11→11|
| C |126→100|18→8|5→5|22→22|
総9cell shape186→72、field predicates1302→996（旧shape1302、新shape504+paired left246+right246）、same_key57→57、value compare246→246。optional None-or-str一欄predicateとして数える構造実験でありCPU命令数やwall時間ではない。Aはvalidation/compare総数が同じ。新式により物理退行もあり得る。機能PASSをspeedup・非劣化の証明や版昇格としない。物理測定は次別カードの事前固定・認可した1回のみ、結果選択なし。

## 保存
Evidence files functional-input-checks.json, functional-author-rerun-result.json, functional-author-rerun-log.txt, functional-independent-verify.py, functional-independent-result.json。元note/artifact/r5変更なし。追加物理計測、PC/Work/Codex、PR/CI書込、設定/版昇格なし。
