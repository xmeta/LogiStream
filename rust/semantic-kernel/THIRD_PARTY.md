# Phase 1 third-party use inventory (2026-12-12)

Scope: the Phase 1 reference kernel and its existing reproduction CI, at
main `15023e02564a6602d0f64d2305157c6196f68ff7`, tree `0ace8aebb0fe998d80666601f1d784409883d2cc`.
This is a source-license and observed-use assessment for repository development
and CI, not a comprehensive SBOM, wheel cryptographic verification, copyright
assignment, legal opinion or distribution clearance.

## Owner policy

The owner expressly authorized public repository development for CI. The
root LICENSE continues to reserve rights in original materials to xmeta
to the extent those rights are held or validly assigned. Third-party rights
are excluded. No open-source license is granted to original LogiStream
materials by public visibility. No change to root LICENSE, package
licensing, source data, external software or manuscript is made here.

## Inventory and usage

Actual main CI runs 48963549818 (Rust job 150598063892) and 48963549697
(Python job 150598063935) established the tool versions and wheel filename
below. Cargo.lock contains only the local logistream-semantic-kernel 0.1.0
package; no external Rust crates. The Phase 0 accepted main to this baseline
comparison contains 35 added source/test/document/configuration files, with
no changes to existing Python source, numerical results, requirements,
manuscript or root LICENSE. This comparison alone does not prove the provenance
of every line.

| Asset / use | Version / evidence | Upstream terms consulted | Decision and conditions |
| --- | --- | --- | --- |
| Rust toolchain / std | 1.85.1, rustc 4eb161250 | [COPYRIGHT](https://github.com/rust-lang/rust/blob/1.85.1/COPYRIGHT) (MIT/Apache-2.0 with separately identified third-party components) | external build/test tool, not vendored; preserve notices and check linked components before binary distribution |
| Python | 3.13.5 | [LICENSE](https://github.com/python/cpython/blob/v3.13.5/LICENSE) (PSF and included terms) | external interpreter for reference tests, not redistributed here |
| NumPy | 2.3.5, numpy-2.3.5-cp313-cp313-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl in CI log | [LICENSE.txt](https://github.com/numpy/numpy/blob/v2.3.5/LICENSE.txt), [bundled source terms](https://github.com/numpy/numpy/blob/v2.3.5/LICENSES_bundled.txt), [Linux wheel notice](https://github.com/numpy/numpy/blob/v2.3.5/tools/wheels/LICENSE_linux.txt) | externally installed for numerical reference, BSD-3-Clause main license, notices and nonendorsement conditions on redistribution; no wheel vendored |
| OpenBLAS / LAPACK | NumPy bundled; OpenBLAS 0.3.30 in numpy.show_config | Linux wheel notice above; BSD-3-Clause / BSD-3-Clause-Open-MPI | no bundling by LogiStream, preserve applicable notices if later redistributed |
| GCC runtime / libquadmath | identified by upstream Linux wheel notice | GPL-3.0-or-later WITH GCC-exception-3.1 / LGPL-2.1-or-later | review actual linked libraries and redistribution obligations if shipping a binary or wheel; no independent bundle here |
| actions/checkout | observed 11d5960a326750d5838078e36cf38b85af677262 | [LICENSE](https://github.com/actions/checkout/blob/11d5960a326750d5838078e36cf38b85af677262/LICENSE) MIT | hosted CI action, not vendored |
| actions/setup-python | observed a26af69be951a213d495a4c3e4e4022e16d87065 | [LICENSE](https://github.com/actions/setup-python/blob/a26af69be951a213d495a4c3e4e4022e16d87065/LICENSE) MIT | hosted CI action, not vendored |
| pip | 26.3.1 observed in setup log | [LICENSE.txt](https://github.com/pypa/pip/blob/26.3.1/LICENSE.txt) MIT | external package installer; vendored dependencies have separate terms |
| Ubuntu runner, system tools | ubuntu-24.04; GNU time, shell, Python3, rustup, etc. | platform-provided external execution environment | not shipped as LogiStream assets; no exhaustive OS image or transitive toolchain licensing claim |

Upstream license files were consulted directly at the cited version tags or
observed action commits, not copied into LogiStream. Tags are source references,
not proof of the exact downloaded wheel bytes or all installed notices. No
binary payload was obtained for this review. The listed use is ordinary
unmodified external execution, not redistribution of those dependencies.
There is no basis in the inspected declared dependencies to require
relicensing the original Rust kernel for this development use. This is a
scoped assessment; release decisions require separate artifact-specific
license/notice checks, including the actual bundled wheel contents,
toolchain components and any corresponding-source obligations.

## External references and future integration

The existing paper cites literature and describes a separately supplied
DeltaStream reference. The PDF itself is not in the tracked tree. No new
quotation, figure, reference text, model weight, external dictionary, parser
implementation or external proof-system code is introduced by this candidate.
The paper's citation/quotation permissions, authorship and formal publication
or redistribution remain unadjudicated; the public-development decision
does not certify them. Do not add the supplied reference PDF or other
restricted material to the public repository. Existing manuscript and
references warrant separate publication-rights review (see #23).

The prior lojban_peg_rs, lojban-lexigen and lojban-proof interface inventory
was design input only. Phase 2 must confirm exact versions, applicable
license/permission and compatibility before copying, linking or importing
code/data. Until then use original, dependency-free structured input and
controlled-language fixtures, with no external asset reuse. Independent
review must confirm this scoped inventory and acceptance applicability;
no claim that all repository history or all third-party assets were
exhaustively legally audited.
