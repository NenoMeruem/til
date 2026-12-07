#!/usr/bin/env python3
"""
test_pre_commit.py
Test suite to verify the Google Drive pre-commit hook BEFORE enabling it on your repository.

Usage:
  1. Run full isolated test suite (temporary git repos + mocked Google Drive, 100% safe):
       .venv/bin/python tools/test_pre_commit.py

  2. Dry-run the real hook against your currently staged files in this repository:
       .venv/bin/python tools/test_pre_commit.py --check-repo
"""

import os
import re
import sys
import shutil
import hashlib
import argparse
import tempfile
import subprocess
from datetime import datetime, timezone

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))
HOOK_DIR = os.path.join(REPO_ROOT, "githooks")
HOOK_PATH = os.path.join(HOOK_DIR, "pre-commit")

if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import gdrive_sync  # noqa: E402
import scan_all_sync  # noqa: E402


# ---------------------------------------------------------------------------
# In-memory Mock Google Drive API v3 Service
# ---------------------------------------------------------------------------

class _FakeRequest:
    def __init__(self, result):
        self._result = result

    def execute(self):
        return self._result


class FakeDriveService:
    """Lightweight in-memory fake implementing the subset of Drive v3 used by gdrive_sync."""

    def __init__(self, root_folder_id="ROOT_FOLDER_ID"):
        self.root_folder_id = root_folder_id
        self._counter = 0
        self.items = {
            root_folder_id: {
                "id": root_folder_id,
                "name": "root",
                "mimeType": "application/vnd.google-apps.folder",
                "parents": [],
                "trashed": False,
                "content": b"",
                "md5Checksum": None,
                "size": 0,
                "modifiedTime": datetime.now(timezone.utc).isoformat(),
            }
        }
        self.permissions_map = {}

    def _next_id(self, prefix="file"):
        self._counter += 1
        return f"{prefix}_{self._counter}"

    def _read_media(self, media_body):
        if media_body is None:
            return b""
        filename = getattr(media_body, "_filename", None)
        if filename and os.path.exists(filename):
            with open(filename, "rb") as f:
                return f.read()
        return b""

    def files(self):
        return _FakeFilesResource(self)

    def permissions(self):
        return _FakePermissionsResource(self)

    def get_children_by_name(self, parent_id, name):
        return [
            item for item in self.items.values()
            if not item["trashed"]
            and parent_id in item["parents"]
            and item["name"] == name
        ]

    def find_path(self, rel_path):
        """Find an uploaded item by relative path from root_folder_id."""
        parts = [p for p in rel_path.split("/") if p and p != "."]
        curr_parent = self.root_folder_id
        for idx, part in enumerate(parts):
            matches = self.get_children_by_name(curr_parent, part)
            if not matches:
                return None
            if idx == len(parts) - 1:
                return matches[0]
            curr_parent = matches[0]["id"]
        return None


