"""Fast-forward, SSH-signed releases. The signer pin lives outside the checkout."""
import os
from pathlib import Path
import re
import subprocess
import tempfile

MAIN = "refs/heads/main"
CHANNEL = "refs/heads/deploy/stable"
TAGS = "refs/tags/zstack-live-"
DAILY = "refs/heads/deploy/daily"
DAILY_TAGS = "refs/tags/zstack-daily-"


def _tags(channel):
    return {CHANNEL: TAGS, DAILY: DAILY_TAGS}[channel]


def _require(ok, reason):
    if not ok:
        raise ValueError(reason)


def _run(repo, *args, data=b""):
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="Never",
               GIT_NO_REPLACE_OBJECTS="1", GIT_OPTIONAL_LOCKS="0",
               SSH_ASKPASS_REQUIRE="never",
               GIT_SSH_COMMAND="ssh -o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=12")
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR"):
        env.pop(name, None)
    try:
        return subprocess.run(args, cwd=repo, input=data, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, env=env, check=True, timeout=60,
                              start_new_session=os.name != "nt",
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except (OSError, subprocess.SubprocessError):
        raise ValueError("release command failed: " + " ".join(args[:2])) from None


def _git(repo, *args, data=b""):
    return _run(repo, "git", *args, data=data).decode("utf-8").strip()


def _refs(repo, origin, include_tags=False, *, channel=CHANNEL):
    _require(origin and not origin.startswith("-") and len(origin.splitlines()) == 1,
             "invalid release origin")
    _require(_git(repo, "config", "--get-all", "remote.origin.url") == origin and
             _git(repo, "remote", "get-url", "--all", "origin") == origin and
             _git(repo, "remote", "get-url", "--push", "--all", "origin") == origin,
             "release origin mismatch")
    names = [MAIN, channel] + ([_tags(channel) + "*"] if include_tags else [])
    refs = {}
    for line in _git(repo, "ls-remote", "--refs", origin, *names).splitlines():
        sha, name = line.split("\t")
        _require(re.fullmatch("[0-9a-f]{40}", sha) and name not in refs, "invalid remote ref")
        refs[name] = sha
    _require(MAIN in refs, "missing main")
    return refs


def tip(repo, origin):
    """Untrusted hint only. Always use fetch before deployment."""
    return _refs(repo, origin).get(CHANNEL)


def _payload(repo, sha, channel=CHANNEL):
    timestamp = _git(repo, "show", "--no-show-signature", "-s", "--format=%ct", sha)
    _require(re.fullmatch("[0-9]+", timestamp), "invalid commit time")
    tag = _tags(channel).removeprefix("refs/tags/")
    branch = channel.removeprefix("refs/heads/")
    return (f"object {sha}\ntype commit\ntag {tag}{sha}\n"
            f"tagger zstack <release@zstack.invalid> {timestamp} +0000\n\n"
            f"zstack {branch} {sha}\n").encode("ascii")


def _verify(repo, public, payload, signature):
    _require(re.fullmatch(r"ssh-ed25519 [A-Za-z0-9+/]{68}", public), "invalid release signer")
    _require(re.fullmatch(rb"-----BEGIN SSH SIGNATURE-----\n[A-Za-z0-9+/=\n]+"
                          rb"-----END SSH SIGNATURE-----\n", signature), "invalid release signature")
    with tempfile.TemporaryDirectory() as d:
        allowed, sig = Path(d) / "signers", Path(d) / "signature"
        allowed.write_bytes(("zstack " + public + "\n").encode("ascii"))
        sig.write_bytes(signature)
        _run(repo, "ssh-keygen", "-Y", "verify", "-I", "zstack", "-n", "git",
             "-f", str(allowed), "-s", str(sig), data=payload)


def _ancestor(repo, before, after):
    _require(_git(repo, "cat-file", "-t", before) == "commit" and
             _git(repo, "cat-file", "-t", after) == "commit", "not a release commit")
    _git(repo, "merge-base", "--is-ancestor", before, after)


def fetch(repo, origin, public, *, channel=CHANNEL, previous="HEAD"):
    """Verify a signed descendant of the last accepted commit or pinned initial revision."""
    refs = _refs(repo, origin, True, channel=channel)
    sha = refs.get(channel)
    tags = _tags(channel)
    _require(sha and tags + sha in refs, "missing release or tag")
    tag = refs[tags + sha]
    _git(repo, "fetch", "--no-tags", "--no-write-fetch-head", "--no-recurse-submodules",
         "--no-auto-maintenance", origin, *dict.fromkeys((refs[MAIN], sha, tag)))
    _ancestor(repo, previous, sha)
    _ancestor(repo, sha, refs[MAIN])
    _require(_git(repo, "cat-file", "-t", tag) == "tag" and
             int(_git(repo, "cat-file", "-s", tag)) < 4096, "invalid release object")
    body = _payload(repo, sha, channel)
    raw = _run(repo, "git", "cat-file", "tag", tag)
    _require(raw.startswith(body), "unexpected tag contents")
    _verify(repo, public, body, raw[len(body):])
    return sha


def publish(repo, origin, private, public):
    """Publish an already pushed main commit. No force or implicit branch updates."""
    _require(_git(repo, "symbolic-ref", "HEAD") == MAIN and
             not _git(repo, "status", "--porcelain", "--untracked-files=all"),
             "expected a clean main checkout")
    sha = _git(repo, "rev-parse", "HEAD")
    refs = _refs(repo, origin, True)
    _require(sha == refs[MAIN], "push and review main before publishing")
    if CHANNEL in refs:
        _ancestor(repo, refs[CHANNEL], sha)
    key = Path(private)
    _require(key.is_absolute() and not key.is_symlink() and key.is_file()
             and not key.resolve().is_relative_to(Path(repo).resolve()), "unsafe signing key path")
    return push_signed(repo, origin, key, public, sha, refs, CHANNEL)


def push_signed(repo, origin, key, public, sha, refs, channel):
    """Sign the exact branch and immutable tag name. Never promote another channel."""
    tags = _tags(channel)
    body = _payload(repo, sha, channel)
    signature = _run(repo, "ssh-keygen", "-Y", "sign", "-n", "git", "-f", str(key), data=body)
    # Windows OpenSSH writes CRLF armor. Git tag objects use LF. Never
    # normalize the signed payload or relax verification of a fetched tag.
    signature = signature.replace(b"\r\n", b"\n")
    _verify(repo, public, body, signature)
    tag = _git(repo, "mktag", data=body + signature)
    _require(refs.get(tags + sha, tag) == tag, "immutable tag conflict")
    _git(repo, "push", "--atomic", "--no-follow-tags", "--recurse-submodules=no", origin,
         tag + ":" + tags + sha, sha + ":" + channel)
    return sha
