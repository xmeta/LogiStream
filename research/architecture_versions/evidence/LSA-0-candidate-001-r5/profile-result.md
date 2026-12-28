# Finite selector cProfile diagnosis — actual single instrumented run

Pre-registered plan: [profile-plan.md](profile-plan.md). After completion of the other independent physical raw review and explicit authorization of the single run, executed exactly one read-only in-memory Python 3.12.16 -I -S -B run on the identified dedicated Dot Cloud. A small pre-execution wrapper checked runner/payload SHA-256 against frozen values and printed PREEXEC_HASHES_VERIFIED before compiling and executing the frozen runner. Runner 1d299eb22a401fb3c919fa2c355ae0cd75b1770d2767498285f8d7401795db67; payload 705917e78989f4f49c440fd349f7c000be657277a6ce24b646e2f1a004a01527; private selector 963589357110c697698fc778e0753eeb205c6338d23e90a193d581c3431ec165; all six original blob/SHA checks passed. No filesystem/pycache writes, no user PC, dependencies, external network, GitHub or CI. No further physical measurement.

## Conditions and logical result
Warmup 8 full 8-request sequences per series/arm; profiled 128 independent sequences x8 requests per arm. A_same_valid and B_version_context_alternation, suspended mode, same per-request cap4096, same original fixed profile. B order direct then selector; A selector then direct. New selector per sequence; label/inputs preconstructed. Full direct-vs-selector outcome quality/binding and independent original facts, proof and cut checked outside the profile: both series 1024/1024 matched (all decided, UNKNOWN0 each). Two additional scope guards abstained without evidence/cost and next request initialized fresh. Actual native evaluate/recheck and selector wrappers were profiled; all expected call counts asserted. A direct201728 vs selector49408 logical ticks (1024→128 evaluate, 0→896 recheck). B direct=selector214400 ticks; both evaluate1024, recheck0, selector unmatched896.

## Instrumented profile (milliseconds, actual one run)
All timing is from cProfile, not an uninstrumented speed test. Cumulative time overlaps descendants, so do not add inclusive rows. Profiler overhead is not independently calibrated; ordering, scheduling, tracing, allocations, Python runtime variation may alter these numbers. No statistical interval, CPU/RSS or end-to-end performance comparison.

| Series/arm | total profiled elapsed | runner cumulative | evaluate cumulative | recheck cumulative | step cumulative |
|---|---:|---:|---:|---:|---:|
| B direct | 234.033 | 233.906 | 232.518 | 0 | 0 |
| B selector | 278.644 | 278.575 | 264.218 | 0 | 277.066 |
| A direct | 242.425 | 242.355 | 240.517 | 0 | 0 |
| A selector | 97.003 | 96.929 | 26.659 | 57.783 | 92.157 |

| Selector function | actual calls B/A | B self / B cumulative ms | A self / A cumulative ms |
|---|---:|---:|---:|
| _exact_key | 1024/1024 | 0.617 / 2.548 | 0.741 / 1.738 |
| _key_shape | 2816/2816 | 3.891 / 4.108 | 2.461 / 2.664 |
| _same_key | 896/896 | 0.499 / 2.676 | 0.581 / 2.248 |
| Selection.__init__ | 1024/1024 | 1.589 / 1.589 | 1.331 / 1.331 |
| RecheckSelector.__init__ | 128/128 | 0.112 / 0.112 | 0.437 / 0.437 |
| step | 1024/1024 | 6.035 / 277.066 | 2.398 / 92.157 |

B total profile function calls 497,538→507,266 (+9,728); A 467,970→143,490. In B equal native work counts and cap do not imply equal measured native inclusive time: runner gap44.670 ms, evaluate cumulative gap31.700 ms, residual runner-exclusive-of-evaluate gap12.970 ms. Selector step less evaluate cumulative is12.848 ms; A step less evaluate and recheck cumulative is7.715 ms. These are accounting differences in the instrumented run, not causal apportionment of the separately observed unprofiled B regression. Most B timing gap is inside native evaluate despite equal eval/ticks, so the cause of the physical regression is not established. Keep default direct and current selector HOLD for any generalized speed/quality adoption.