class _FakeFilesResource:
    def __init__(self, drive):
        self._drive = drive

    def list(self, q="", **kwargs):
        name_match = re.search(r"name = '((?:\\.|[^'])*)'", q)
        parent_match = re.search(r"'([^']+)' in parents", q)
        want_folder = "mimeType = 'application/vnd.google-apps.folder'" in q
        want_non_folder = "mimeType != 'application/vnd.google-apps.folder'" in q

        target_name = None
        if name_match:
            target_name = name_match.group(1).replace("\\'", "'").replace("\\\\", "\\")
        target_parent = parent_match.group(1) if parent_match else None

        matched = []
        for item in self._drive.items.values():
            if item["trashed"]:
                continue
            if target_name is not None and item["name"] != target_name:
                continue
            if target_parent is not None and target_parent not in item["parents"]:
                continue
            is_folder = item["mimeType"] == "application/vnd.google-apps.folder"
            if want_folder and not is_folder:
                continue
            if want_non_folder and is_folder:
                continue
            matched.append({
                "id": item["id"],
                "name": item["name"],
                "md5Checksum": item["md5Checksum"],
                "size": str(item["size"]),
                "modifiedTime": item["modifiedTime"],
            })

        return _FakeRequest({"files": matched})

    def create(self, body=None, media_body=None, **kwargs):
        body = body or {}
        is_folder = body.get("mimeType") == "application/vnd.google-apps.folder"
        item_id = self._drive._next_id("folder" if is_folder else "file")
        content = b"" if is_folder else self._drive._read_media(media_body)
        md5 = None if is_folder else hashlib.md5(content).hexdigest()

        self._drive.items[item_id] = {
            "id": item_id,
            "name": body.get("name", ""),
            "mimeType": body.get("mimeType", "application/octet-stream"),
            "parents": list(body.get("parents", [])),
            "trashed": False,
            "content": content,
            "md5Checksum": md5,
            "size": len(content),
            "modifiedTime": datetime.now(timezone.utc).isoformat(),
        }
        return _FakeRequest({"id": item_id})

    def update(self, fileId, media_body=None, **kwargs):
        item = self._drive.items[fileId]
        content = self._drive._read_media(media_body)
        item["content"] = content
        item["md5Checksum"] = hashlib.md5(content).hexdigest()
        item["size"] = len(content)
        item["modifiedTime"] = datetime.now(timezone.utc).isoformat()
        return _FakeRequest({"id": fileId})

    def get(self, fileId, **kwargs):
        if fileId not in self._drive.items:
            raise RuntimeError(f"404 File not found: {fileId}")
        item = self._drive.items[fileId]
        return _FakeRequest({
            "id": item["id"],
            "name": item["name"],
            "trashed": item["trashed"],
        })


class _FakePermissionsResource:
    def __init__(self, drive):
        self._drive = drive

    def list(self, fileId, **kwargs):
        return _FakeRequest({"permissions": list(self._drive.permissions_map.get(fileId, []))})

    def create(self, fileId, body=None, **kwargs):
        self._drive.permissions_map.setdefault(fileId, []).append(dict(body or {}))
        return _FakeRequest({"id": "perm_anyone"})


# ---------------------------------------------------------------------------
# Temporary Git Repo Helper
# ---------------------------------------------------------------------------

def git(repo_dir, *args, env=None, check=True):
    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)
    return subprocess.run(
        ["git", *args],
        cwd=repo_dir,
        env=merged_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=check,
    )


def init_temp_repo(tmp_dir, enable_hook=False):
    git(tmp_dir, "init")
    git(tmp_dir, "config", "user.email", "test@example.com")
    git(tmp_dir, "config", "user.name", "Test User")
    if enable_hook:
        git(tmp_dir, "config", "core.hooksPath", HOOK_DIR)


def write_file(repo_dir, rel_path, content):
    full_path = os.path.join(repo_dir, rel_path)
    os.makedirs(os.path.dirname(full_path), exist_ok=True)
    mode = "wb" if isinstance(content, bytes) else "w"
    kwargs = {} if isinstance(content, bytes) else {"encoding": "utf-8"}
    with open(full_path, mode, **kwargs) as f:
        f.write(content)
    return full_path


def commit_files(repo_dir):
    """Return set of file paths stored in the latest HEAD commit tree."""
    res = git(repo_dir, "ls-tree", "-r", "--name-only", "HEAD")
    return {line.strip() for line in res.stdout.splitlines() if line.strip()}


def hook_env(extra=None):
    env = {
        "GDRIVE_SYNC_SCRIPT": os.path.join(SCRIPT_DIR, "gdrive_sync.py"),
        "GDRIVE_SYNC_PYTHON": sys.executable,
    }
    if extra:
        env.update(extra)
    return env


# ---------------------------------------------------------------------------
# Test Cases
# ---------------------------------------------------------------------------

def test_1_fast_path_non_markdown():
    """Real hook: committing a non-markdown/non-image file skips Drive sync and succeeds."""
    with tempfile.TemporaryDirectory() as tmp:
        init_temp_repo(tmp, enable_hook=True)
        write_file(tmp, "notes.txt", "plain text file\n")
        git(tmp, "add", "notes.txt")

        res = git(tmp, "commit", "-m", "add text file", env=hook_env(), check=False)
        output = res.stdout + res.stderr
        assert res.returncode == 0, f"Expected commit to succeed:\n{output}"
        assert "Skipping Google Drive sync" in output, f"Unexpected hook output:\n{output}"
        assert "notes.txt" in commit_files(tmp)


