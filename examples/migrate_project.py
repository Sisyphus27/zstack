"""Upgrade an idle, trusted project binding. Preview by default.

Run from the trusted checkout with python -B -m examples.migrate_project ROOT.
Use --apply --backup NEW_PRIVATE_DIR, or --rollback DIR [--apply]. Stop writers
first. This replaces four files individually, never the SQLite ledger. A backup
contains private project data and must stay outside source control. No contact
with T3, no event import and no promotion of seed evidence.
"""
import argparse
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import sqlite3
import zipfile

from install import RUNTIME_FILES, is_link
from zstack import __version__
from zstack.intake import _identifier, _unique
from zstack.journal import _utc
from zstack.plan import encode
from zstack.project import START, END, _checked, _write, instructions, read

# SHA-256 of the canonical member-name -> content SHA-256 map, excluding only
# project.json. ZIP timestamps and compression do not identify a release.
_RELEASES = {
    "6a12211c7450db484bd83f9d8d68d272e1e06c7da9757abcfdc1ab8d87cb93d4": "0.11.3",  # 60c324c8
    "3e882a4fe07e7e95bf363514c36210375eecbc732fa757a6503317a27dd4f11a": "0.11.2",  # 0f4cdb7
    "f7b5f8d9ecfb6a95d346e9365973b276d54e58ed9aa46009879903079d7983d3": "0.11.1",  # d6902fd
    "ed2458e0ff00d3b14cb31027d929a291f647c10103dca901a148290d06cc2602": "0.12.0",  # 98ed1db
    "07bd31ae67a0940486d4acce306698a6f7ad49b40d6ba34b103e3ef1bd58c5f1": "0.11.0",  # 1a9cdd3
    "f1e838baf8a287b241b068f1175a1e7e6f98e081ce5550d343bcdfef6c97b140": "0.10.13",  # 9689ef5
    "03c4394dd475d904761fc8b9c23a8b708d36a53524fef2310e44cc4cacfc1794": "0.10.12",  # 0a95f23
    "63a3d61682231d4a670c9a992a4e1a9108cf35e54a8a3aa22384fe727ded9c0e": "0.10.11",  # 1c25c9e
    "135b3e35aa6858fa0595ed88fc2739c24629a9a872dad69afb8a87ff1cc299d4": "0.10.10",  # 731ce75
    "1b7305e0f1cf90000b4c3eb622ff8eb740817516cfb8ad13f46f8bde57f8e051": "0.10.9",  # 37b3c3f
    "03859ad74ce2a68c29d00fe62205c119cd57f338f90ab6fa6feca0864fdda2f1": "10.8.1",  # eb6c1da
    "2f36991b5740187d8ec56e84b5f852447b6f7851dd5e550526dc59c15664f2eb": "10.8.0",  # d04659e
    "5992227b88275395fb38053d63a8a69274c9b8e8e7e4d2a73e4a0a2818da5489": "10.7.0",  # 0080c90
    "ab8aeb7b2e984977b32cf43122d0fc2091a91442c93f9b53c6888a72e1c059d7": "10.6.0",  # 8f08d18
    "1c63a491980601bf359629cb1ea75af52373ef2ba6e2ac8291927639fe77843e": "10.5.0",  # 4fef676
    "964addd758c2ca4f6d440b6708780a3e2f1b389415512ba3c4795fa532f5454d": "10.4.1",  # 1dc416c
    "d2f856d072283b55d26e2fd76feb0cb867a0c4896213cce88271fa652acf8f46": "10.4.0",  # 68ba7a6
    "9e7a5bca5804c50b036d0edafc4c4d83ed2f7d978c37b36fc27ec96e4c6f5b64": "10.3.1",  # a96157f
    "47a6031e450195a2360fe250a03a09cb39fb2b14f0b83ccc7c2ba64aa751a8dd": "10.3.0",  # 506e7a8
    "ea4117e2ed7013938e1c4c0a1b8f75bb1547f7176e11e606055451303a68fb0a": "10.2.1",  # 63474a2
    "6c0a0d64992cc12849c664594d3135a68479939d8931faf7c189e628c3c930ad": "10.2.0",  # 0b6840a
    "83942d943aa3cc134f4c6d1bfc14ed1cde85a55f4386df8c7925fd554449e649": "10.1.0a6",  # 1df4592
    "953092ae559fc80d2dbfe23d2641515446ad7ebf01c7bd9431228da7328d22f7": "10.1.0a5",  # bc8e20a
    "27a629b09fdeda6c7706617c41b5187d5e63a3587e983cdc60499a427705f37d": "10.1.0a4",  # 9026042
    "a4b961c43da3f8ba6f887610e0e4a5373810ac437e7e751e845aa102fe51ea1d": "10.1.0a3",  # e03fe96
    "49e538dd4e5fbbc4380139a13948874eb1814899397222662cf679fbebe090a3": "10.0.0a5",  # 8eb8109
    "d8cec93b09f4b93e4315e068fb223c963f26c802ea2a979356e715291800bafd": "10.1.0a1",  # 894e539
    "cc1ad2bfec99d24d9c6d5d0c14c1c27786199ce9a190eed159e7cfc3952a528b": "10.1.0a2",  # e543aec
}
_FILES = (".zstack/v10.pyz", ".zstack/settings.json", "AGENTS.md", "GEMINI.md")
_SOURCE = Path(__file__).resolve().parents[1]

