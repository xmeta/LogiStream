from pathlib import Path
import hashlib, subprocess, sys
ROWS = [["logistream/__init__.py",0,"e69de29bb2d1d6434b8b29ae775ad8c2e48c5391","e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"],["logistream/core/__init__.py",0,"e69de29bb2d1d6434b8b29ae775ad8c2e48c5391","e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"],["tests/__init__.py",0,"e69de29bb2d1d6434b8b29ae775ad8c2e48c5391","e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"],["LICENSE",1215,"45c0775c1505fe7ae2d6f338da2dd823a4e1f593","a2137db72705d870e51bd70c6c31eec3e15a2e925e4acb7a757e9074368d1543"],["logistream/core/gkr.py",20726,"271a9858066bd8af55b5dc78db2db3fea84ef1d8","32144faa0265ee2135a5bb8ffca7b3d723a20b9405dbaec94c4d32145834a5a2"],["reproduction/gkr_correction_dev.py",3591,"75b2038b3a7c649c3c8348cfeea1a23cce69e0ab","178c895c10b9190f3e84d6a51040aae3f0ca58d53aff99b8760d4778259a96d9"],["reproduction/gkr_correction_calibration.py",3125,"f8ac86a5e812b1e43f97dd58493e0593d88ee8ef","a649f14a57681fdc1dbd5c29ba933e4544d9d20e22c03fad0b7cc4f87cbeebd4"],["reproduction/gkr_correction_routes_dev.py",4108,"19b1abaf74b7fe784ced60eae690e8428cdd143e","791791ae8a12b4ad9f28433da4453f6b420cfe0e40a4ae969611a0f66021b7c7"],["reproduction/gkr_correction_dry.py",12273,"b0f42fd82cb9b93c0991e3113adc352af2feabf8","34e131ae1193ffcfd2735dce70bb52b353435cbf8e0aa546ba0d3dce89134556"],["tests/test_gkr_correction_dry.py",13055,"918dc129cd920da7e8628432336f24b0f734a82b","9ea7a8745b01c2a29184f7c43faf73492f2b4b2f037f76bab801c9305f43a876"]]
ROOT = Path(__file__).resolve().parents[1] / "test-fixtures" / "gkr208_v3"
def guard(root):
    files = {name for name, *_ in ROWS}
    directories = {p.as_posix() for f in files for p in Path(f).parents if p != Path(".")}
    seen = set()
    if root.parent.is_symlink() or root.is_symlink() or not root.is_dir():
        raise ValueError("invalid closure root")
    for path in root.rglob("*"):
        rel = path.relative_to(root).as_posix()
        if path.is_symlink() or (rel not in files and rel not in directories):
            raise ValueError("unexpected closure member: " + rel)
        if rel in directories and not path.is_dir():
            raise ValueError("expected directory: " + rel)
        if rel in files:
            if not path.is_file() or path.stat().st_mode & 0o7777 != 0o644:
                raise ValueError("expected regular mode-0644 file: " + rel)
            seen.add(rel)
    if seen != files:
        raise ValueError("missing closure files")
    for name, size, blob, raw in ROWS:
        data = (root / name).read_bytes()
        if (len(data) != size or hashlib.sha256(data).hexdigest() != raw
                or hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest() != blob):
            raise ValueError("wrong closure bytes: " + name)

PROBE = r"""
import importlib, pathlib, sys, sysconfig
root = pathlib.Path.cwd()
modules = ("logistream", "logistream.core", "logistream.core.gkr", "reproduction",
    "reproduction.gkr_correction_dev", "reproduction.gkr_correction_calibration",
    "reproduction.gkr_correction_routes_dev", "reproduction.gkr_correction_dry",
    "tests", "tests.test_gkr_correction_dry")
def require(ok):
    if not ok:
        raise SystemExit("closure import mismatch")
require(sys.path[0] == "")
stdlib = pathlib.Path(sysconfig.get_path("stdlib")).resolve()
for extra in sys.path[1:]:
    p = pathlib.Path(extra).resolve()
    require(p == stdlib or p == stdlib / "lib-dynload"
            or (p.parent == stdlib.parent and p.name == f"python{sys.version_info.major}{sys.version_info.minor}.zip" and not p.exists()))
for name in modules:
    mod = importlib.import_module(name)
    p = root.joinpath(*name.split("."))
    if name == "reproduction":
        require(mod.__spec__.origin is None and list(mod.__path__) == [str(p)])
    elif p.is_dir():
        require(pathlib.Path(mod.__spec__.origin) == p / "__init__.py" and list(mod.__path__) == [str(p)])
    else:
        require(pathlib.Path(mod.__spec__.origin) == p.with_suffix(".py"))
import unittest
suite = unittest.defaultTestLoader.loadTestsFromName("tests.test_gkr_correction_dry")
def identities(group):
    for item in group:
        if isinstance(item, unittest.TestSuite):
            yield from identities(item)
        else:
            yield item.id()
require(list(identities(suite)) == ["tests.test_gkr_correction_dry.Rehearsal.test_all_fresh_children","tests.test_gkr_correction_dry.Rehearsal.test_bad_source_or_input_blocks_every_slot","tests.test_gkr_correction_dry.Rehearsal.test_exact_contract_rejects_bool_and_oversized_counts","tests.test_gkr_correction_dry.Rehearsal.test_failed_rows_do_not_vanish","tests.test_gkr_correction_dry.Rehearsal.test_misrouted_or_inconsistent_result","tests.test_gkr_correction_dry.Rehearsal.test_schedule_precedes_launch","tests.test_gkr_correction_dry.Rehearsal.test_strict_parsing_and_row_local_rejection","tests.test_gkr_correction_dry.Rehearsal.test_trace_tampering_is_rejected_without_removing_other_rows","tests.test_gkr_correction_dry.Sources.test_bad_control_identity_and_counters_preserve_other_pairs","tests.test_gkr_correction_dry.Sources.test_equal_internal_history_cache_and_snapshot","tests.test_gkr_correction_dry.Sources.test_same_answers_and_trace_across_balanced_controls","tests.test_gkr_correction_dry.Sources.test_source_visibility_and_generation_fail_closed"])
print("gkr-dry-208-v3: 12 test IDs and import origins verified by separate probe")
"""
def main():
    guard(ROOT)
    flags = [sys.executable, "-B", "-E", "-S"]
    try:
        subprocess.run(flags + ["-c", PROBE], cwd=ROOT, check=True)
        subprocess.run(flags + ["-m", "unittest", "-v", "tests.test_gkr_correction_dry"],
                       cwd=ROOT, check=True)
    finally:
        guard(ROOT)

if __name__ == "__main__":
    main()