def test_2_happy_path_wiki_md_codeblocks_and_sync():
    """End-to-end: uploads embedded images, updates links, ignores code blocks, cleans local images, syncs .md."""
    with tempfile.TemporaryDirectory() as tmp:
        init_temp_repo(tmp, enable_hook=False)

        write_file(tmp, "courses/demo/images/diagram.png", b"\x89PNG-diagram-bytes")
        write_file(tmp, "courses/demo/images/arch v1.png", b"\x89PNG-arch-v1-bytes")
        write_file(tmp, "courses/demo/other_note.md", "# Other note\n")

        md_original = (
            "# Demo Doc\n\n"
            "Wiki image: ![[diagram.png|400]]\n"
            "Markdown image: ![Architecture](images/arch%20v1.png)\n"
            "External image: ![Logo](https://example.com/logo.png)\n"
            "Note embed: ![[other_note.md]]\n"
            "Inline code example: `![[diagram.png]]` and `![alt](images/arch%20v1.png)`\n\n"
            "```markdown\n"
            "![[diagram.png]]\n"
            "![Architecture](images/arch%20v1.png)\n"
            "```\n"
        )
        md_path = write_file(tmp, "courses/demo/lesson.md", md_original)
        git(tmp, "add", ".")

        drive = FakeDriveService()
        rc = gdrive_sync.run_staged_sync(
            repo_root=tmp,
            gdrive_folder_id=drive.root_folder_id,
            service=drive,
            dry_run=False,
            sync_md=True,
        )
        assert rc == 0, f"Expected exit code 0, got {rc}"

        # Commit after pre-commit hook finishes
        git(tmp, "commit", "-m", "add lesson with images")

        # 1. Local images must be deleted from disk AND absent from the git commit
        assert not os.path.exists(os.path.join(tmp, "courses/demo/images/diagram.png"))
        assert not os.path.exists(os.path.join(tmp, "courses/demo/images/arch v1.png"))
        committed = commit_files(tmp)
        assert "courses/demo/lesson.md" in committed
        assert "courses/demo/images/diagram.png" not in committed
        assert "courses/demo/images/arch v1.png" not in committed

        # 2. Verify updated markdown content in HEAD commit
        committed_md = git(tmp, "show", "HEAD:courses/demo/lesson.md").stdout
        assert "![diagram.png|400](https://lh3.googleusercontent.com/d/" in committed_md
        assert "![Architecture](https://lh3.googleusercontent.com/d/" in committed_md
        assert "![Logo](https://example.com/logo.png)" in committed_md
        assert "![[other_note.md]]" in committed_md
        # Code spans & fenced blocks must remain untouched
        assert "`![[diagram.png]]`" in committed_md
        assert "```markdown\n![[diagram.png]]\n![Architecture](images/arch%20v1.png)\n```" in committed_md

        # 3. Verify uploaded images exist in Drive backup/ and are public
        backup_img1 = drive.find_path("backup/diagram.png")
        backup_img2 = drive.find_path("backup/arch v1.png")
        assert backup_img1 is not None and backup_img2 is not None
        assert any(p.get("type") == "anyone" for p in drive.permissions_map.get(backup_img1["id"], []))
        assert any(p.get("type") == "anyone" for p in drive.permissions_map.get(backup_img2["id"], []))

        # 4. Verify staged .md was mirrored to Drive WITH the updated Drive URLs
        remote_md = drive.find_path("courses/demo/lesson.md")
        assert remote_md is not None, "Expected lesson.md to be synced to Google Drive"
        assert "https://lh3.googleusercontent.com/d/" in remote_md["content"].decode("utf-8")

        # 5. Working tree must be completely clean after commit
        assert git(tmp, "status", "--short").stdout.strip() == ""