# 0.10.12 is the first release where the two project blocks differ. A
# missing Codex line on that release is a local edit, not a legacy block.
_CODEX_0_10_12 = (
    "每遇研究取舍或依据改变，主控先找能推翻选择的独立检验，列入待办。"
    "若用户已明确授权本范围协作且仍有效，请在定论前派 Codex 原生只读子代理独立核查关键争点，不给倾向。"
    "主控并行核另一依据，核回传原件后裁决。单查、无独立增量、在途或授权不明不派，撤回即停。本条不授权。"
)
_CODEX_0_10_13 = (
    "主控负责研究取舍和最终交付。先定要解决的选择、改判依据和分工。"
    "仅在用户明确授权且仍有效的范围内，把能改变选择的独立子问题交给同机 Codex 原生只读子代理，"
    "让它自选方法，交付有证据的判断或可行方案，说明局限。独立核查交未参与者，不给倾向。"
    "主控并查另一依据，核关键原件后裁决。反例推翻方案而目标未达，主动组织替代并检验分歧。"
    "改题只重查受影响部分。单查、无独立增量、在途或授权不明不派，撤回即停。本条不授权。"
)


_CODEX_0_11_3 = (
    "主控负责研究取舍和交付。先看问题、目录和已有证据，定什么能改变选择。"
    "仅在用户明确且仍有效的授权内，把可独立完成的取证及其受影响的后续交给同机 Codex 原生只读子代理负责，"
    "让它自选方法，交回原件出处、判断和局限。主控同时查另一依据，核关键原件、裁决分歧，避免包办后再派。"
    "独立审查另交未参与者，不给倾向。改题保留适用证据与责任，原助手不可用就交接。"
    "反例推翻方案且目标未达时组织最小区分检验。单查、无独立增量、在途或授权不明不派，撤回即停。本条不授权。"
)


def _legacy(windows):
    py = "py -3" if windows else "python3"
    return "\n".join((START, "## zstack v10",
        f"主控接续、换人、开始研究或改变结论时，在项目根运行一次 `{py} -B .zstack/v10.pyz resume`。"
        "用返回的主问题、证据边界和有效讨论接续。已有结果直接复用。"
        "此项目由 v10 统一接续，停用旧 z-mode 重复路由、清单与核验。保留项目科学规则和授权限制。"
        "新材料优先核实。未授权不运行实验。遇到矛盾先指出具体差异，勿将旧快照当作实时结论。",
        "仅当结论、有效反证或下一个科学问题变化时，在公开答复末尾按返回格式留一行讨论记录。无变化不重复。",
        END))


def _rules(raw, version, *, codex):
    text = raw.decode("utf-8")
    if text.count(START) == text.count(END) == 1:
        before, _, tail = text.partition(START)
        block, _, after = tail.partition(END)
        if (not before.lstrip("\ufeff") or before.endswith("\n")) and (not after or after.startswith(("\n","\r\n"))):
            for windows in (False, True):
                new = instructions(windows, codex=codex).rstrip("\n")
                if version == __version__:
                    expected = (new,)
                elif version == "10.0.0a5":
                    expected = (_legacy(windows),)
                elif version in ("0.10.12", "0.10.13", "0.11.0", "0.12.0", "0.11.1", "0.11.2", "0.11.3"):
                    base = instructions(windows).rstrip("\n")
                    policy = {"0.10.12": _CODEX_0_10_12, "0.10.13": _CODEX_0_10_13}.get(version, _CODEX_0_11_3)
                    expected = (base.removesuffix(END) + policy + "\n" + END if codex else base,)
                else:
                    base = instructions(windows).rstrip("\n")
                    expected = (base, base.replace("## zstack\n", "## zstack v10.1\n", 1))
                for nl in ("\n", "\r\n"):
                    if any(START + block + END == rule.replace("\n", nl) for rule in expected):
                        return (before + new.replace("\n", nl) + after).encode()
    raise ValueError("missing, duplicated or customized project rules")


def _hash(files):
    return sha256(encode({k: sha256(v).hexdigest() for k, v in files.items()}).encode()).hexdigest()


def _required(path):
    data = _checked(path)
    if data is None:
        raise ValueError("missing binding or backup file")
    return data


def _snapshot(root):
    if is_link(root/".zstack"):
        raise ValueError("linked project state")
    return {n: _required(root/n) for n in _FILES}


