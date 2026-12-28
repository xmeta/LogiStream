# LSA-0-candidate-002-r1

**固定反復演算・根拠の継続検証・分岐並列化（LoopedWSPから着想を得た有限研究候補）**

研究候補記録（元草案v4.1、2026-12-27、候補IDは同じ002-r1）。L4の限定借用APIの実Rust自然CI・独立正式査読・統合後受入、v3文書査読のL6分母明確化を反映する。L4の限定実装受入と候補全体の性能・実用性・採用は別であり、後者は未確認。過去の草案v1〜v3と各索引案は保全する。候補の記録公開は採用・昇格を意味しない。

## 1. 識別・採否・互換範囲

| 項目 | 記録 |
|---|---|
| ID / 親 | LSA-0-candidate-002-r1 / LSA-0 |
| 版管理上の状態 | PROPOSED（未採用） |
| 固定ソース（v4文書基盤・索引 base_sha） | [b8ed4b45ffe5013d436a98e29e067e99027072a7](https://github.com/xmeta/LogiStream/tree/b8ed4b45ffe5013d436a98e29e067e99027072a7) |
| tree | 353bd61257f0cdcb523e5713b793176b9af5effd |
| implementation_sha / promotion | null / null |
| 現行 | LSA-0 のまま |
| 本候補の判断 | 限定的な機能・論理対照は複数成立。既定経路の非劣化には反例あり。物理性能・実運用・採用は HOLD。 |

研究参照構成の候補であり、モデルの重み、パッケージ、API、IR、知識スナップショットの互換版とは異なる。候補001-r1〜r6の記述・採否・証拠を変更しない。L1〜L5は本候補を検討した別個の私的実験・設計識別子であり、採用版番号でも候補版の正式昇格でもない。L1〜L3の中心実験およびL4初期参照対照は固定旧ソース [2c1118e4a2d1c7b462bf557773f112f254ae4e8b](https://github.com/xmeta/LogiStream/tree/2c1118e4a2d1c7b462bf557773f112f254ae4e8b) に対応する。旧文書基盤 [7c94a6a673d4d60e927dcce6792740125dc8b41b](https://github.com/xmeta/LogiStream/tree/7c94a6a673d4d60e927dcce6792740125dc8b41b) までの差は [PR #559](https://github.com/xmeta/LogiStream/pull/559) の制御単一照会フロー実装と試験の2追加のみ（1,301→1,303 blob、旧1,301不変、削除0、単一親）。v4の文書基盤 b8ed4b45… はそこから [PR #563](https://github.com/xmeta/LogiStream/pull/563) の限定借用ビューによる3既存Rust source変更＋1試験追加のみ（1,303→1,304 blob、旧1,300不変、削除0、単一親）。該当依存・旧参照20path pinを元の実験版と照合し、17旧pathは現版でも同blob、3変更はL4の現固定sourceとして別記する。文書基盤の更新は、元比較の対象SHA、旧仕様、既存候補の採否、実験・測定・結果の時点を書き換えることではない。新鮮性・外部認可・実DB統合・物理性能を追加認定する変更ではない。

目的は論文上の順位や単純な処理回数の削減ではない。知識を追加・訂正しながら限られた資源で推論を続け、過去の検査済み根拠を安全に利用し、現在の版で同じ品質を保ちながら全ライフサイクル費用を減らすこと。基準となる [LSA-0](https://github.com/xmeta/LogiStream/blob/b8ed4b45ffe5013d436a98e29e067e99027072a7/research/architecture_versions/versions/LSA-0.md) と [版管理規約](https://github.com/xmeta/LogiStream/blob/b8ed4b45ffe5013d436a98e29e067e99027072a7/research/architecture_versions/README.md) を優先する。現時点では研究用有限正 ground Horn の対応を対象とし、任意自然言語・学習済み大規模モデル・一般の否定/非単調推論・実サービスへの対応を宣言しない。

## 2. 外部研究から移せる設計原理と移せない性能値

[Looped Weight-Space Programming](https://mbzuai-oryx.github.io/LoopedWSP/)（研究ブログ、2026-11-23、関連 [arXiv:2612.41432](https://arxiv.org/abs/2612.41432)）は、著者が設計した同一の反復ブロックで状態を更新することで、重み数と反復長を分離できる例を示している。著者報告では Maze-Hard 30×30 に19,936重み、別の重み上限制約実験では928重みの構成で試験上100%を達成し、同じ重みでサイズを拡大した評価も示す。局所更新と固定点停止を用いた高速化にも報告がある。これらは著者実験値であって、LogiStreamにおける再現値・優位性・実運用評価ではない。

公開コードの観測版 [faa5fa4f7fc5c0d82a7a47895ad7521d9cbc40dd](https://github.com/mbzuai-oryx/LoopedWSP/tree/faa5fa4f7fc5c0d82a7a47895ad7521d9cbc40dd) には [共有反復ランナー](https://github.com/mbzuai-oryx/LoopedWSP/blob/faa5fa4f7fc5c0d82a7a47895ad7521d9cbc40dd/weights/run.py) と [迷路固有高速化](https://github.com/mbzuai-oryx/LoopedWSP/blob/faa5fa4f7fc5c0d82a7a47895ad7521d9cbc40dd/weights/run_grid.py) がある。前者は数値配列上で同じ Attention/MLP を反復し、後者は迷路の局所近傍と数値上の状態一致を用いて停止する。この候補では外部重み、データセット、モデル、価格、学習、GPU実行を移植・実行・評価していない。原著の精度・パラメータ数を本体性能に換算しない。有限・単調な厳密演算の固定点、局所状態と反復演算の分離、証拠が生成されるまで保留する設計思想だけを着想として使う。浮動小数の softmax/閾値/近似値を権限や証明成立の判定に使わない。

## 3. 全体構成・データフロー

```text
権限のある原記録・訂正 (ADMIT / RETRACT / EXPIRE)
    │
    ▼
信頼済み tip と完全な原本 → 版付き不変 snapshot / ordered ground rules
    │                         └─ host pin: domain, version, raw tip, epoch,
    │                            scope, principal, policy seq, verifier, goal
    ▼
既定A-DIRECT（変更なし）─┬─ 有限候補生成：安定ID・dirty frontier/COW（主にL1）
                         ├─ 整数共有遷移・証拠停止（L1/L2）
                         ├─ 版・scope付き需要cone/checkpoint（L5条件検討）
                         ├─ L3 同一原本・別世界lane（追加候補）
                         └─ L4 所有/借用を分けた検査用証人（横断）
    │                         いずれも未検査候補であり、既定化しない
    ▼
元の完全な順序付き規則と根拠による独立検査
    │
    ├─ 正の証明 / 非導出の切断が受理され、pin・権限も一致
    │     → 該当契約の VERIFIED / NONDERIVED または typed AS_OF
    └─ 未完了、予算切れ、候補不正、訂正、ACL、pin不一致、例外
          → UNKNOWN / INVALID（候補拒否）/ STALE 等、部分証拠を公開しない
```

既存部品との接続候補：
- [semantic_core.py](https://github.com/xmeta/LogiStream/blob/7c94a6a673d4d60e927dcce6792740125dc8b41b/logistream/core/semantic_core.py) の有限 Snapshot/厳密検査、[demand_core.py](https://github.com/xmeta/LogiStream/blob/7c94a6a673d4d60e927dcce6792740125dc8b41b/logistream/core/demand_core.py) の需要駆動証人、[元のHorn証拠述語](https://github.com/xmeta/LogiStream/blob/7c94a6a673d4d60e927dcce6792740125dc8b41b/logistream/core/_horn_original_evidence.py) と [独立元規則検査](https://github.com/xmeta/LogiStream/blob/7c94a6a673d4d60e927dcce6792740125dc8b41b/reproduction/horn_original_check.py)。
- Rust [ClosureCache/incremental](https://github.com/xmeta/LogiStream/blob/7c94a6a673d4d60e927dcce6792740125dc8b41b/rust/semantic-kernel/src/prepared/incremental.rs), [prepared](https://github.com/xmeta/LogiStream/blob/7c94a6a673d4d60e927dcce6792740125dc8b41b/rust/semantic-kernel/src/prepared.rs), [元のverify](https://github.com/xmeta/LogiStream/blob/7c94a6a673d4d60e927dcce6792740125dc8b41b/rust/semantic-kernel/src/lib.rs), [bounded](https://github.com/xmeta/LogiStream/blob/7c94a6a673d4d60e927dcce6792740125dc8b41b/rust/semantic-kernel/src/bounded.rs), [wire](https://github.com/xmeta/LogiStream/blob/7c94a6a673d4d60e927dcce6792740125dc8b41b/rust/semantic-kernel/src/wire.rs)。これらは旧実験の固定参照である。現v4では旧参照3pathが変更され、別に新規試験1pathが追加された。後述L4に限定する。Python参照の論理結果そのものは当該 Rust の実行・同値性を意味せず、L4実Rustの限定受入は別の#563証拠で確認する。
- [反実仮想修復の証拠契約](https://github.com/xmeta/LogiStream/blob/7c94a6a673d4d60e927dcce6792740125dc8b41b/reproduction/counterfactual_repair_evidence_dev.py) と [予算付き探索](https://github.com/xmeta/LogiStream/blob/7c94a6a673d4d60e927dcce6792740125dc8b41b/reproduction/horn_budget_solver.py)。循環を証明の自己支持に使わない。
- [Ledger](https://github.com/xmeta/LogiStream/blob/7c94a6a673d4d60e927dcce6792740125dc8b41b/logistream/core/ledger.py), [SnapshotStore](https://github.com/xmeta/LogiStream/blob/7c94a6a673d4d60e927dcce6792740125dc8b41b/logistream/core/snapshot_txn.py), [follow view](https://github.com/xmeta/LogiStream/blob/7c94a6a673d4d60e927dcce6792740125dc8b41b/reproduction/snapshot_follow_view_dev.py), [制御単一照会フロー](https://github.com/xmeta/LogiStream/blob/7c94a6a673d4d60e927dcce6792740125dc8b41b/reproduction/controlled_answer_flow_dev.py)。Cのフローは信頼された直列ホスト内の限定対照で、旧pinの再利用・配送時鮮度・実認証を保証しない。

### 共通の不変条件

1. 原記録・権限・信頼済み pin が信頼の根。派生状態、証人、loop、外部モデル、キャッシュ、候補選択だけでは新しい事実や権限を作らない。
2. 完全な対象原本の事実集合 F、順序付き規則 R、照会 q を固定する。正の証拠は事実または原本の規則IDと順序付き前提参照で確立し、未導出の原子を前提に使わない。二重前提を重複省略しない。非導出は安全な切断 U の存在を検査する。候補拒否 INVALID は命題の偽ではない。UNKNOWN、NONDERIVED、明示的否定、NOT_IN_SNAPSHOT の意味を混同しない。
3. 証拠成立の各時点と認可/配送の時点は異なる。版・epoch・原本tip・主体・scope・policy更新、規則順変更、証拠撤回、ABA（値が戻っても版変化）、検査器変更、所有者変更では共有を失効させ、許可された現在の原本を独立再検査する。旧原本や権限を巻き戻さない。
4. 保存・共有する不変状態と一時作業状態を分離する。共有を採用するには、各受信側の物理的所有期間と論理的IDを確認する。保存/外部送達用の証拠を生存期間の短い借用参照へ置換しない。
5. 総予算を更新時・準備時・中断時・候補選択時・検査時・出力時に共通計上する。未完了、失敗、棄権、タイムアウト、OOM を分母から除去しない。論理tick、要素複製数、序列化byte、CPU、壁時計、RSSを別指標として扱う。

## 4. 最優先の設計3案

以下は元の3設計方向である。L1/L2/L5の結果は各方向の一部における限定検証/反証であり、3案の完全実装や全体性能を確認したものではない。L3は追加候補、L4は横断的な証拠コピー削減案である。

### 4.1 安定ID・dirty frontier/COWによる厳密閉包と証跡（L1の部分検証）

反復の中心を、正の有限 ground Horn の最小不動点に置く。S_0=F、S_{t+1}=S_t∪{h | (h←b_1,…,b_m)∈R, 全b_i∈S_t} の厳密整数またはビット集合演算を候補とする（空body等は原本契約の適用範囲に従う）。有限の単調な追加だけなら有限回で固定点に達し、末尾反復は結果を変えない。撤回や訂正は別版であり、単に既存集合を増分し続けてはいけない。現在原本から影響成分を安全に失効・再計算し、独立な部分だけを共有する。原本atom/ruleの安定IDは、固定正規化規約・全順序付き規則表に束縛し、規則IDが同じ番号に見えるだけで別版へ証拠を移さない。fact/rule編集の依存辺からdirty frontierを作り、伝播が完了するまで未確定域を保持して公開しない。局所再計算済みページを不変COWで共有できる場合にだけ共有し、版付き逆依存/影響境界の完全性を別途検証する。広域影響では全再計算へ退避する。安定ID・任意規則訂正からdirty frontierまでの一体的実装は未検証である。根拠を「保持可能な妥当証人」と「既定の新鮮正準証人」で分け、正準出力契約を勝手に変更しない。

- 入力：完全な F/R、固定版、ordered rule IDs、原本に対応した目標。候補：局所 dirty-component の再計算と Copy-on-write、影響範囲外の不変ページ参照。比較：既存の需要駆動・全再計算・retained witness を同原本、同予算、同出力型で。
- **限定機能成立、retained を正準置換する案は NO-GO。** 独立記録では3規則系×64 root集合×(初期・1toggle・順序付き2toggle)=8,256状態、6目標で49,536照会/arm。38,786 VERIFIED、10,750 NONDERIVED、すべて元原本検査に合格。192単一Boolean stepも一致。retained正証人の5,630件で正準証拠列が異なり、native fact優先3,541、同一目標rule/別DAG1,321、別rule768。元checker総tick222,439→237,128。1←0に既導出のfact1をADMITすると、retainedの長い妥当証人と新鮮なFact1証拠はどちらも検査に合格するが、同じ出力ではない。
- 512原子の4更新ケース各512照会=2,048/arm（1,528 positive/520 negative）。独立局所削除では成分8、63/64ページ参照共有、人工的混合課金 canonical22,855 vs full26,505。中心削除では成分512、0/1共有、25,124 vs25,120で小退行。疎な代替支持追加で閉包変化なしでもretained6件の証拠差、各検査+4。正準局所COWは **HOLD**。混合課金は物理費用でなく、full側の上流root構築等も完全に同じではない。float32閾値差の消失例も記録され、浮動小数の閾値を決定に採用しない。
- 実装候補は原本差分を受け、旧ページ不変・ dirty component の全正準照会一致、更新上限・失敗時旧状態維持、scope/policy/verifier pinの再承認を満たす場合だけ試験。局所優位だけで中心/普通経路の退行を相殺しない。

### 4.2 整数/bitset共有遷移と証拠に基づく停止（L1/L2の部分検証）

有限正Hornの同一演算を整数またはbitset状態に適用し、反復数を固定ブロックの大きさから独立にする。厳密step関数の状態一致で固定点に達したことは、対象領域・原規則が完全で初期状態が正しい場合にのみ使う。目標の正証明は早期に独立検査し、非導出は固定点到達そのものを外部候補の信用にせず、完全原本への切断条件・目標 membershipで確定する。単にrootやstep countが同じ、確率や数値損失が閾値内、loopが長いという理由では停止判定をVERIFIEDにしない。L1の192厳密stepとL2の同一切断共有は別々の有限検証であり、共有遷移kernelの本体統合やすべての途中停止安全性を証明していない。

**L2：同じ不変切断 U の元規則検査を一度だけ共有。**

同一原本の非導出候補 U について U∩F=∅、かつ各原規則 h∈U が少なくとも一つの前提 b∈U を含むことを全順序付き R に対して確認する。初期 F が U を含まず、規則発火も U を生成できないため、帰納的に最小モデルと U は交わらない。q∈U に限り非導出証明として使える。さらに実候補の受付は、宣言領域 0..n−1 と同じ exact int 型（bool/異型除外）を事実・目標・規則head/body・Uの全memberに要求し、前提を省略せず元規則を全走査する。完全な形式・文脈pin（元規則順序等を含む）・元checker受理・U全memberのdomain検査を満たす場合だけ、同じ実体の完全な不変 frozenset を強参照と元check tickで一回のバッチ内に束縛する。別実体・外部デコードでの値一致や抽象定理だけでは共有しない。per-query cap と残余累積total capを維持し、U外等は原checkerへ残余予算内でfallbackする。予算不足ならUNKNOWN。証拠や権限をバッチ外へ持ち越すのではない。

- **限定機能・論理PASS、既定化はNO-GO、opt-in実用はHOLD。** 59記録788要求（758対照、30受付拒否）、36同packet、5予算差、18受付専用記録。baseline 661 NONDERIVED/3 VERIFIED/10 INVALID/84 UNKNOWN、paired候補674/3/10/71、受付分を含む候補UNKNOWN101。増分15と減分2を相殺して採用しない。
- 中心U512、K512同一object：元check tick785,920→1,535、元checker呼出512→1、明示的論理課金1,048,064→3,071（1,535元check+512領域走査+512lookup+511membership+1insert）。identity5,956 B、出力1,008,018 B、反復証拠メンバー262,144は変わらない。独立U8/K8：元tick3,712→464、課金3,776→488、出力454 B同値。時間やRSSへの換算はしない。既に信頼済み完全閉包がある場合はK個のmembershipだけで判定できるため、未知の外部証拠を独立検査するこの方式より強い対照として維持する。
- 反例：K1充分予算で2,047→2,049課金、同一総cap2,047では旧NONDERIVED→候補UNKNOWN。等価な別実体8個で元tick12,280不変、管理+16、receipt8。per-query cap1,534全UNKNOWN、1,535/1,536で全8件（充分総予算）。総cap2,047では1→0、2,051では1→2、2,063/2,064では1→8。独立小反例でもK1 cap12で旧N→候補UNKNOWN、U外・低予算では勝手にINVALIDにせず、外部異物比較/hashの呼出0を確認。
- 実用にするには実入力で同一実体の負証拠が十分頻繁に出ること、より低費用の完全閉包contractを使えないこと、通常K1・別実体・小cap・更新混在の全非劣化を先に検証する。同値値dedup、wire省略、別版越しの共有は未設計/未検証で本案に含めない。

### 4.3 版・scope付き需要coneと未完了checkpointの限定再利用（設計、L5で必要性の一部だけを検討）

入力は固定原本・goal・authority pin・予算とする。目標から元規則の全producerと前提へ逆向きに到達する需要coneを候補領域とし、型・順序・所有者・版・scope・主体・tip/epoch・policy・verifierを同じ完全pinに束縛する。元規則の候補外部との依存を落とさず、仮に最適化された探索領域を使っても正の証明または切断は元の完全順序規則で検査する。許可境界が変わればconeそのものも派生状態として失効させ、原本と現在の権限で再構築する。

同一pin、同じ未完了照会、同じ所有者、同じ累積予算の範囲でのみ途中状態をcheckpointとして再利用する設計とする。保存候補は需要cone cursor、未解決課題、順序付き待機/作業queue、既検査root、保留候補証人、独立検査のcursorと費用台帳である。中断は推論結果ではなく未完了。正の証明/切断と権限のすべての検査を終えるまでは部分証拠を公開しない。異なる照会、版、scope、主体、誤ったpin、同値に戻ったABA、外部認可変更では状態の引継ぎを拒否し、新規の信頼済み原本確認から開始する。同じ事実集合に見えても別版を同一とみなさない。永続checkpointの再起動耐性・改ざん耐性・実同時実行・共有cone一般同値性は未設計/未検証。

現 [cone/forward/slice_resume](https://github.com/xmeta/LogiStream/blob/7c94a6a673d4d60e927dcce6792740125dc8b41b/reproduction/horn_budget_solver.py) と [原本検査付きarm](https://github.com/xmeta/LogiStream/blob/7c94a6a673d4d60e927dcce6792740125dc8b41b/reproduction/horn_indexed_original_dev.py) は既存の強い対照である。L5（後述）では粗yieldとhard Stopの限界を純メモリの同一予算下で確認したが、版/scope付きcone＋持続checkpointの実装を行っていない。厳密な論理quantumと進捗維持が実用で必要と確認できる場合のみ、粒度・所有・無効化・完全検査を一括で設計し、既存coarse continuationないしsuspendedで充分なら新規機能を作らない。L1の局所成分結果、L2の一バッチreceipt、L3の別世界laneを本案の途中状態越境や永続checkpointの検証として流用しない。**設計HOLD**。

## 5. 追加候補・横断的な補助設計

### 5.1 L3：同じ原本の反実仮想を別laneで扱う追加候補

同一固定規則順・原本から、複数の除去候補をそれぞれ独立した世界/事実maskとして準備する。原本と各branchの版、label、除去集合、残事実、対象と保護目標を完全に束縛する。bit lane共有は同じ遷移演算を効率よく適用する候補生成に過ぎない。各laneの証人は当該世界の全順序付き元規則と事実で個別に検査する。別laneの根拠や採否を持ち込まない。保護対象・根拠撤回・分岐固有の欠落、cycle、未観測phaseを分母に含める。反実仮想世界を現行知識に登録しない。

- A: 実#209原本assessment、B: 共通元原本/index＋world個別FIFO、C: bit-lane閉包の有限対照。独立検証CPython実行で27paired記録×12指標324一致。十分な予算82ケース/arm（13 EVIDENCE_MATCH/67 REJECTED/2 INVALID）、334要求phase/arm（267 VERIFIED/63 NONDERIVED/4 UNOBSERVED）。全体802候補/3,214要求phase/arm、720予算境界候補/arm。個々の証拠4,245件（A 1,310、B 1,554、C 1,381）を元checkerと独立真偽/切断で再検査。誤った完全判定/別branch根拠受理0。A-B 93、B-C 18件の証拠順序/bytes差は妥当性不良ではないが、正準互換性を否定する。
- 充分cap下人工混合work（A/B/C）：K1 107/167/232、K2 191/228/279、K8 750/587/557、K64 6,000/3,708/2,922。K64 B/C元check839、出力56,304 B、証拠256、証拠メンバー336、16差。B peak lane witness10+原本11、C 同時440+11、mask論理704bits（RSSではない）。Cの複合操作192を4プリミティブとして加算すると+576、shift65も加算する感度計算3,563（代替測定ではない）。
- K64総cap512: 決定5/6/0、1,024:10/15/0、4,096:43/64/64。per-case cap512/充分totalでは64/64/0、128では64/0/0。小K退行と低cap UNKNOWN増があり、**既定/群非劣化はNO-GO、充分資源のhigh-K研究だけHOLD**。
- 原著者の保存rawに全lane witness DAG・各導出起源/順/時点・全個別証拠bytesまでは記録されていない。独立再検査で確認した証拠はあっても、未保存の内部履歴を再構成して既存記録と扱わない。次候補ではworld/branch/元rules/premises、lane→branch pin、起源、順序、各phase完整証拠/bytes/hash、停止位置を事前固定。K0/65不正な外枠は不成立であり空連言成功にしない。構造受付とper-caseの上限を別々に強制する。実ACL/branch認証/DB/GPU/物理性能は未検証。



### 5.2 L4：同じ全prefix証拠の即時消費に限定した借用ビュー

旧比較対象 [ClosureCache::derive](https://github.com/xmeta/LogiStream/blob/7c94a6a673d4d60e927dcce6792740125dc8b41b/rust/semantic-kernel/src/prepared/incremental.rs) は見える全prefix（無関係な先行stepも含む）をowned proofへ複製する。旧比較対象 [revision_benchmark](https://github.com/xmeta/LogiStream/blob/7c94a6a673d4d60e927dcce6792740125dc8b41b/rust/semantic-kernel/examples/revision_benchmark.rs) の一部は証拠を即時検査しlenを数え、その場で破棄する。この狭い消費方法だけを対象とし、opaque ProofView と所有者参照・sliceの寿命を明示する設計とした。元と同じlookup/Nodes/Fuel/各step/refの検査/ordered prefixを維持し、所有cloneだけを外す。別Arcで同じ構造を許容する元verifyの意味をpointer比較に変更しない。wire/persistence/後で消費する証拠はowned経路を維持し、旧viewは新版へ持ち越さない。

- 有限Python source model 独立検証：2,756 derive対（164候補/84 NONDERIVED/2,508 UNKNOWN）、2,390 verify対、276 wire境界、author13記録完全一致。低予算で完了済みclone1,294が破棄される事例を含み、borrow modelの部分view出力なし。元証拠全prefix/検査同値の模型。
- 既存CLI K1/16形状、12更新×8条件 計816要求（432positive/384 absence）、模型の所有Step複製219,120→0、参照108,312/String438,240/引数payload2,847,738 Bの論理複製差。検査・走査は同じ。24,004,014 Bはhypothetical owned wireであって測定メモリではない。K64はCLI実行外の仮想3,072要求で、Step749,808は実測ではない。
- 私的Rust r1 patch4path/7hunk（incremental.rs、prepared.rs、revision_benchmark.rs、borrowed_prefix.rs よりなる）について、元owned経路と追加viewの制御/verifyテキスト比較、全45 Rust source pinの照合、独立JS有限static oracle確認済み。6 snapshot×7 query=42（26候補/16非導出）、positive derive境界1,060対（104候補/956UNKNOWN）、absence明示96対/補助48、verify933対（104true/829false）、malformed808、wrong terminal26拒否のstatic想定検査。当時の4integration+2unit+1compile-fail docは原稿の試験数で**静的検討時の実行0**。静的PASS≠Rustコンパイル/borrow checker/実行成功。後記#563で実Rust・寿命/境界試験・自然CI・独立査読・統合後受入を確認したが、静的算術の値を物理計測に読み替えない。旧契約、既定modeに変更なし。
- r2追加の独立静的検証（同一最終Snapshot・異なる履歴）：原r2 manifest SHA bd25dc12ad6bd27f04359dfd7e8620c1c372e545c1ee6934edbcc014fdaab5d5 の16部を査読者が照合したと記録。r1原本保全、r1→r2差分は既存integration test内の1hunk、113行追加・削除0、3本のproduction Rustファイルは原byte不変。独立JavaScript有限source/算術oracleで、同じ最終Snapshot version1 / facts {a,z} / ordered r0(q←a) に対し、a先行履歴はgoal prefix [a,q(r0→0)]、z先行履歴は [z,a,q(r0→1)]、freshは [a,z,q(r0→0)]。a先行はderive4/verify3論理費、他はderive5/verify4。cap (fuel,nodes)=(5,2),(4,3),(5,3) の9対は、a先行3Candidate、z先行およびfresh各1Candidate/2UNKNOWN、計5Candidate/4UNKNOWN。各cache内でowned/viewの状態、全prefix、論理費が同じになることを模型で確認した。cap不足で完成済みowned cloneが2個破棄される場合も借用側の部分viewは出ない。異なる履歴同士の証拠byteや予算を同一と仮定しない。
- 追加代替根拠 r0(q←a), r1(q←b) の2履歴は、同じ最終構造で [a,q(r0→0)] と [b,q(r1→0)] の別個の証人を持ち、両者とも元規則ID・順序付き後方参照・終端goalに対する独立模型検査を通過（2/2）。正準化による改変は不要。このr2追加検討自体は静的算術oracleに限る。4integration+2unit+1compile-fail docはr1から数不変で、r2独立静的検討時の実Rust実行0、型/寿命/fmt/clippy/実試験/CI/物理計測は未実施だった。後の実Rustの結果は次節に区別し、静的値のみを物理改善・既定採用の証明にしない。

#### L4 #563 の実Rust・独立査読・統合後受入（限定opt-in、2026-12-27）

- [Issue #562](https://github.com/xmeta/LogiStream/issues/562) → [PR #563](https://github.com/xmeta/LogiStream/pull/563)。旧r2候補actual [956df1a5aff7752e9bd60ae171aeed76a84f107c](https://github.com/xmeta/LogiStream/commit/956df1a5aff7752e9bd60ae171aeed76a84f107c) の自然kernel job [160930225771](https://github.com/xmeta/LogiStream/actions/runs/52047420240/job/160930225771) ではcheck、Rust137試験、意図したcompile-fail E0505、Clippy成功後にfmtのみ失敗し、後続のground differential/benchmark等はNOT_RUN。旧候補失敗を隠さず、新r3は試験ファイルのfmt-only 5hunk修正、production3path原byte不変。新HEAD [4b7d6ecd7e92523853cff075461ad6e1ec035e5c](https://github.com/xmeta/LogiStream/commit/4b7d6ecd7e92523853cff075461ad6e1ec035e5c)、新actual [278946c1bbe3ea82686dd4282c533f16ce16ce10](https://github.com/xmeta/LogiStream/commit/278946c1bbe3ea82686dd4282c533f16ce16ce10) は親旧base7c94a6a…と新HEAD、tree353bd61257f0cdcb523e5713b793176b9af5effd。自然4実job終了後の[当該HEAD独立正式票](https://github.com/xmeta/LogiStream/pull/563#pullrequestreview-6518938828) は03:24:42Z、03:28:39Zの独立した行政的squashで [b8ed4b45ffe5013d436a98e29e067e99027072a7](https://github.com/xmeta/LogiStream/commit/b8ed4b45ffe5013d436a98e29e067e99027072a7)、単一親7c94a6a…、承認actualと同tree、旧1,300 blob不変で1,304blob、変更3＋追加1、#562のみ閉鎖、親#74/#76/#358維持。
- base7c94a6a…、承認actual278946c1…、postmerge b8ed4b45… の自然4実jobずつ（計12）の実checkoutと全終端successを独立記録で確認。固定CIは基準 [Registry](https://github.com/xmeta/LogiStream/actions/runs/52038619470) / [Rust+Lean](https://github.com/xmeta/LogiStream/actions/runs/52038619395) / [Reference](https://github.com/xmeta/LogiStream/actions/runs/52038619416)、候補 [Registry](https://github.com/xmeta/LogiStream/actions/runs/52048725546) / [Rust+Lean](https://github.com/xmeta/LogiStream/actions/runs/52048725510) / [Reference](https://github.com/xmeta/LogiStream/actions/runs/52048725564)、統合後 [Registry](https://github.com/xmeta/LogiStream/actions/runs/52050717908) / [Rust+Lean](https://github.com/xmeta/LogiStream/actions/runs/52050717925) / [Reference](https://github.com/xmeta/LogiStream/actions/runs/52050717883)。統合後Reference終端03:43:21Z。同じ旧source比較と新ソースを異なる試験版として固定した。
- Rust 1.85.1 のcheck/test/Clippy(-D warnings)/fmt実成功。基準130、新候補137、統合後137（旧130全名/結果一致、追加4integration+2unit+1compile-fail doc=7、期待E0505はdoc-test成功）。借用view の所有者固定、同一構造Snapshotと同一cache内prefix/参照/費用、cap境界・異なる履歴と代替証人、malformed拒否・owned wireの保持を対象。ground differential 18,432 status比較／独立検査positive証明12,288。旧revision 144processes×3版/旧kernel benchmark54行×3版の論理値一致、既存allocation/wire/compiler guardsも自然CIで成功。これらは実行結果であるが旧modeの論理的回帰の比較であり、環境差のある旧物理時間から速度非劣化は主張しない。
- Reference frozen12＋1,805×2、3版すべて全名・順序・結果・skip26一致、A2 9/B2 13/C12/architecture index7非skipを維持。Registry163×3の検査行は一致し、Leanは実行28件の検査名・結果が3版で完全一致、toolchainも保全（第二suiteのfilteredは12/14/14で、追加2unitがLean選択外となったことと整合し、物理性能の比較ではない）。新borrowed testのみをRust側で追加し、旧Python/CI/索引・既定mode・元契約は保持。
- 現版実装は [incremental.rs](https://github.com/xmeta/LogiStream/blob/b8ed4b45ffe5013d436a98e29e067e99027072a7/rust/semantic-kernel/src/prepared/incremental.rs) / [prepared.rs](https://github.com/xmeta/LogiStream/blob/b8ed4b45ffe5013d436a98e29e067e99027072a7/rust/semantic-kernel/src/prepared.rs) / [revision_benchmark.rs](https://github.com/xmeta/LogiStream/blob/b8ed4b45ffe5013d436a98e29e067e99027072a7/rust/semantic-kernel/examples/revision_benchmark.rs) / [borrowed_prefix.rs](https://github.com/xmeta/LogiStream/blob/b8ed4b45ffe5013d436a98e29e067e99027072a7/rust/semantic-kernel/tests/borrowed_prefix.rs) の4path。実体blobは上記列順で27f7220fe8981369578e145bda7bb6e27ee733e7、2da1c8a8d1f108a8e424341a84ac02e892a272c0、e3fcc30cc1addfbdfb401d052a745e41c6a72848、4a7cce443c773fa4b43cbed33b69ead022379468。本草案で4実sourceのbyte/SHAを読取り、統合後独立記録と一致した。原specのborrowed viewは即時消費だけ、旧版/別主体/後で使うwireには流用しない。
- **限定機能としてACCEPTED（opt-inだけ）。実用性・物理性能・正式採用HOLD。** 新CLI 2mode `incremental_view` / `rebuild_view` の物理比較は0実行（NOT_RUN）、新経路の実CPU/RSS/p95/allocator/全ライフサイクルと通常経路の物理非劣化は未評価。既存4modeの実CI測定は新2modeの代替でない。Python模型のStep複製数・仮想wire bytesは引き続き論理量。候補002全体の実装済み主張、既定変更、性能昇格ではない。草案編者は原Git source・独立記録を読み取ったのみ、CIログの原文再取得・Rust/物理再実行はしていない。

### 5.3 L5：必要な場合のみ固定論理quantumと状態の安全な中断継続

既存 [forward](https://github.com/xmeta/LogiStream/blob/7c94a6a673d4d60e927dcce6792740125dc8b41b/reproduction/horn_budget_solver.py) のgeneratorはqueue popごとの粗粒度yieldであり、Meterのhard Stopでは状態が失われる。[#204 checkpoint](https://github.com/xmeta/LogiStream/blob/7c94a6a673d4d60e927dcce6792740125dc8b41b/reproduction/horn_scc_completion_dev.py) は同一探索内の切断候補判定、[#69](https://github.com/xmeta/LogiStream/blob/7c94a6a673d4d60e927dcce6792740125dc8b41b/docs/horn-suspension-dev.md) は未解決前提の同一照会内再開、[delta](https://github.com/xmeta/LogiStream/blob/7c94a6a673d4d60e927dcce6792740125dc8b41b/reproduction/horn_delta.py) は検査済み証拠、[linked attempt](https://github.com/xmeta/LogiStream/blob/7c94a6a673d4d60e927dcce6792740125dc8b41b/reproduction/horn_linked_attempt_dev.py) は別試行のpin束縛であって、停止したkernelの安全な中断復帰とは異なる。既存方式で十分な需要には新方式を作らない。

- 固定4合成fixture fanout128/seed64/chain32/無根cycle24、各合算cap512・総2,048・Q16（dispatch1+core15、論理的仮定）。直接4/4（3V1N）core1,073+dispatch4=1,077。既存generatorの粗粒度RRを保持した強対照でも同じ4証拠、1,073+113=1,186。next単体最大130/65/97（proof export）/72（cut export）、checker65/73。index込みQ超過11、全jobのindex準備完了後（global post-setup）8。全job共通のsetup費はindex core370+dispatch4=374論理tick。global post-setupの4job観測待ち最大143/131/197/201論理tickであり、全期間や個々のjobのindex完了後の値ではない。
- 事前indexだけ保持した強いrestart対照は4UNKNOWN、core1,939+109=2,048。全jobのindex準備完了後（global post-setup）は最大turn16・待ち48であっても決定0。index込みではQ超過3が残るので、全工程がQ内とはみなさない。Stop後generatorの閉塞・再next証拠なし、search/check/suspended stopは部分証拠なしUNKNOWN。既存slice_resumeは4/4決定、suspendedはfanout/seedの検索4tickと有利、chain/cycle97〜159、#204 off218N/cone・scc cap511UNKNOWN（特定合成fixtureのみ）。独立査読は222raw timeline行・unit再集計一致、独立native再実行は未実施。
- 必要性は**厳密な論理quantum内で同じ総予算の進捗と回答品質を維持する製品要求がある場合に限る**。実際の要求/待ち時間基準は未確認、実装HOLD。概念としてowner別にphase、seed/pop/fanout cursor、待ちqueue、proof/cut export、検査cursorとcumulative meterを持ち、次のcharge直前の安全境界でyieldし、同演算を二重実行しない。中断に例外でスタックを破棄して再実行する方式を既定にしない。全phaseをQ内に収めるならindex・checker・出力も対象にする。既存native checkerを独立oracleとして、相当する全検査を完了した場合のみ公開する。永続化や他主体/他版へ移動するstateは未設計どおり不可。pin/owner違い、訂正、取消、総予算切れは破棄・再確認。物理時間とは別であり、未計量のsort/alloc/hash/serialize/OS効果をQで保証しない。

### 5.4 L6：既存の強い共有対照を踏まえた費用帰属（実装STOP）

これは候補の新機能でなく、固定旧 [f06caa62b418f3c6d280a46b4362709b1b485c9c](https://github.com/xmeta/LogiStream/tree/f06caa62b418f3c6d280a46b4362709b1b485c9c) のCELLxGENE r3保存行に対する独立source/論理算術の補足検討。72対中66決定対・6UNKNOWN対、各arm同じ66/72・6/72、全144結果で132決定・12UNKNOWNの全分母と元証拠を査読者が確認した記録を使用する。現状の基準は [horn_bind_dev](https://github.com/xmeta/LogiStream/blob/7c94a6a673d4d60e927dcce6792740125dc8b41b/reproduction/horn_bind_dev.py) の順序付き元規則identity束縛と [horn_budget_solver](https://github.com/xmeta/LogiStream/blob/7c94a6a673d4d60e927dcce6792740125dc8b41b/reproduction/horn_budget_solver.py) のsuspended限定producer-onlyである。近似/別版の証拠再使用を許容しない。

- 9head+59body occurrences=68 index tick/完全arm。baseline72評価×2arm=144build/9,792tick、trial48評価×2arm=96build/6,528tick。保存r3全差6,565tickのうち3,264tickは24評価を省けた分のindex費。この差は成功recheck時の原証明・全cut検査の省略を意味しない。57recheck中24成功（48元checker）・33binding/形状拒否（計量tick0）。最終は各arm6UNKNOWN（双方のgoalがNONDERIVED/NONDERIVEDであり、cap切れ・checker不良によるものではない）。recheck回数と最終決定分母を区別し、原本検査や出力の課金は維持する。
- 同一評価内2buildを1buildにするだけのgross上限は4,896/22,371 ≈21.8855%（72の代替mode行を合算した費用帰属分母であって、全体速度や実用負荷の集約指標ではない）。評価ごとの2bind tickのみを仮定すれば4,752論理tickとなるが、所有・破棄・構造比較・実際の寿命/再build/CPU/RSS/p95を含まない。既存のidentity再利用＋suspended producer-only（index 9tick）を強対照として、シリーズ内初回1build・毎arm1bindのsource算術では whole 4,565→3,401、cone 6,746→4,860、suspended 1,847→1,548。これも保存完了trace上の反実仮想であり、実装または再測定ではない。whole/coneにproducer-onlyを流用しない。
- 別実体で等価な規則コピー比較は1+9+59=69tickで68tick再buildより高く、遅い不一致は再build費も発生。低cap反例（元の空規則/goalが既知事実、suspended、cap2）では元checker込みのVERIFIEDが無条件bind1を加えるとUNKNOWNになるというsource算術。新しい共有indexを既定化する非劣化証拠なし。順序付き完全原規則の同一性と証拠・回答・観測/文脈/ACLの妥当性は別であり、原検査・不変証拠export・同一累積cap・失敗時棄権・旧pin無効化を省かない。
- **限定静的費用帰属PASS、新module実装STOP。** 既存共有強対照を上回る実用途の必要性・低capを含む品質非劣化・全ライフサイクル物理性能が未確認。実kernel/runner/CI/物理再計測は実施していない。将来は同じ完全順序付き規則表が反復する実需要、cold/warm、訂正/失効、実資源費、全分母を固定した比較が初めて必要になったときだけ再評価する。L6を新本体構成や002既定変更にしない。

## 6. 原証拠・検証状態・再現範囲

以下は検討時点の独立私的記録のSHA-256識別子であり、公開済みファイルURLや本候補の正式レビューではない。外部公開前には権限内で必要な原本・派生結果を固定Gitファイルとして紐づけること。原文を取得していない一次記録や保存されていない観測の再生成は行わない。本版草案の作成者はL1作者manifest（SHA a669fa496813f26f219c3af5836f4d41913ca1fd4de8b8b42f94640c65c693a8）とL4初期作者manifest（SHA 9cb9b1c42676bafb8eace38239dee19fae4e84e6d99597e9c7aadab27d738355）も正確な原文を取得した。ここでは各独立記録の結果を整理するのであり、新たに全実験の全rawを取得・再生したものではない。対象試験の原データ未取得部分や保存されていない履歴は独立記録が明示する限界に従う。v2の独立文書査読は21参照・15raw parts・31原artifact・20source pinと索引の保存原文を照合したが、GitHub/CI生ログ、旧版文書・README・validatorの全生ソース、WSP一次資料本文、PM最初の発話原文は再取得していない。v3もそれらを新たに直接取得・検証していない。v4では固定現版のGit tree・版管理README、索引、旧7詳細文書、validator原文、L4実4sourceを新たに直接取得し、旧版全保持、候補命名/親/第一行/PROPOSED/null/currentの静的構造整合を確認（実ファイルvalidator実行は未実施）。WSP一次資料本文とPM元発話原文は今回再取得しておらず、外部WSP数値は元著者報告と先行取得記録に基づく着想で、独立再現・独立一次資料査読ではない。正式公開前には該当一次資料と実validator自然CIを別途固定確認する。

| 検討 | 独立記録SHA-256 | 状態 |
|---|---|---|
| L1 | ada22d939c556518f0ce20109e58df0c898214d342976538a70ed1a53984db12 | 有限実行・正準差反証。Rustはsource確認のみ。 |
| L2 | 14ae50387462d03d353457d5617059c85c0feb6158e208d56c885e6a281c1ef2 | 元raw再集計＋独立純Python fixture。物理性能なし。 |
| L3 | 67c2864e6312979d947286c6fc86dc9139699cf8734ba51d4e230364035fb964 | 有限native証拠検証。内部lane完全原履歴は保存されていない。 |
| L4 source model | 1b07bd6f1cadf8c45fb1a6a7736a2b115bd039331c80f49b9aa65eb6dbba6890 | 有限Python模型とRust source確認。 |
| L4 Rust r1 static | 37c5d3f757fb454624eb5aef4c6cebec4ffcb39080807d4e0128e311e0b0c7ba | 静的差分とoracle。当時の実Rust・寿命・性能は未確認。 |
| L4 Rust r2追加 static | a47c4f28de43bb6a5cd52ea9f8e4e67e76e761a9a7aede84900f848e8e407efb | 9cap対/2代替証人の純JS oracle、production差分なし。当時の実Rust・CI・物理NOT_RUN。報告SHA270a6fcd44ac30050bb51c004cea515567277d6e0629eecdb946c6498e7f3049。 |
| L4 #563 r3 fmt-only記録 | f232520b152ae8ebb3738a912ec298894b95197079c5b565f9b23d1c48a76dbf | 旧fmt失敗を残しtestのみ修正、実3prod不変。 |
| L4 #563正式独立査読 | 81c19ff3f4f4a5a3959c9dd3c23f809d61a10a2abef31153cd3e04955a5ac196 | 原HEAD/actual、実自然CI/正式票の完全照合。 [公開票](https://github.com/xmeta/LogiStream/pull/563#pullrequestreview-6518938828)。 |
| L4 #563統合記録 | 034e37ebc506d7b65a5cdb207cf7e65b6dfa29fe0a5a02bf254d81270fc93adc | 期待HEAD squash/親/tree/固定blob確認。 |
| L4 #563統合後独立最終受入 | 6adcd34f2779ef9a6f329dacdd26fd123ef1e2e61c1db45e63bf23f61f2fb535 | main自然4実job終端・三版回帰・限定opt-in ACCEPTED。新2mode物理NOT_RUN。 |
| L5 | 302e3be6ce6df89013a7d7f8cad337be6970e18286db35146041ba56efdbcbfc | author原実行の独立raw/source/算術検証、独立native再試験なし。 |
| L6 費用帰属 | 51a701bd635cf5c3f3ab3b75e2af1fa3909788a93c5926c7c972735f19eb0f96 | 独立保存行/元source算術、実装STOP・物理NOT_RUN。草案v3では査読receipt原文のみ取得し、全raw/元source再取得や再実行はしていない。 |
| 002-r1草案v2 独立文書査読 | fe239495c27b1702446e28d0194edaaf979aac8f59a2a253c4eef2d11d14bc4e | 私的静的文書PASS/P1-P2なし、報告SHA 3fadb37e94c34afd3ac6551f3bad605da8d1d4335709d1887135beef015fdf17。v3では査読明確化3点、L6補足、E2進捗を反映。その後v3独立文書査読あり。 |
| 002-r1草案v3 独立文書査読 | 8366800bb2dac6c2de1de8bdaff5b102574d930131266fb41e21fd1f72f8f0ec | P1/P2なし・静的文書PASS、L6のP3分母明確化（v4反映）。報告SHA c0896e760f3ec5bf37e0a8878e1b5874810ec9c863d3c35087d345abdf9137c6。v4公開・独立正式査読とは別。 |

検討固定旧版→旧文書基盤7c94a6a…のC統合は [#559](https://github.com/xmeta/LogiStream/pull/559)、[正式独立査読](https://github.com/xmeta/LogiStream/pull/559#pullrequestreview-6518467497)、[統合後Reference自然CI](https://github.com/xmeta/LogiStream/actions/runs/52038619416) を参照する。固定統合後main実checkout4/4、Reference 1,805×2、新規C12×2、旧1,793×2名/順序/結果/skip26一致、限定Cの受入であってL4/候補002の実装受入ではない。L4は別途前述#563で限定opt-in受入、候補002全体とは別。この照合の保存記録には以前同一pathに二つのSHA報告があり、現行正本 SHA30bbe29e58c20970ca5001814cc857608d3c0a07a1c4956468acd033184bdc59 を未変更で保全した。旧報告SHA a85aeaa8e5496b63fc78d86b33e5cadc18338fb2765ef766071b054dbbbb92b9 は原文未取得のため内容差はUNKNOWN。CIの正本4ログ、固定tree、2原文は現行証拠で照合済みで、旧記録の再生成や架空の原文主張はしない。

## 7. 受入条件と比較計画（未実施）

今後の各実用経路は独立したIssueと候補差分で評価する。次の項目を実験前に固定し、後から有利な群・試行・指標に変更しない。小規模合成対照に合格しても全体性能・採用未確定。すべての条件を満たすまでcurrent変更・版昇格を禁止する。

| 評価項目 | 事前固定する基準 |
|---|---|
| 比較対照 | 現行A-DIRECT、既存最強経路（信頼済み完全閉包、fresh原checker、正準全再計算、同じ原本の適切な既存suspended/粗yield、owned prefix）、候補それぞれ。品質/予算/原本順序/測定環境を同一とする。 |
| 負荷 | 通常小K・大K、同一/別実体証拠、局所/中心/競合更新、追加/撤回/expire/ACL/ABA・無関係部分、正/負/棄権、cold/warm・同一最終状態で異なる履歴、長証拠/分岐/資源不足と例外、全部分母。実用途で出現頻度を観測し同一条件に固定。 |
| 品質 | 誤VERIFIED/誤非導出、旧/不可視根拠、主体・版跨ぎ誤用、予算逸脱は0。既定が要求する正準証拠bytes/順序の完全一致、または別契約として明示的受入（既存契約を黙って変えない）。欠損・UNKNOWN増で品質を偽装しない。各負荷で期限内検査済み正答率が事前非劣化条件を満たすこと。 |
| 物理・論理の費用 | CPU時間、壁時計、p95応答時間（訂正→検査済み回答も計測）、物理ピークRSS、同時保持状態/allocator可能なら計測、準備・書込み/訂正・再構築・維持・照会・検査・出力・後処理全ライフサイクル。native tick・論理unit・証拠byteは別列。実用負荷ごとに全必須指標非劣化、少なくとも一指標の事前固定した改善幅と不確実性基準成立。 |
| 手順 | 実環境・バージョン・予算・固定原本/編集/照会順序・seed・paired反復・標本数・非劣化許容幅・実用改善幅・区間判定/停止条件/失敗計数を事前登録。正常/失敗/OOM/UNKNOWN/timeoutを含める。安全性緩和、cold/warm片側省略、速いだけで品質低下、選択後の恣意的再試験を認めない。 |
| 独立性 | 実装非関与者が原本/出力/全同一条件を再確認、固定HEAD独立査読、必須自然CI、統合後main同SHA自然CIと正式受入。静的検査や合成論理結果を物理性能・承認の代わりにしない。 |

特にL4 r2 の同一最終snapshot・別履歴のprefix/証人/元verifier/予算境界は、r3のfmt補正を経て#563で実Rust限定機能、自然CI、独立正式査読、統合後自然CI・独立最終受入まで成立した。これはL4 opt-in開発対照の限定受入であり、候補002全体の実装または既定化でない。候補002-r1の詳細記録は別のIssue、固定文書・索引差分の独立査読、自然CI、統合後確認を経て公開できる形に整える。L2/L3/L5を通常経路に混ぜる承認ではない。別系統のE2 [#561](https://github.com/xmeta/LogiStream/pull/561) は旧base [7c94a6a673d4d60e927dcce6792740125dc8b41b](https://github.com/xmeta/LogiStream/tree/7c94a6a673d4d60e927dcce6792740125dc8b41b) / HEAD [600207b2d84e6d280209cbe2287ca911d34f183e](https://github.com/xmeta/LogiStream/commit/600207b2d84e6d280209cbe2287ca911d34f183e) / actual [400576cb879dc4c944ec95b31ee8df59ca3ab4eb](https://github.com/xmeta/LogiStream/commit/400576cb879dc4c944ec95b31ee8df59ca3ab4eb) だけの独立技術receipt SHA 52521f29a4b83670f24dce96d81bd2965ae030e2cb371f558de6ccc57ca06fbd を保存。旧候補の自然4job・base/actual実checkout・Reference1,821×2（旧1,805×2全一致、新E9/native7、skip26維持）は歴史的技術PASS。外部の[正式票](https://github.com/xmeta/LogiStream/pull/561#pullrequestreview-6518703087)の本人出典・実装非関与provenance未解決、独立承認扱い不可。#563統合後受入時に#561は旧baseのDraft/open・未統合、main前進のためこのCI/票を新候補へ流用しない。新候補・自然CI・独立承認は未成立。E2を本候補の効果の証拠にせず、操作も行わない。実用負荷、物理環境、反復数、閾値が未固定で、L4新物理比較も実施していない。文書の静的構造合格やL4限定機能合格だけで正式採用・昇格しない。

## 8. 採否と復帰

- 現時点ではLSA-0を維持。候補002-r1は固定研究案。L1 retained正準置換、L2/L3既定化は反証を保存してNO-GO。L1正準局所、L2同一実体外部cut、L3 high-K、L5厳密量子は個別条件のHOLDであり、一般採用ではない。L4即時借用は#563の限定opt-in機能のみACCEPTED、物理性能・通常経路採用・候補全体はHOLD。L6は既存共有強対照・低capを理由に新規実装STOP。
- 候補を公開するときは旧index/旧詳細ファイル/研究台帳を不変とし、別Issue→固定差分→独立査読→自然CI→統合後確認の手順で記録する。新記録は schema_version1 の candidate 1行追記のみ。現行はLSA-0、implementation_sha null、promotion null。L4サブ機能統合済のGit SHAは証拠参照であり、候補全体のimplementation_shaを埋めない。採用に必要な全検証条件を満たしたときだけ別の採用版番号と版ファイルを追加する。
- 退行・予算逸脱・不正根拠・旧権限・不明な結果を検出した場合は候補経路を停止、現行の信頼済み元原本検査による既定直接経路へ残余累積予算内で戻す。残余予算で完全検査まで終えられない場合はUNKNOWNとし、予算を付け替えたり根拠を省いたりしない。候補の派生状態/未確定証人、保留中stateを隔離または破棄し、現在の原記録/tip/主体/閲覧権限で再確認する。古い知識/権限を自動復旧しない。すでに採用済みの場合の復帰記録は旧版を書き換えず、版管理規約に従い新しい採用版として記録する。

この案には原著のモデル重みの導入、候補全体の新kernel実装、本体の既定経路変更、物理性能の認定、正式な研究台帳変更、アーキテクチャ昇格は含まれない。