def test_3_orphan_staged_image_blocks_commit():
    """Real hook: staging an unreferenced local image blocks git commit without touching files."""
    with tempfile.TemporaryDirectory() as tmp:
        init_temp_repo(tmp, enable_hook=True)

        # Case A: orphan image staged alone
        orphan_path = write_file(tmp, "images/unused.png", b"\x89PNG-orphan")
        git(tmp, "add", "images/unused.png")
        res_a = git(tmp, "commit", "-m", "try commit orphan", env=hook_env(), check=False)
        out_a = res_a.stdout + res_a.stderr
        assert res_a.returncode != 0, f"Expected orphan image commit to be blocked:\n{out_a}"
        assert "[BLOCKED]" in out_a, f"Expected [BLOCKED] in output:\n{out_a}"
        assert "images/unused.png" in out_a, f"Expected images/unused.png in output:\n{out_a}"
        assert os.path.exists(orphan_path), "Orphan image must not be deleted on blocked commit"

        # Case B: .md with 1 embedded image + 1 orphan image staged together -> still blocked atomically
        embedded_path = write_file(tmp, "images/used.png", b"\x89PNG-used")
        md_path = write_file(tmp, "doc.md", "![[used.png]]\n")
        git(tmp, "add", "doc.md", "images/used.png")

        res_b = git(tmp, "commit", "-m", "mixed commit", env=hook_env(), check=False)
        out_b = res_b.stdout + res_b.stderr
        assert res_b.returncode != 0, f"Expected commit with extra orphan image to be blocked:\n{out_b}"
        assert "images/unused.png" in out_b, f"Expected images/unused.png in output:\n{out_b}"
        # Must be atomic: doc.md and used.png remain completely untouched
        assert os.path.exists(embedded_path)
        with open(md_path, "r", encoding="utf-8") as f:
            assert f.read() == "![[used.png]]\n"


def test_4_filename_collision_md5_disambiguation():
    """Two different images with the same filename upload as distinct files on Drive."""
    with tempfile.TemporaryDirectory() as tmp:
        init_temp_repo(tmp, enable_hook=False)

        write_file(tmp, "topic-a/images/diagram.png", b"\x89PNG-CONTENT-A")
        write_file(tmp, "topic-b/images/diagram.png", b"\x89PNG-CONTENT-B")
        write_file(tmp, "topic-a/note.md", "![A](images/diagram.png)\n")
        write_file(tmp, "topic-b/note.md", "![B](images/diagram.png)\n")
        git(tmp, "add", ".")

        drive = FakeDriveService()
        rc = gdrive_sync.run_staged_sync(
            repo_root=tmp,
            gdrive_folder_id=drive.root_folder_id,
            service=drive,
            dry_run=False,
            sync_md=True,
        )
        assert rc == 0

        with open(os.path.join(tmp, "topic-a/note.md"), "r", encoding="utf-8") as f:
            content_a = f.read()
        with open(os.path.join(tmp, "topic-b/note.md"), "r", encoding="utf-8") as f:
            content_b = f.read()

        url_a = re.search(r"https://lh3\.googleusercontent\.com/d/\S+(?=\))", content_a).group(0)
        url_b = re.search(r"https://lh3\.googleusercontent\.com/d/\S+(?=\))", content_b).group(0)
        assert url_a != url_b, f"Collision! Both notes got the same Drive URL: {url_a}"

        # Verify 2 distinct files exist inside backup/
        backup_folder = drive.find_path("backup")
        backup_files = [
            i["name"] for i in drive.items.values()
            if backup_folder["id"] in i["parents"]
        ]
        assert len(backup_files) == 2, f"Expected 2 files in backup/, found: {backup_files}"


