"""One fixed, synthetic Lean smoke input. Host staging only; never load target code."""
import hashlib
import json
from pathlib import Path
import re
import resource
import shutil
import subprocess
import tarfile
import urllib.error
import urllib.parse
import urllib.request

VERSION = "4.35.0"
TAG = "v" + VERSION
COMMIT = "eb6cafb7290e8bd5f2937522d8d804f58f02bafc"
TOP = "lean-" + VERSION + "-linux"
NAME = TOP + ".tar.zst"
URL = f"https://github.com/leanprover/lean4/releases/download/{TAG}/{NAME}"
API = "https://api.github.com/repos/leanprover/lean4/"
DIGEST = "7289597a44543246c9227b8cae501767e095ce17f6d448b95fc4a8dc97268f6d"
SIZE = 594481375
MIB = 1 << 20
ROOT = Path("image/opt")
ARCHIVE = Path("lean.tar.zst")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


class Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        dest = urllib.parse.urlsplit(newurl)
        require(req.full_url == URL and dest.scheme == "https" and
                dest.netloc == "release-assets.githubusercontent.com", "redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch():
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}), Redirect())

    client.addheaders = [("User-Agent", "LogiStream-lean-smoke/1.0")]

    def request(stage, url, timeout):
        headers = {} if url == URL else {"Accept": "application/vnd.github+json"}
        try:
            return client.open(urllib.request.Request(url, headers=headers), timeout=timeout)
        except urllib.error.HTTPError as exc:
            if stage == "asset" and urllib.parse.urlsplit(exc.url).netloc == "release-assets.githubusercontent.com":
                stage = "asset-delivery"
            raise SystemExit(f"staging refused: {stage} HTTP {int(exc.code)}") from None

    def get(stage, path):
        with request(stage, API + path, 20) as r:
            data = r.read(MIB + 1)
            require(r.status == 200 and len(data) <= MIB, "API")
            return json.loads(data)

    ref = get("tag", "git/ref/tags/" + TAG)
    require(ref["ref"] == "refs/tags/" + TAG and ref["object"]["type"] == "commit"
            and ref["object"]["sha"] == COMMIT, "tag")
    release = get("release", "releases/tags/" + TAG)
    require(release["id"] == 410881210 and release["tag_name"] == TAG
            and not release["draft"] and not release["prerelease"], "release")
    asset, = [x for x in release["assets"] if x["name"] == NAME]
    require(asset["id"] == 634574462 and asset["state"] == "uploaded"
            and asset["size"] == SIZE and asset["digest"] == "sha256:" + DIGEST
            and asset["browser_download_url"] == URL, "asset")
    with request("asset", URL, 45) as r, ARCHIVE.open("xb") as f:
        require(r.status == 200 and int(r.headers["Content-Length"]) == SIZE, "size")
        remaining = SIZE
        while remaining:
            chunk = r.read(min(MIB, remaining))
            require(chunk, "truncated")
            f.write(chunk)
            remaining -= len(chunk)
        require(not r.read(1), "oversize")
    with ARCHIVE.open("rb") as f:
        require(ARCHIVE.stat().st_size == SIZE and
                hashlib.file_digest(f, "sha256").hexdigest() == DIGEST, "digest")
    print("release/asset bytes verified (not signature):", TAG, COMMIT, SIZE, DIGEST, flush=True)


class Stream:
    """Limit even skipped archive entries; never extract via paths in tar metadata."""
    def __init__(self, pipe):
        self.pipe = pipe
        self.left = 6144 * MIB

    def read(self, size):
        require(0 < size <= MIB, "read bound")
        data = self.pipe.read(size)
        self.left -= len(data)
        require(self.left >= 0, "expansion bound")
        return data