## Narrow improvement candidate, not implemented
The actual 2,816 _key_shape calls include 1,024 when capturing current keys and another 1,792 from _same_key (896 prior-decided comparisons x2). B's alternating exact cases always differ in schema or organism (5 schema mismatches and 2 organism mismatches per eight requests). A safe one-change candidate is to rewrite _same_key only: first validate both key containers as exact tuple/length7; compare seven fields in order, checking each corresponding pair's exact allowed types before any comparison, using is for enum/bool and exact built-in str/None for remaining values. Reject immediately on mismatch. Any true match must still validate and compare all seven fields; invalid values in earlier or later positions never call foreign equality/hash/string conversion; prior key corruption fails closed; current capture and real native recheck, source/rule binding, proof/cut validation, scope and fallback residual cap remain unchanged. Thus B could avoid repeatedly validating irrelevant trailing fields; A matching cases still validate all necessary fields. Do not assume removed call count converts into a speed improvement; inline checks might trade against calls, and A improvement must remain. If pursued: one implementation change, adversarial left/right key shape tests for every field with Bomb equality/hash/str, fixed 6 existing tests and 72x3 results, identical cap/receipt accounting, independent paired physical non-inferiority incl A/B/C and all modes in separately authorized conditions. Selection construction has finite self cost but still carries required immutable result/tick/route metadata; no proposal to delete or alter it based on this profile; any alternative representation must preserve compatibility. No code changes in this card, no additional runs, no version promotion.

## Raw actual receipt

