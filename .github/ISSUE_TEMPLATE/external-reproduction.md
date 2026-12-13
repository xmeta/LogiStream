---
name: External reproduction report / 外部追試報告
about: Report an independent re-run of a LogiStream experiment (see docs/external-replication.md)
title: "[Repro] experiment name — environment"
labels: area:evaluation
assignees: ''
---

<!-- Thank you. Please follow docs/external-replication.md. Mismatches and failures are as valuable as matches. -->

## Independence / 独立性

- [ ] I am not a member of, or contractor for, the LogiStream development team. / 開発主体の構成員・委託先ではない。
- Affiliation (optional) / 所属（任意）:
- Relationship to the authors, if any / 開発者との関係（あれば）:

## Permission / 利用許諾

- [ ] The maintainers may quote this report, its numbers and attached files in the repository and the paper, with attribution as stated below. / 本報告・数値・添付を、下記の表記でリポジトリと論文に引用してよい。
- Attribution (name, handle, or "anonymous") / 表記:

## What was run / 実行内容

- Commit (`git rev-parse HEAD`):
- Command(s):
- Experiment(s): e.g. `reproduction.platform_replay`

## Environment / 環境

- OS / CPU / RAM:
- Python and NumPy (`python -VV`, `python -c "import numpy; numpy.show_config()"`):
- Thread settings (`OPENBLAS_NUM_THREADS`, `VECLIB_MAXIMUM_THREADS`, …):

## Result / 結果

- `python -m reproduction.platform_replay --verify <folder>` output:
- Attach `manifest.json` (and, if possible, the two replay JSON files as a zip).
- Any deviation, error, or step you had to change / 不一致・エラー・手順の変更:
