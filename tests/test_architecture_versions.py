"""Structural architecture-version checks; not proof of live Git/CI/approval."""
import copy
import json
from pathlib import Path
import re
import tempfile
import unittest
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1] / "research" / "architecture_versions"
SHA = re.compile(r"[0-9a-f]{40}")
VERSION = re.compile(r"LSA-(0|[1-9][0-9]*)")
CANDIDATE = re.compile(r"(LSA-(?:0|[1-9][0-9]*))-candidate-[0-9]{3,}-r[1-9][0-9]*")
REPO = r"https://github\.com/xmeta/LogiStream/"
RECORD_KEYS = {"id", "kind", "status", "parent", "base_sha",
               "implementation_sha", "path", "promotion"}
PROMOTION_KEYS = {"candidate", "issue", "pr", "review", "head_sha", "main_sha",
                  "ci", "postmerge_ci", "validation"}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def match(pattern, value):
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None



def pinned_report_url(value):
    if not isinstance(value, str) or not value.startswith(
            "https://github.com/xmeta/LogiStream/blob/"):
        return False
    if any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in value):
        return False
    try:
        url = urlsplit(value)
        if (url.scheme != "https" or url.netloc != "github.com"
                or url.query or url.fragment or "?" in value or "#" in value):
            return False
        parts = url.path.split("/")
        if (len(parts) < 6 or parts[:4] != ["", "xmeta", "LogiStream", "blob"]
                or not match(SHA, parts[4])):
            return False
        for part in parts[5:]:
            if not part or re.search(r"%(?![0-9A-Fa-f]{2})", part):
                return False
            decoded = unquote(part, errors="strict")
            # '%' also rejects nested/double encoding instead of normalizing twice.
            if (decoded in ("", ".", "..") or any(c in decoded for c in "/\\%?#")
                    or any(ord(c) < 32 or ord(c) == 127 for c in decoded)):
                return False
    except (ValueError, UnicodeError):
        return False
    return True


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "duplicate JSON key")
        result[key] = value
    return result


def regular(root, path):
    target = root / path
    require(target.is_file() and target.resolve() == target, "missing or indirect file")
    return target


def validate(root):
    root = root.resolve()
    data = json.loads(regular(root, "index.json").read_text(encoding="utf-8"),
                      object_pairs_hook=unique_keys)
    require(type(data) is dict and set(data) == {"schema_version", "current", "records"},
            "index shape")
    require(type(data["schema_version"]) is int and data["schema_version"] == 1,
            "schema")
    require(type(data["records"]) is list and data["records"], "records")
    records = {}
    paths = set()
    for row in data["records"]:
        require(type(row) is dict and set(row) == RECORD_KEYS, "record shape")
        i, k, p = row["id"], row["kind"], row["parent"]
        require(isinstance(i, str) and i not in records, "ID duplicate or type")
        require(match(SHA, row["base_sha"]), "base SHA")
        require(p is None or isinstance(p, str), "parent type")
        if k == "baseline":
            require(i == "LSA-0" and p is None and row["status"] == "BASELINE"
                    and row["implementation_sha"] == row["base_sha"]
                    and row["promotion"] is None, "baseline")
            expected = f"versions/{i}.md"
        elif k == "candidate":
            m = CANDIDATE.fullmatch(i)
            require(m is not None and m.group(1) == p and row["status"] == "PROPOSED"
                    and row["implementation_sha"] is None
                    and row["promotion"] is None, "candidate")
            expected = f"candidates/{i}.md"
        elif k == "version":
            require(i != "LSA-0" and match(VERSION, i) and p is not None
                    and row["status"] == "ADOPTED"
                    and match(SHA, row["implementation_sha"]), "version")
            expected = f"versions/{i}.md"
        else:
            raise ValueError("kind")
        require(row["path"] == expected and expected not in paths, "path")
        doc = regular(root, expected)
        require(doc.read_text(encoding="utf-8").splitlines()[0:1] == [f"# {i}"],
                "document ID")
        paths.add(expected)
        records[i] = row
    require("LSA-0" in records and records["LSA-0"]["kind"] == "baseline", "root")
    adopted = [r for r in records.values() if r["kind"] in ("baseline", "version")]
    require([r["id"] for r in adopted] == [f"LSA-{n}" for n in range(len(adopted))],
            "adopted sequence")
    for n, row in enumerate(adopted[1:], start=1):
        require(row["parent"] == f"LSA-{n - 1}", "adopted parent")
    current = data["current"]
    require(isinstance(current, str) and current in records
            and records[current]["kind"] in ("baseline", "version")
            and current == adopted[-1]["id"], "current")
    for i, row in records.items():
        p = row["parent"]
        if p is not None:
            require(p in records and records[p]["kind"] != "candidate", "parent")
        seen = set()
        while p is not None:
            require(p in records and p not in seen and p != i, "parent cycle")
            seen.add(p)
            p = records[p]["parent"]
        if row["kind"] != "version":
            continue
        evidence = row["promotion"]
        require(type(evidence) is dict and set(evidence) == PROMOTION_KEYS, "promotion")
        c = evidence["candidate"]
        require(isinstance(c, str) and c in records and records[c]["kind"] == "candidate"
                and records[c]["parent"] == row["parent"]
                and records[c]["base_sha"] == row["base_sha"], "promotion candidate")
        require(match(SHA, evidence["head_sha"]) and match(SHA, evidence["main_sha"])
                and evidence["main_sha"] == row["implementation_sha"], "promotion SHA")
        require(match(REPO + r"issues/[1-9][0-9]*", evidence["issue"]), "issue")
        require(match(REPO + r"pull/[1-9][0-9]*", evidence["pr"]), "PR")
        require(match(re.escape(evidence["pr"]) + r"#pullrequestreview-[1-9][0-9]*",
                      evidence["review"]), "review")
        for field in ("ci", "postmerge_ci"):
            urls = evidence[field]
            require(type(urls) is list and urls
                    and all(match(REPO + r"actions/runs/[1-9][0-9]*", u) for u in urls)
                    and len(urls) == len(set(urls)), field)
        require(set(evidence["ci"]).isdisjoint(evidence["postmerge_ci"]), "separate CI")
        require(pinned_report_url(evidence["validation"]), "pinned validation report")


