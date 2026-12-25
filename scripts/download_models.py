"""Download the files in config/models.json. Resumes, checks SHA-256, and skips finished files."""
import hashlib
import json
import shutil
import subprocess
import sys
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MIN_FREE = 30e9


def info(repo, file):
    folder = urllib.parse.quote(str(Path(file).parent.as_posix()).strip("."))
    url = f"https://huggingface.co/api/models/{repo}/tree/main/{folder}"
    # curl -4: a broken IPv6 route makes Python wait minutes before falling back to IPv4.
    out = subprocess.run(["curl", "-4", "-sSfL", "--retry", "5", "-m", "60", url], check=True, capture_output=True)
    for entry in json.loads(out.stdout):
        if entry["path"] == file:
            # Large files publish a SHA-256; small ones only have a git blob hash.
            return entry["size"], entry["lfs"]["oid"] if "lfs" in entry else "git:" + entry["oid"]
    raise SystemExit(f"{file} is not in {repo}")


def main():
    cfg = json.loads((ROOT / "config" / "models.json").read_text())
    groups = sys.argv[1:]
    for f in cfg["files"]:
        if groups and f["group"] not in groups:
            continue
        dest = (ROOT / f["dir"] if "dir" in f else ROOT / cfg["models_dir"] / f["to"]) / Path(f["file"]).name
        if dest.exists():
            print("have", dest.name, flush=True)
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        size, sha = (0, f["sha256"]) if "url" in f else info(f["repo"], f["file"])
        part = dest.with_name(dest.name + ".part")
        have = part.stat().st_size if part.exists() else 0
        if shutil.disk_usage(dest.parent).free - (size - have) < MIN_FREE:
            raise SystemExit(f"Not enough disk space for {dest.name}")
        if have < size or not size:
            url = f.get("url") or f"https://huggingface.co/{f['repo']}/resolve/main/{urllib.parse.quote(f['file'])}"
            subprocess.run(["curl", "-4", "-sSfL", "--retry", "10", "--retry-all-errors", "-C", "-", "-o", str(part), url],
                           check=True)
        if sha.startswith("git:"):
            data = part.read_bytes()
            actual = "git:" + hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()
        else:
            with open(part, "rb") as fh:
                actual = hashlib.file_digest(fh, "sha256").hexdigest()
        if actual != sha:
            part.unlink()
            raise SystemExit(f"Checksum mismatch, deleted: {dest.name}")
        part.rename(dest)
        print(f"ok {dest.stat().st_size / 1e9:.3f} GB {dest.name}", flush=True)


main()