def test_5_shared_image_kept_when_referenced_by_unstaged_md():
    """If an unstaged .md also embeds the image, keep the local file while still unstaging it from Git."""
    with tempfile.TemporaryDirectory() as tmp:
        init_temp_repo(tmp, enable_hook=False)

        shared_img = write_file(tmp, "images/shared.png", b"\x89PNG-SHARED")
        write_file(tmp, "doc1.md", "![[shared.png]]\n")
        write_file(tmp, "doc2.md", "![[shared.png]]\n")

        # Only stage doc1.md and shared.png (doc2.md stays unstaged)
        git(tmp, "add", "doc1.md", "images/shared.png")

        drive = FakeDriveService()
        rc = gdrive_sync.run_staged_sync(
            repo_root=tmp,
            gdrive_folder_id=drive.root_folder_id,
            service=drive,
            dry_run=False,
            sync_md=True,
        )
        assert rc == 0
        git(tmp, "commit", "-m", "commit doc1 only")

        # shared.png must NOT be committed to Git, yet MUST remain on disk for doc2.md
        assert "images/shared.png" not in commit_files(tmp)
        assert os.path.exists(shared_img), "Shared image should remain locally for unstaged doc2.md"
        assert "https://lh3.googleusercontent.com/d/" in git(tmp, "show", "HEAD:doc1.md").stdout


def test_6_partial_staging_blocked():
    """Block commit if a staged .md needing link rewrite also has unstaged working-tree edits."""
    with tempfile.TemporaryDirectory() as tmp:
        init_temp_repo(tmp, enable_hook=False)

        img_path = write_file(tmp, "images/pic.png", b"\x89PNG-PIC")
        md_path = write_file(tmp, "note.md", "Line 1\n![[pic.png]]\n")
        git(tmp, "add", "note.md", "images/pic.png")

        # Make additional unstaged edit to note.md
        write_file(tmp, "note.md", "Line 1\n![[pic.png]]\nUnstaged draft line\n")

        drive = FakeDriveService()
        rc = gdrive_sync.run_staged_sync(
            repo_root=tmp,
            gdrive_folder_id=drive.root_folder_id,
            service=drive,
            dry_run=False,
            sync_md=True,
        )
        assert rc == 1, "Expected partial staging to block commit"
        assert os.path.exists(img_path), "Image must remain untouched"
        with open(md_path, "r", encoding="utf-8") as f:
            assert "Unstaged draft line" in f.read()


def test_7_real_hook_dry_run_mode():
    """Real githooks/pre-commit with GDRIVE_SYNC_DRY_RUN=1 runs end-to-end without mutating files."""
    with tempfile.TemporaryDirectory() as tmp:
        init_temp_repo(tmp, enable_hook=True)

        img_path = write_file(tmp, "images/sample.png", b"\x89PNG-DRYRUN")
        md_path = write_file(tmp, "guide.md", "![[sample.png]]\n")
        git(tmp, "add", "guide.md", "images/sample.png")

        res = git(
            tmp,
            "commit",
            "-m",
            "dry-run test",
            env=hook_env({"GDRIVE_SYNC_DRY_RUN": "1"}),
            check=False,
        )
        out = res.stdout + res.stderr
        assert res.returncode == 0, f"Dry-run hook failed:\n{out}"
        assert "[Dry-run] Would check and upload image 'sample.png'" in out, f"Unexpected output:\n{out}"
        assert "[Dry-run] Would delete local image: images/sample.png" in out, f"Unexpected output:\n{out}"
        assert os.path.exists(img_path)
        with open(md_path, "r", encoding="utf-8") as f:
            assert f.read() == "![[sample.png]]\n"