```json
{
  "python": "3.12.16",
  "warmup_series_per_case_arm": 8,
  "measured_series_per_case_arm": 128,
  "queries_per_series": 8,
  "cap": 4096,
  "mode": "suspended",
  "source_checks": [
    {
      "path": "reproduction/horn_budget_solver.py",
      "sha256": "3b69f4adf9923dfcaf89a8bd00e77d9bf45ce2bed9f453fadefb247d7bee1eb2",
      "blob": "db5908e663d9007e5a39425be1e3450a5a4ef9c5",
      "bytes": 11912
    },
    {
      "path": "logistream/core/_horn_original_evidence.py",
      "sha256": "570e4eb8f4b52d9d45d13fa73475c691283026b635d2c5072e44039b844de17f",
      "blob": "2755ab3b8cf2a865fb274454dcb4cc490d4a8faf",
      "bytes": 1601
    },
    {
      "path": "logistream/core/semantic_core.py",
      "sha256": "19cb4f2a078a84d2dbacc74ae37c6d84866e434fbec4cf1a91a884ea755274fa",
      "blob": "48374f835b3554c767af78c69c5a308b1169def4",
      "bytes": 6138
    },
    {
      "path": "reproduction/horn_original_check.py",
      "sha256": "08720c1e474b94b6da2bf4418e611c2987ce3b85a0620b57eb87cc999619d1ab",
      "blob": "45c85dedc6c1507ff0f8a42437195303d973bac5",
      "bytes": 1658
    },
    {
      "path": "reproduction/horn_indexed_original_dev.py",
      "sha256": "9aa7353f8a44fb42d2d6465f8849a8ce28588a0a6e449eb51aef185aa76a072e",
      "blob": "52b2a4b7d63134c49483c363b2335d8c88f7d0b1",
      "bytes": 3303
    },
    {
      "path": "reproduction/cellxgene_sex_profile_dev.py",
      "sha256": "602596184bd4eb11913fc6fc377830e07e224acfa3d20c590b5e71a966b1a2b4",
      "blob": "b949e18c7a07187b7cb0ae1bb79a411fccfdd220",
      "bytes": 11211
    }
  ],
  "draft": {
    "path": "reproduction/cellxgene_recheck_selector_dev.py",
    "sha256": "963589357110c697698fc778e0753eeb205c6338d23e90a193d581c3431ec165",
    "blob": "3cf4aec557ccef44792a4fce63c4dfe983bcc872",
    "bytes": 5636
  },
  "qualities": "complete exact A/B quality and binding+manual proof/cut matched",
  "scope_checks": 2,
  "reports": {
    "B_version_context_alternation": {
      "order": [
        "direct",
        "selector"
      ],
      "comparison": {
        "requests": 1024,
        "decided": 1024,
        "unknown": 0,
        "direct_ticks": 214400,
        "selector_ticks": 214400,
        "selector_rechecks": 0,
        "selector_full": 1024,
        "selector_recheck_ticks": 0,
        "selector_full_ticks": 214400,
        "route_INITIAL": 128,
        "route_UNMATCHED": 896
      },
      "profiles": {
        "direct": {
          "profile_entries": 47,
          "profile_all_calls": 497538,
          "profile_total_self_seconds": 0.233935829,
          "profiled_elapsed_ns": 234033252,
          "functions": {
            "native.evaluate": {
              "calls": 1024,
              "recursive": 0,
              "self_seconds": 0.006700143,
              "cumulative_seconds": 0.23251834400000002
            },
            "native.recheck": {
              "calls": 0,
              "recursive": 0,
              "self_seconds": 0,
              "cumulative_seconds": 0
            },
            "_exact_key": {
              "calls": 0,
              "recursive": 0,
              "self_seconds": 0,
              "cumulative_seconds": 0
            },
            "_key_shape": {
              "calls": 0,
              "recursive": 0,
              "self_seconds": 0,
              "cumulative_seconds": 0
            },
            "_same_key": {
              "calls": 0,
              "recursive": 0,
              "self_seconds": 0,
              "cumulative_seconds": 0
            },
            "Selection.__init__": {
              "calls": 0,
              "recursive": 0,
              "self_seconds": 0,
              "cumulative_seconds": 0
            },
            "RecheckSelector.__init__": {
              "calls": 0,
              "recursive": 0,
              "self_seconds": 0,
              "cumulative_seconds": 0
            },
            "RecheckSelector.step": {
              "calls": 0,
              "recursive": 0,
              "self_seconds": 0,
              "cumulative_seconds": 0
            },
            "runner": {
              "calls": 1,
              "recursive": 0,
              "self_seconds": 0.000983706,
              "cumulative_seconds": 0.23390571400000001
            }
          }
        },
        "selector": {
          "profile_entries": 53,
          "profile_all_calls": 507266,
          "profile_total_self_seconds": 0.27860603300000003,
          "profiled_elapsed_ns": 278644190,
          "functions": {
            "native.evaluate": {
              "calls": 1024,
              "recursive": 0,
              "self_seconds": 0.0077961390000000005,
              "cumulative_seconds": 0.264217915
            },
            "native.recheck": {
              "calls": 0,
              "recursive": 0,
              "self_seconds": 0,
              "cumulative_seconds": 0
            },
            "_exact_key": {
              "calls": 1024,
              "recursive": 0,
              "self_seconds": 0.0006173410000000001,
              "cumulative_seconds": 0.002547906
            },
            "_key_shape": {
              "calls": 2816,
              "recursive": 0,
              "self_seconds": 0.003890605,
              "cumulative_seconds": 0.004107995000000001
            },
            "_same_key": {
              "calls": 896,
              "recursive": 0,
              "self_seconds": 0.000498657,
              "cumulative_seconds": 0.002676087
            },
            "Selection.__init__": {
              "calls": 1024,
              "recursive": 0,
              "self_seconds": 0.001588956,
              "cumulative_seconds": 0.001588956
            },
            "RecheckSelector.__init__": {
              "calls": 128,
              "recursive": 0,
              "self_seconds": 0.000111811,
              "cumulative_seconds": 0.000111811
            },
            "RecheckSelector.step": {
              "calls": 1024,
              "recursive": 0,
              "self_seconds": 0.006035471000000001,
              "cumulative_seconds": 0.277066335
            },
            "runner": {
              "calls": 1,
              "recursive": 0,
              "self_seconds": 0.0009743140000000001,
              "cumulative_seconds": 0.278575468
            }
          }
        }
      }
    },
    "A_same_valid": {
      "order": [
        "selector",
        "direct"
      ],
      "comparison": {
        "requests": 1024,
        "decided": 1024,
        "unknown": 0,
        "direct_ticks": 201728,
        "selector_ticks": 49408,
        "selector_rechecks": 896,
        "selector_full": 128,
        "selector_recheck_ticks": 24192,
        "selector_full_ticks": 25216,
        "route_INITIAL": 128,
        "route_RECHECKED": 896
      },
      "profiles": {
        "selector": {
          "profile_entries": 54,
          "profile_all_calls": 143490,
          "profile_total_self_seconds": 0.09696018,
          "profiled_elapsed_ns": 97003414,
          "functions": {
            "native.evaluate": {
              "calls": 128,
              "recursive": 0,
              "self_seconds": 0.0009437820000000001,
              "cumulative_seconds": 0.026658541
            },
            "native.recheck": {
              "calls": 896,
              "recursive": 0,
              "self_seconds": 0.004937913,
              "cumulative_seconds": 0.057782956
            },
            "_exact_key": {
              "calls": 1024,
              "recursive": 0,
              "self_seconds": 0.000740933,
              "cumulative_seconds": 0.001737714
            },
            "_key_shape": {
              "calls": 2816,
              "recursive": 0,
              "self_seconds": 0.002460602,
              "cumulative_seconds": 0.002664183
            },
            "_same_key": {
              "calls": 896,
              "recursive": 0,
              "self_seconds": 0.000581029,
              "cumulative_seconds": 0.002248431
            },
            "Selection.__init__": {
              "calls": 1024,
              "recursive": 0,
              "self_seconds": 0.00133113,
              "cumulative_seconds": 0.00133113
            },
            "RecheckSelector.__init__": {
              "calls": 128,
              "recursive": 0,
              "self_seconds": 0.000436684,
              "cumulative_seconds": 0.000436684
            },
            "RecheckSelector.step": {
              "calls": 1024,
              "recursive": 0,
              "self_seconds": 0.002397951,
              "cumulative_seconds": 0.09215672300000001
            },
            "runner": {
              "calls": 1,
              "recursive": 0,
              "self_seconds": 0.003921246000000001,
              "cumulative_seconds": 0.09692908400000001
            }
          }
        },
        "direct": {
          "profile_entries": 47,
          "profile_all_calls": 467970,
          "profile_total_self_seconds": 0.24238428200000003,
          "profiled_elapsed_ns": 242425021,
          "functions": {
            "native.evaluate": {
              "calls": 1024,
              "recursive": 0,
              "self_seconds": 0.009764168,
              "cumulative_seconds": 0.24051733100000003
            },
            "native.recheck": {
              "calls": 0,
              "recursive": 0,
              "self_seconds": 0,
              "cumulative_seconds": 0
            },
            "_exact_key": {
              "calls": 0,
              "recursive": 0,
              "self_seconds": 0,
              "cumulative_seconds": 0
            },
            "_key_shape": {
              "calls": 0,
              "recursive": 0,
              "self_seconds": 0,
              "cumulative_seconds": 0
            },
            "_same_key": {
              "calls": 0,
              "recursive": 0,
              "self_seconds": 0,
              "cumulative_seconds": 0
            },
            "Selection.__init__": {
              "calls": 0,
              "recursive": 0,
              "self_seconds": 0,
              "cumulative_seconds": 0
            },
            "RecheckSelector.__init__": {
              "calls": 0,
              "recursive": 0,
              "self_seconds": 0,
              "cumulative_seconds": 0
            },
            "RecheckSelector.step": {
              "calls": 0,
              "recursive": 0,
              "self_seconds": 0,
              "cumulative_seconds": 0
            },
            "runner": {
              "calls": 1,
              "recursive": 0,
              "self_seconds": 0.001338334,
              "cumulative_seconds": 0.242354968
            }
          }
        }
      }
    }
  }
}
```

### Derived instrumented accounting

```json
{
  "B": {
    "directRunnerMS": 233.90571400000002,
    "selectorRunnerMS": 278.575468,
    "profiledElapsedDeltaMS": 44.610938,
    "runnerDeltaMS": 44.669753999999976,
    "nativeEvalDeltaMS": 31.69957100000001,
    "nonNativeRunnerDeltaMS": 12.970182999999968,
    "selectorStepExcludingNativeMS": 12.848419999999972,
    "functionCallsDelta": 9728
  },
  "A": {
    "directRunnerMS": 242.354968,
    "selectorRunnerMS": 96.92908400000002,
    "selectorStepExcludingNativeMS": 7.715226000000013
  }
}
```

## Publication provenance

This public derivative replaces the original storage path with a relative link and generalizes the approval role. Original report SHA-256 `909895d0e6dd81a5e19af9a22767708643ac08248dd3d01a6de91c1cf69a0714`. The embedded actual receipt/derived accounting and numeric conclusions are unmodified; report bytes differ from the original.
