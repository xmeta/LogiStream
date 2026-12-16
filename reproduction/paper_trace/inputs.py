"""Resolve just the two public audit inputs and the fixed package metadata."""
import os
from pathlib import Path, PurePosixPath
import stat

LIMITS={
    "docs/LogiStream_Paper_v02_ja.md": 1024*1024,
    "research/registry.json": 512*1024,
    "audit_manifest.json": 128*1024,
    "audit_scope_data.json": 512*1024,
    "audit_atoms_data.json": 768*1024,
}
class SourceInputError(ValueError): pass

def repo_root():
    return Path(__file__).resolve().parents[2]

def _read_fd(fd, expected, limit, rel):
    actual=os.fstat(fd)
    if not stat.S_ISREG(actual.st_mode) or not os.path.samestat(expected,actual):
        raise SourceInputError(f"INPUT_CHANGED_OR_NONREGULAR:{rel}")
    if actual.st_size>limit:
        raise SourceInputError(f"INPUT_TOO_LARGE:{rel}")
    # Prevent a file growth race from increasing the cost of the read.
    with os.fdopen(os.dup(fd),"rb") as stream:
        data=stream.read(limit+1)
    if len(data)>limit:
        raise SourceInputError(f"INPUT_TOO_LARGE:{rel}")
    return data

def _read_posix(root, parts, limit, rel):
    flags=os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW
    d=os.open(root,flags)
    try:
        for part in parts[:-1]:
            nxt=os.open(part,flags,dir_fd=d)
            os.close(d);d=nxt
        expected=os.stat(parts[-1],dir_fd=d,follow_symlinks=False)
        if not stat.S_ISREG(expected.st_mode):
            raise SourceInputError(f"INPUT_SYMLINK_OR_NONREGULAR:{rel}")
        if expected.st_size>limit:
            raise SourceInputError(f"INPUT_TOO_LARGE:{rel}")
        fd=os.open(parts[-1],os.O_RDONLY|os.O_NOFOLLOW|getattr(os,"O_NONBLOCK",0),dir_fd=d)
        try:
            return _read_fd(fd,expected,limit,rel)
        finally:
            os.close(fd)
    finally:
        os.close(d)

def _read_portable(root, parts, limit, rel):
    candidate=root
    for part in parts:
        candidate=candidate/part
        if candidate.is_symlink() or getattr(candidate,"is_junction",lambda:False)():
            raise SourceInputError(f"INPUT_SYMLINK_OR_NONREGULAR:{rel}")
    if not candidate.resolve(strict=True).is_relative_to(root):
        raise SourceInputError(f"INPUT_ESCAPE:{rel}")
    expected=candidate.lstat()
    if not stat.S_ISREG(expected.st_mode):
        raise SourceInputError(f"INPUT_SYMLINK_OR_NONREGULAR:{rel}")
    if expected.st_size>limit:
        raise SourceInputError(f"INPUT_TOO_LARGE:{rel}")
    fd=os.open(candidate,os.O_RDONLY|getattr(os,"O_BINARY",0)|getattr(os,"O_NONBLOCK",0))
    try:
        if not candidate.resolve(strict=True).is_relative_to(root):
            raise SourceInputError(f"INPUT_ESCAPE:{rel}")
        return _read_fd(fd,expected,limit,rel)
    finally:
        os.close(fd)

def read_fixed(root, rel):
    if rel not in LIMITS:
        raise SourceInputError("INPUT_NOT_ALLOWLISTED")
    try:
        given=Path(root)
        if given.is_symlink() or getattr(given,"is_junction",lambda:False)():
            raise SourceInputError("INPUT_ROOT_SYMLINK")
        resolved=given.resolve(strict=True)
        if not resolved.is_dir():
            raise SourceInputError("INPUT_ROOT_NOT_DIRECTORY")
        parts=PurePosixPath(rel).parts
        nofollow=(hasattr(os,"O_NOFOLLOW") and hasattr(os,"O_DIRECTORY") and
                  os.open in os.supports_dir_fd and os.stat in os.supports_dir_fd and os.stat in os.supports_follow_symlinks)
        return (_read_posix if nofollow else _read_portable)(resolved,parts,LIMITS[rel],rel)
    except FileNotFoundError as exc:
        raise SourceInputError(f"INPUT_MISSING:{rel}") from exc
    except OSError as exc:
        raise SourceInputError(f"INPUT_NOT_READABLE_OR_UNSAFE:{rel}") from exc
