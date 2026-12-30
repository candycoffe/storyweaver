"""从核验过的正式源码重建独立目录，仅运行公开合成反例。"""
from pathlib import Path
import ast
import csv
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

here = Path(__file__).resolve().parent
doc = here.parents[1]
root = doc.parents[1]
old = here.parent / "Codex-独立验收-01a2c20b"
r3 = here.parent / "Dot-最终独立自验-20261229/R3/R3"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest().upper()


def main():
    if not sys.flags.utf8_mode:
        raise SystemExit("请用 -B -X utf8 运行")
    dest = Path(tempfile.mkdtemp(prefix="sw-accept-")).resolve()
    print(dest, flush=True)
    sys.path.insert(0, str(old))
    import audit
    assert root == audit.root
    audit.q = dest
    audit.m = dest / "completeness-20261229"
    audit.a = audit.m / "actual"
    back = audit.a / "backend"
    with (here / "源码差异.csv").open(encoding="utf-8-sig") as f:
        changes = {row["路径"]: row["整改后"] for row in csv.DictReader(f)}
    expected = {row["path"]: row["sha256"] for row in audit.j(r3 / "actual-sha256.json")}
    expected.update(changes)
    for name, sha in expected.items():
        src = (root / name).resolve()
        assert src.is_relative_to(root) and src.is_file() and digest(src) == sha, name
        dst = audit.a / name
        assert dst.resolve().is_relative_to(audit.a)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
    guard = audit.m / "guard"
    guard.mkdir()
    shutil.copyfile(r3 / "guard/sitecustomize.py", guard / "sitecustomize.py")
    sources = {"independent":"extra", "pair":"increment", "scope_corrected":"scope",
               "history_context":"history_context", "public_wire":"public_wire"}
    files = []
    for name, source in sources.items():
        code = (old / f"probe_{source}.py").read_text("utf-8-sig")
        if source == "scope":
            code = code.replace("context_pack,continuation_checks", "continuation_fit,continuation_checks")
            code = code.replace("context_pack,'pack'", "continuation_fit,'pack'")
        ast.parse(code)
        target = back / "tests" / f"test_qa_{name}.py"
        target.write_text(code, "utf8")
        files.append(target)
    e = audit.env("accept", back, True)
    e["QA_RESULTS"] = str(dest / "results")
    (dest / "results").mkdir()
    xml = dest / "accept.xml"
    cmd = [sys.executable, "-B", "-m", "pytest", "-q", "-rs", "--tb=short",
           "-p", "no:cacheprovider", "--junitxml", xml, *files, "tests/test_continuation_remedy.py",
           "tests/test_history_performance.py", "tests/test_concurrent_snapshot_boundaries.py",
           "tests/test_snapshot_refit_send_boundary.py"]
    rc = audit.run("accept", cmd, back, e)
    print((dest / "accept.log").read_text("utf8")[-700:])
    cases = ET.parse(xml).findall(".//testcase")
    if len(cases) != 157 or any(len(case) for case in cases):
        raise SystemExit("存在漏跑、失败或跳过，详见 accept.xml")
    return rc


if __name__ == "__main__":
    sys.exit(main())