class ArchitectureVersionsTest(unittest.TestCase):
    def test_repository_index(self):
        validate(ROOT)

    def setUp(self):
        # Fake records independent of future real architecture versions.
        self.data = dict(schema_version=1, current="LSA-0", records=[
            dict(id="LSA-0", kind="baseline", status="BASELINE", parent=None,
                 base_sha="a" * 40, implementation_sha="a" * 40,
                 path="versions/LSA-0.md", promotion=None),
            dict(id="LSA-0-candidate-001-r1", kind="candidate", status="PROPOSED",
                 parent="LSA-0", base_sha="a" * 40, implementation_sha=None,
                 path="candidates/LSA-0-candidate-001-r1.md", promotion=None)])
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()

    def write_fixture(self, data):
        self.root.mkdir(exist_ok=True)
        for row in data["records"]:
            path = row["path"]
            if not match(r"(?:versions|candidates)/LSA-[A-Za-z0-9-]+\.md", path):
                continue
            doc = self.root / path
            doc.parent.mkdir(exist_ok=True)
            doc.write_text(f"# {row['id']}\n", encoding="utf-8")
        (self.root / "index.json").write_text(json.dumps(data), encoding="utf-8")

    def reject(self, mutate):
        data = copy.deepcopy(self.data)
        mutate(data)
        self.write_fixture(data)
        with self.assertRaises(ValueError):
            validate(self.root)

    def test_reject_malformed(self):
        for mutation in (
            lambda d: d.update(schema_version=True),
            lambda d: d.update(current="LSA-0-candidate-001-r1"),
            lambda d: d["records"][1].update(id="wrong"),
            lambda d: d["records"][1].update(parent="LSA-999"),
            lambda d: d["records"][1].update(base_sha="a" * 39),
            lambda d: d["records"][1].update(path="../escape.md"),
            lambda d: d["records"].append(copy.deepcopy(d["records"][1])),
        ):
            with self.subTest(mutation=mutation.__code__.co_firstlineno):
                self.reject(mutation)

    def test_missing_document(self):
        self.write_fixture(self.data)
        (self.root / self.data["records"][1]["path"]).unlink()
        with self.assertRaises(ValueError):
            validate(self.root)

    def test_duplicate_json_key(self):
        self.write_fixture(self.data)
        index = self.root / "index.json"
        index.write_text(index.read_text(encoding="utf-8").replace(
            '"schema_version": 1', '"schema_version": 1, "schema_version": 1', 1),
            encoding="utf-8")
        with self.assertRaises(ValueError):
            validate(self.root)

    def promoted_fixture(self):
        """Fake shape only. No evidence here represents actual GitHub objects."""
        d = copy.deepcopy(self.data)
        c = d["records"][1]
        d["records"].append(dict(id="LSA-1", kind="version", status="ADOPTED",
            parent="LSA-0", base_sha=c["base_sha"], implementation_sha="b" * 40,
            path="versions/LSA-1.md", promotion=dict(candidate=c["id"],
            issue="https://github.com/xmeta/LogiStream/issues/1",
            pr="https://github.com/xmeta/LogiStream/pull/2",
            review="https://github.com/xmeta/LogiStream/pull/2#pullrequestreview-3",
            head_sha="a" * 40, main_sha="b" * 40,
            ci=["https://github.com/xmeta/LogiStream/actions/runs/4"],
            postmerge_ci=["https://github.com/xmeta/LogiStream/actions/runs/5"],
            validation="https://github.com/xmeta/LogiStream/blob/" + "a" * 40 + "/report.md")))
        d["current"] = "LSA-1"
        return d

    def test_promotion_shape_and_fail_closed(self):
        d = self.promoted_fixture()
        self.write_fixture(d)
        validate(self.root)
        for mutate in (
            lambda x: x.update(current="LSA-0"),
            lambda x: x["records"][-1].update(id="LSA-2", path="versions/LSA-2.md"),
            lambda x: x["records"][-1].update(parent="LSA-1"),
            lambda x: x["records"][-1].update(parent="LSA-999"),
            lambda x: x["records"][-1].update(promotion=None),
            lambda x: x["records"][-1]["promotion"].pop("review"),
            lambda x: x["records"][-1]["promotion"].update(head_sha="a" * 39),
            lambda x: x["records"][-1]["promotion"].update(main_sha="c" * 40),
            lambda x: x["records"][-1]["promotion"].update(postmerge_ci=[]),
        ):
            with self.subTest(mutation=mutate.__code__.co_firstlineno):
                bad = copy.deepcopy(d)
                mutate(bad)
                self.write_fixture(bad)
                with self.assertRaises(ValueError):
                    validate(self.root)


    def test_pinned_validation_paths(self):
        d = self.promoted_fixture()
        prefix = "https://github.com/xmeta/LogiStream/blob/" + "a" * 40 + "/"
        for path in ("report.md", "docs/known%20name.md"):
            with self.subTest(path=path):
                self.assertTrue(pinned_report_url(prefix + path))
        for path in ("../main/report.md", "%2e%2e/main/report.md", "foo%2f..%2f..%2fmain.md",
                     "foo\\..\\..\\main.md", "/report.md", "./report.md", "docs//report.md",
                     "%252e%252e/main/report.md", "foo%5cbar.md", "%00report.md", "%FF.md",
                     "report.md?ref=main", "report.md#fragment", "doc%QX.md"):
            with self.subTest(path=path):
                self.assertFalse(pinned_report_url(prefix + path))
                bad = copy.deepcopy(d)
                bad["records"][-1]["promotion"]["validation"] = prefix + path
                self.write_fixture(bad)
                with self.assertRaises(ValueError):
                    validate(self.root)
        self.assertFalse(pinned_report_url(prefix.replace("github.com", "github.com.evil") + "a.md"))

    def test_current_and_adopted_sequence(self):
        d = self.promoted_fixture()
        c = copy.deepcopy(d["records"][1])
        c.update(id="LSA-1-candidate-001-r1", parent="LSA-1",
                 path="candidates/LSA-1-candidate-001-r1.md")
        d["records"].append(c)
        v = copy.deepcopy(d["records"][-2])
        v.update(id="LSA-2", parent="LSA-1", path="versions/LSA-2.md")
        v["promotion"]["candidate"] = c["id"]
        d["records"].append(v)
        d["current"] = "LSA-2"
        self.write_fixture(d)
        validate(self.root)
        for mutation in (
            lambda x: x.update(current="LSA-1"),
            lambda x: x["records"][2].update(parent="LSA-2"),
            lambda x: x["records"].reverse(),
        ):
            with self.subTest(mutation=mutation.__code__.co_firstlineno):
                bad = copy.deepcopy(d)
                mutation(bad)
                self.write_fixture(bad)
                with self.assertRaises(ValueError):
                    validate(self.root)