def stage(stream):
    total = 0
    selected = set()
    with tarfile.open(fileobj=stream, mode="r|", bufsize=64 * 1024) as archive:
        for i, member in enumerate(archive):
            require(i < 100000 and len(member.name) <= 512 and 0 <= member.size <= 768 * MIB,
                    "member bound")
            prefix = TOP + "/"
            if not member.name.startswith(prefix):
                require(member.name == TOP and member.isdir(), "archive root")
                continue
            name = member.name[len(prefix):]
            if not re.fullmatch(
                r"bin/lean|lib/lean/(?:lib(?:Init_shared|leanshared(?:_[0-9])?)\.so"
                r"|Init(?:/[A-Za-z0-9_]+)*\.olean(?:\.private|\.server)?"
                r"|Init(?:/[A-Za-z0-9_]+)*\.ir)", name
            ):
                continue  # nothing else, including links, is materialized
            require(name not in selected and member.type in (tarfile.REGTYPE, tarfile.AREGTYPE)
                    and member.sparse is None and not member.linkname, "invalid selection")
            selected.add(name)
            total += member.size
            require(total <= 1536 * MIB and len(selected) <= 15000, "selection bound")
            out = ROOT / name
            out.parent.mkdir(exist_ok=True, parents=True)
            with archive.extractfile(member) as inp, out.open("xb") as f:
                shutil.copyfileobj(inp, f, 65536)
            require(out.stat().st_size == member.size, "short member")
            out.chmod(0o555 if name == "bin/lean" else 0o444)
    require({"bin/lean", "lib/lean/Init.olean", "lib/lean/libleanshared.so"} <= selected,
            "runtime missing")
    while stream.read(65536):
        pass
    print("staged runtime files/bytes:", len(selected), total, flush=True)


def libraries():
    # Fixed host paths only. Inspect ELF data, never invoke ldd or the loader.
    loader = "ld-linux-x86-64.so.2"
    allowed = {loader, "libc.so.6", "libm.so.6", "libdl.so.2", "libpthread.so.0",
               "libgcc_s.so.1", "libstdc++.so.6", "libgmp.so.10", "librt.so.1",
               "libz.so.1", "libatomic.so.1"}
    bundled = {p.name: p for p in (ROOT / "lib/lean").glob("*.so")}
    pending = [ROOT / "bin/lean"]
    seen = set()
    copied = set()

    def copy(name):
        require(name in allowed, "unsupported library")
        rel = "lib64" if name == loader else "lib/x86_64-linux-gnu"
        path = Path("image") / rel / name
        if name not in copied:
            src = Path("/usr/lib/x86_64-linux-gnu") / name
            require(src.is_file() and src.stat().st_size <= 16 * MIB, "system library")
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, path)
            path.chmod(0o555)
            copied.add(name)
            print("host library", name, hashlib.sha256(path.read_bytes()).hexdigest())
        return path

    pending.append(copy(loader))
    while pending:
        elf = pending.pop()
        if elf in seen:
            continue
        seen.add(elf)
        data = subprocess.check_output(["/usr/bin/readelf", "-dW", str(elf)],
                                       env={"LC_ALL": "C"}, timeout=5)
        for line in data.splitlines():
            if b"(NEEDED)" in line:
                name = re.search(rb"\[([A-Za-z0-9_.+-]+)\]", line)[1].decode()
                pending.append(bundled[name] if name in bundled else copy(name))


def main():
    resource.setrlimit(resource.RLIMIT_AS, (1024 * MIB,) * 2)
    resource.setrlimit(resource.RLIMIT_FSIZE, (768 * MIB,) * 2)
    require(shutil.disk_usage(".").free >= 8192 * MIB, "free space")
    print("checking official release pins", flush=True)
    fetch()
    with subprocess.Popen(["/usr/bin/zstd", "-qdc", "-M128MB", str(ARCHIVE)],
                          stdout=subprocess.PIPE) as p:
        stage(Stream(p.stdout))
        require(p.wait(timeout=5) == 0, "zstd")
    ARCHIVE.unlink()
    print("checking ELF dependencies", flush=True)
    libraries()
    Path("image/Identity.lean").write_text(
        "theorem smokeIdentity (H : Prop) : H → H := fun h => h\n", encoding="utf-8")
    Path("image/Dockerfile").write_text(
        "FROM scratch\nCOPY probe /probe\nCOPY opt /opt\nCOPY lib /lib\n"
        "COPY lib64 /lib64\nCOPY Identity.lean /Identity.lean\n", encoding="ascii")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # Never log signed redirect URLs or raw untrusted response contents.
        raise SystemExit("staging refused: " + type(exc).__name__) from None