def _upgrade(files):
    # Never import, extract, or execute code from the existing archive.
    with zipfile.ZipFile(BytesIO(files[_FILES[0]])) as z:
        names = z.namelist()
        if (len(names) != len(set(names)) or len(names) > 64 or "project.json" not in names
                or sum(i.file_size for i in z.infolist()) > 4*1024*1024):
            raise ValueError("ambiguous or oversized project package")
        seed = z.read("project.json")
        old = {n: z.read(n) for n in names if n != "project.json"}
    json.loads(seed, object_pairs_hook=_unique)
    cfg = json.loads(files[_FILES[1]], object_pairs_hook=_unique)
    if not isinstance(cfg, dict) or not _utc(cfg.get("since")) or len(_identifier(cfg.get("base"))) > 128:
        raise ValueError("invalid replay settings")
    trusted = {"__main__.py": b"from zstack.project import main\nraise SystemExit(main())\n"}
    for name in sorted(RUNTIME_FILES):
        trusted["zstack/"+name] = _required(_SOURCE/"zstack"/name)
    version = __version__ if old == trusted else _RELEASES.get(_hash(old))
    legacy = version == "10.0.0a5"
    if not version or ("capture" in cfg if legacy else cfg.get("capture") != "local-v1"):
        raise ValueError("unknown or customized project runtime or settings")
    new = dict(files)
    for n in _FILES[2:]:
        new[n] = _rules(files[n], version, codex=n=="AGENTS.md")
    if old != trusted:
        out = BytesIO()
        with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as z:
            z.writestr("project.json", seed)
            for name, data in trusted.items():
                z.writestr(name, data)
        new[_FILES[0]] = out.getvalue()
    if legacy:
        new[_FILES[1]] = encode(dict(cfg, capture="local-v1")).encode()
    return version, new


def _stamp(root):
    # Observe identity and change times only. Never put SQLite bytes in a backup.
    stamps = []
    for suffix in ("", "-wal", "-shm", "-journal"):
        p = root/(".zstack/decision.sqlite"+suffix)
        if suffix and not os.path.lexists(p):
            continue
        if is_link(p) or not p.is_file() or p.stat().st_nlink != 1:
            raise ValueError("unsafe or missing ledger")
        s = p.stat()
        if suffix != "-shm":
            stamps.append((suffix, s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns))
    return stamps


def _private(path, root):
    if is_link(Path(path)):
        raise ValueError("linked backup")
    folder = Path(path).resolve()
    if (folder.is_relative_to(root) or folder.is_relative_to(_SOURCE)
            or any(os.path.lexists(p/".git") for p in (folder, *folder.parents))):
        raise ValueError("backup must be outside the project and source control")
    return folder


def _backup(folder, root, old, new, cursor):
    folder.mkdir(mode=0o700)
    manifest = dict(root=str(root), before=_hash(old), after=_hash(new), cursor=cursor)
    for name, data in [*old.items(), ("manifest.json", encode(manifest).encode())]:
        with (folder/Path(name).name).open("xb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())


def _restore(folder, root, current, cursor):
    meta = json.loads(_required(folder/"manifest.json"), object_pairs_hook=_unique)
    old = {n: _required(folder/Path(n).name) for n in _FILES}
    if (meta["root"] != str(root) or meta["before"] != _hash(old)
            or _hash(current) not in (meta["before"], meta["after"]) or meta["cursor"] != cursor):
        raise ValueError("backup mismatch or project changed since migration")
    version, _ = _upgrade(old)
    return version, old


def migrate(directory, *, apply=False, backup=None, rollback=None):
    """Compare-and-replace known files. The migration lock only serializes this tool."""
    root = Path(directory).resolve(strict=True)
    if is_link(Path(directory)) or backup and rollback:
        raise ValueError("linked project or incompatible options")
    current = _snapshot(root)
    stamp = _stamp(root)
    archive = root/_FILES[0]
    status = read(archive, journal=False)
    cursor = status["cursor"]
    version, new = _upgrade(current)
    target = __version__
    if rollback:
        target, new = _restore(_private(rollback, root), root, current, cursor)
    changes = [n for n in _FILES if current[n] != new[n]]
    result = dict(action="rollback" if rollback else "migrate", previous=version, target=target,
                  applied=False, changes=changes, evidence_registered=status["evidence_version"] is not None)
    if not apply or not changes:
        return result
    if not rollback and not backup:
        raise ValueError("--apply needs a new private --backup directory")
    lock = root/".zstack/migrate.lock"
    with lock.open("xb"):
        pass
    done = []
    expected = dict(current)

    def check():
        if _snapshot(root) != expected or _stamp(root) != stamp:
            raise ValueError("concurrent binding or ledger change")

    try:
        check()
        if backup:
            _backup(_private(backup, root), root, current, new, cursor)
        for n in changes:
            check()
            _write(root/n, new[n])
            done.append(n)
            expected[n] = new[n]
        check()
        if read(archive, journal=False)["cursor"] != cursor:
            raise ValueError("project cursor changed")
        check()
    except BaseException:
        for n in reversed(done):
            if not is_link(root/".zstack") and _checked(root/n) == new[n]:
                _write(root/n, current[n])
        raise
    finally:
        lock.unlink()
    return dict(result, applied=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--apply", action="store_true")
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--backup", type=Path)
    options.add_argument("--rollback", type=Path)
    args = parser.parse_args()
    try:
        print(encode(migrate(**vars(args))))
    except (ValueError, OSError, KeyError, TypeError, sqlite3.Error, zipfile.BadZipFile) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