def test_8_full_vault_migration_and_orphans():
    """Full-vault scan migrates all embedded images, respects refcounts, syncs .md, and handles orphans safely."""
    with tempfile.TemporaryDirectory() as tmp:
        init_temp_repo(tmp, enable_hook=False)

        write_file(tmp, "courses/k8s/images/pod.png", b"\x89PNG-POD")
        write_file(tmp, "interesting-facts/images/shared.png", b"\x89PNG-SHARED")
        orphan_path = write_file(tmp, "old/images/orphan.png", b"\x89PNG-ORPHAN")

        write_file(tmp, "courses/k8s/lesson1.md", "Pod: ![[pod.png|300]]\nShared: ![[shared.png]]\n")
        write_file(tmp, "interesting-facts/day1.md", "Shared again: ![s](images/shared.png)\n")
        write_file(tmp, "README.md", "# Readme without local images\n")

        drive = FakeDriveService()

        # Pass 1: default mode (orphan kept & reported)
        summary = scan_all_sync.run_vault_migration(
            repo_root=tmp,
            gdrive_folder_id=drive.root_folder_id,
            service=drive,
            dry_run=False,
            sync_md=True,
            sync_all_md=False,
            backup_and_delete_orphans=False,
        )
        assert summary["md_updated"] == 2
        assert summary["images_synced"] == 2
        assert summary["images_deleted"] == 2
        assert summary["orphans_remaining"] == 1
        assert summary["orphans_cleaned"] == 0

        # Both embedded images deleted, orphan still kept
        assert not os.path.exists(os.path.join(tmp, "courses/k8s/images/pod.png"))
        assert not os.path.exists(os.path.join(tmp, "interesting-facts/images/shared.png"))
        assert os.path.exists(orphan_path)

        # Both markdown files updated & mirrored to Drive
        remote_k8s = drive.find_path("courses/k8s/lesson1.md")
        remote_day1 = drive.find_path("interesting-facts/day1.md")
        assert remote_k8s is not None and remote_day1 is not None
        assert "![pod.png|300](https://lh3.googleusercontent.com/d/" in remote_k8s["content"].decode("utf-8")
        assert "![s](https://lh3.googleusercontent.com/d/" in remote_day1["content"].decode("utf-8")
        assert drive.find_path("README.md") is None  # not synced unless sync_all_md=True

        # Pass 2: clean orphan with backup_and_delete_orphans=True
        summary2 = scan_all_sync.run_vault_migration(
            repo_root=tmp,
            gdrive_folder_id=drive.root_folder_id,
            service=drive,
            dry_run=False,
            sync_md=True,
            backup_and_delete_orphans=True,
        )
        assert summary2["orphans_cleaned"] == 1
        assert summary2["orphans_remaining"] == 0
        assert not os.path.exists(orphan_path)
        assert drive.find_path("backup/orphan.png") is not None


def run_check_repo():
    """Execute the real githooks/pre-commit in dry-run mode against the actual repository."""
    print(f"Running real pre-commit hook in DRY-RUN mode against: {REPO_ROOT}\n")
    env = os.environ.copy()
    env["GDRIVE_SYNC_DRY_RUN"] = "1"
    res = subprocess.run([HOOK_PATH], cwd=REPO_ROOT, env=env)
    return res.returncode


def main():
    parser = argparse.ArgumentParser(
        description="Test suite for Google Drive pre-commit hook."
    )
    parser.add_argument(
        "--check-repo",
        action="store_true",
        help="Run githooks/pre-commit in dry-run mode against currently staged files in this repository.",
    )
    args = parser.parse_args()

    if args.check_repo:
        sys.exit(run_check_repo())

    tests = [
        ("1. Fast-path skip for non-markdown commits (real hook)", test_1_fast_path_non_markdown),
        ("2. Happy path: Wiki/MD links, code blocks, cleanup, Git index & Drive .md sync", test_2_happy_path_wiki_md_codeblocks_and_sync),
        ("3. Orphan staged image blocks commit atomically (real hook)", test_3_orphan_staged_image_blocks_commit),
        ("4. Filename collision disambiguation via MD5", test_4_filename_collision_md5_disambiguation),
        ("5. Keep local image if still referenced by unstaged .md", test_5_shared_image_kept_when_referenced_by_unstaged_md),
        ("6. Partial staging protection on staged .md files", test_6_partial_staging_blocked),
        ("7. Real hook script in dry-run mode", test_7_real_hook_dry_run_mode),
        ("8. Full-project migration (scan_all_sync.py) with shared images & orphans", test_8_full_vault_migration_and_orphans),
    ]

    print("==========================================================")
    print("       Pre-Commit Google Drive Sync Test Suite            ")
    print("==========================================================")

    passed = 0
    failed = 0
    for name, fn in tests:
        print(f"\n>>> Running: {name}")
        try:
            fn()
            print(f"[PASS] {name}")
            passed += 1
        except Exception as exc:
            print(f"[FAIL] {name}: {exc}")
            failed += 1

    print("\n==========================================================")
    print(f"Results: {passed} passed, {failed} failed (out of {len(tests)})")
    print("==========================================================")
    sys.exit(0 if failed == 0 else 1)


if __name__ == "__main__":
    main()
