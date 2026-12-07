#!/usr/bin/env python3
"""
scan_all_sync.py
Scans the ENTIRE repository for markdown files containing embedded local images,
uploads those images to Google Drive (backup/), verifies each upload, rewrites
local links to direct Google Drive CDN URLs, deletes the local images, and syncs
the updated markdown files to Google Drive.

Also reports any orphan local images (not referenced in any markdown file) so you
can clean them up safely.

Usage:
  1. Dry-run preview (100% safe, modifies nothing):
       .venv/bin/python tools/scan_all_sync.py --dry-run

  2. Migrate all embedded images & sync updated .md files to Google Drive:
       .venv/bin/python tools/scan_all_sync.py

  3. Also backup & remove orphan images (not referenced in any .md):
       .venv/bin/python tools/scan_all_sync.py --backup-and-delete-orphans

  4. Also sync ALL .md files in the repo (not just the ones whose links changed):
       .venv/bin/python tools/scan_all_sync.py --sync-all-md
"""

import os
import sys
import argparse
from collections import Counter

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_REPO_ROOT = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))

if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import gdrive_sync  # noqa: E402


def collect_markdown_files(repo_root):
    """Return sorted list of absolute paths to all non-hidden .md files in repo_root."""
    md_files = []
    for root, dirs, files in os.walk(repo_root):
        dirs[:] = [
            d for d in dirs
            if not d.startswith('.') and d not in gdrive_sync.IGNORED_DIRS
        ]
        for filename in files:
            if filename.startswith('.'):
                continue
            if filename.lower().endswith('.md'):
                md_files.append(os.path.abspath(os.path.join(root, filename)))
    return sorted(md_files)


def run_vault_migration(
    repo_root,
    gdrive_folder_id,
    service=None,
    service_factory=None,
    dry_run=False,
    sync_md=True,
    sync_all_md=False,
    backup_and_delete_orphans=False,
):
    """
    Scan the entire repo_root and migrate all embedded local images to Google Drive.

    Processes markdown files incrementally (per-file verify -> write -> cleanup -> sync)
    so interrupted runs can resume cleanly without duplicating work.

    Returns a summary dictionary with migration statistics.
    """
    repo_root = os.path.abspath(repo_root)
    image_index = gdrive_sync.build_image_index(repo_root)
    all_local_images = {p for paths in image_index.values() for p in paths}
    all_md_files = collect_markdown_files(repo_root)

    # Pre-scan all markdown files to build reference counts & find orphan images
    md_to_refs = {}
    image_refcount = Counter()
    for md_path in all_md_files:
        refs = gdrive_sync.find_referenced_images_in_markdown(md_path, repo_root, image_index)
        if refs:
            md_to_refs[md_path] = refs
            for img in refs:
                image_refcount[img] += 1

    mds_with_images = sorted(md_to_refs.keys())
    referenced_images = set(image_refcount.keys())
    orphan_images = sorted(all_local_images - referenced_images)

    print("==========================================================")
    print("           Full-Project Google Drive Migration            ")
    print(f"  Repo Root:           {repo_root}")
    print(f"  Total .md files:     {len(all_md_files)}")
    print(f"  .md with local imgs: {len(mds_with_images)}")
    print(f"  Embedded local imgs: {len(referenced_images)}")
    print(f"  Orphan local imgs:   {len(orphan_images)}")
    print(f"  Sync updated .md:    {sync_md} (all .md: {sync_all_md})")
    print(f"  Handle orphans:      {'backup & delete' if backup_and_delete_orphans else 'report only'}")
    print(f"  Dry-run Mode:        {dry_run}")
    print("==========================================================")

    needs_drive = bool(
        mds_with_images
        or (backup_and_delete_orphans and orphan_images)
        or (sync_md and sync_all_md and all_md_files)
    )

    if not needs_drive:
        print("\nNo embedded local images found across the repository. Nothing to migrate!")
        _report_orphans(orphan_images, repo_root)
        return {
            "md_updated": 0,
            "images_synced": 0,
            "images_deleted": 0,
            "saved_bytes": 0,
            "orphans_remaining": len(orphan_images),
            "orphans_cleaned": 0,
        }

    # Lazily initialize Google Drive service
    if service is None and not dry_run:
        if service_factory is None:
            raise RuntimeError("No Google Drive service or service_factory provided.")
        service = service_factory()

    if dry_run:
        print("\n[Dry-run] Would verify or create 'backup' folder in Google Drive")
        backup_folder_id = "DRY_RUN_BACKUP_FOLDER_ID"
        remote_backup_cache = None
    else:
        backup_folder_id = gdrive_sync.get_or_create_gdrive_folder(
            service, "backup", gdrive_folder_id
        )
        print(f"\n[GDrive] Using backup folder 'backup' (ID: {backup_folder_id})")
        print("[GDrive] Pre-loading existing files in 'backup' folder...")
        remote_backup_cache = gdrive_sync.list_folder_files(service, backup_folder_id)
        existing_count = sum(len(v) for v in remote_backup_cache.values())
        print(f"[GDrive] Found {existing_count} existing file(s) in 'backup' folder.")

    upload_cache = {}
    verified_paths = set()
    gdrive_folders = {'.': gdrive_folder_id}

    md_updated_count = 0
    images_deleted_count = 0
    total_saved_bytes = 0
    synced_md_paths = set()

    # Process each markdown file that embeds local images
    for idx, md_path in enumerate(mds_with_images, start=1):
        rel_md = os.path.relpath(md_path, repo_root)
        print(f"\n[{idx}/{len(mds_with_images)}] Processing: {rel_md}")

        file_images = set()
        new_content = gdrive_sync.prepare_markdown_update(
            service,
            md_path,
            repo_root,
            image_index,
            backup_folder_id,
            upload_cache,
            file_images,
            dry_run=dry_run,
            remote_files_cache=remote_backup_cache,
        )

        if new_content is None:
            continue

        # Verify only newly uploaded images for this markdown file before mutating disk
        newly_uploaded = {
            img: url for img, url in upload_cache.items()
            if img in file_images and img not in verified_paths
        }
        if not dry_run and newly_uploaded:
            gdrive_sync.verify_uploads(service, newly_uploaded)
            verified_paths.update(newly_uploaded.keys())

        # Write updated markdown file
        if dry_run:
            print(f"  [Dry-run] Would update markdown links in: {rel_md}")
        else:
            with open(md_path, 'w', encoding='utf-8') as f:
                f.write(new_content)
            print(f"  [Updated] Markdown links in: {rel_md}")
        md_updated_count += 1

        # Delete local images once no remaining unprocessed markdown file references them
        for local_img in sorted(file_images):
            image_refcount[local_img] -= 1
            if image_refcount[local_img] > 0:
                continue

            rel_img = os.path.relpath(local_img, repo_root)
            if os.path.exists(local_img):
                total_saved_bytes += os.path.getsize(local_img)
                if dry_run:
                    print(f"  [Dry-run] Would delete local image: {rel_img}")
                else:
                    os.remove(local_img)
                    print(f"  [Deleted] Local image: {rel_img}")
                images_deleted_count += 1

        # Sync the updated markdown file to Google Drive
        if sync_md:
            rel_dir = os.path.relpath(os.path.dirname(md_path), repo_root)
            filename = os.path.basename(md_path)
            parent_id = gdrive_sync.ensure_gdrive_folder_path(
                service, rel_dir, gdrive_folder_id, gdrive_folders, dry_run=dry_run
            )
            gdrive_sync.upload_or_update_file(
                service, md_path, filename, parent_id, dry_run=dry_run
            )
            synced_md_paths.add(md_path)

    # Optionally sync remaining markdown files that had no local image changes
    if sync_md and sync_all_md:
        remaining_mds = [p for p in all_md_files if p not in synced_md_paths]
        if remaining_mds:
            print(f"\n[Mirroring] Syncing remaining {len(remaining_mds)} markdown file(s) to Google Drive...")
            for md_path in remaining_mds:
                rel_dir = os.path.relpath(os.path.dirname(md_path), repo_root)
                filename = os.path.basename(md_path)
                parent_id = gdrive_sync.ensure_gdrive_folder_path(
                    service, rel_dir, gdrive_folder_id, gdrive_folders, dry_run=dry_run
                )
                gdrive_sync.upload_or_update_file(
                    service, md_path, filename, parent_id, dry_run=dry_run
                )

    # Handle orphan local images (not referenced by any .md file)
    orphans_cleaned = 0
    remaining_orphans = list(orphan_images)
    if orphan_images:
        if backup_and_delete_orphans:
            print(f"\n[Orphans] Backing up & deleting {len(orphan_images)} orphan local image(s)...")
            orphan_uploads = {}
            for orphan_path in orphan_images:
                rel_orphan = os.path.relpath(orphan_path, repo_root)
                img_name = os.path.basename(orphan_path)
                url, _ = gdrive_sync.find_or_upload_image(
                    service, img_name, orphan_path, backup_folder_id,
                    dry_run=dry_run, remote_files_cache=remote_backup_cache,
                )
                orphan_uploads[orphan_path] = url

            if not dry_run and orphan_uploads:
                gdrive_sync.verify_uploads(service, orphan_uploads)

            for orphan_path in orphan_images:
                rel_orphan = os.path.relpath(orphan_path, repo_root)
                if os.path.exists(orphan_path):
                    total_saved_bytes += os.path.getsize(orphan_path)
                    if dry_run:
                        print(f"  [Dry-run] Would delete orphan image: {rel_orphan}")
                    else:
                        os.remove(orphan_path)
                        print(f"  [Deleted] Orphan image: {rel_orphan}")
                    orphans_cleaned += 1
            remaining_orphans = []
        else:
            _report_orphans(orphan_images, repo_root)

    saved_mb = total_saved_bytes / (1024 * 1024)
    saved_kb = total_saved_bytes / 1024

    print("\n==========================================================")
    print("             Full-Project Migration Summary               ")
    print(f"  Markdown files updated:   {md_updated_count}")
    print(f"  Embedded images synced:   {len(upload_cache)}")
    print(f"  Embedded images deleted:  {images_deleted_count}")
    print(f"  Orphan images cleaned:    {orphans_cleaned}")
    print(f"  Orphan images remaining:  {len(remaining_orphans)}")
    print(f"  Local space reclaimed:    {saved_kb:.2f} KB ({saved_mb:.2f} MB)")
    print(f"  Dry-run Mode:             {dry_run}")
    print("==========================================================")

    if not dry_run and (md_updated_count > 0 or orphans_cleaned > 0):
        print("\nNext steps:")
        print("  1. Review changes:  git status")
        print("  2. Stage & commit:  git add -A && git commit -m 'chore: migrate local images to Google Drive'")
        print("     (If pre-commit hook is active, use --no-verify or SKIP_GDRIVE_SYNC=1 for this migration commit)")

    return {
        "md_updated": md_updated_count,
        "images_synced": len(upload_cache),
        "images_deleted": images_deleted_count,
        "saved_bytes": total_saved_bytes,
        "orphans_remaining": len(remaining_orphans),
        "orphans_cleaned": orphans_cleaned,
    }


def _report_orphans(orphan_images, repo_root):
    if not orphan_images:
        return
    print(f"\n[Warning] Found {len(orphan_images)} orphan local image(s) NOT embedded in any .md file:")
    for img in orphan_images:
        print(f"  - {os.path.relpath(img, repo_root)}")
    print(
        "  (Kept untouched for safety. Re-run with --backup-and-delete-orphans to upload "
        "them to Google Drive 'backup/' and remove them locally.)"
    )


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Scan the entire repository, upload all embedded local images to Google Drive, "
            "update markdown links, delete local images, and sync updated markdown files."
        )
    )
    parser.add_argument("--credentials", help="Google Service Account or OAuth secrets JSON string or file path.")
    parser.add_argument("--token", help="Google OAuth authorized user token JSON string or file path.")
    parser.add_argument("--folder-id", help="Google Drive Root Folder ID.")
    parser.add_argument("--repo-root", help="Explicit repository root directory (defaults to parent of tools/).")
    parser.add_argument("--sync-all-md", action="store_true", help="Also mirror markdown files that had no local image changes.")
    parser.add_argument("--no-sync-md", action="store_true", help="Skip syncing markdown files to Google Drive.")
    parser.add_argument(
        "--backup-and-delete-orphans",
        action="store_true",
        help="Upload orphan images (not referenced in any .md) to Drive 'backup/' and delete them locally.",
    )
    parser.add_argument("--dry-run", action="store_true", help="Preview all actions without uploading, editing, or deleting any files.")

    args = parser.parse_args()

    repo_root = os.path.abspath(args.repo_root) if args.repo_root else DEFAULT_REPO_ROOT
    gdrive_sync.load_env_files(repo_root, SCRIPT_DIR)
    if repo_root != DEFAULT_REPO_ROOT:
        gdrive_sync.load_env_files(DEFAULT_REPO_ROOT, SCRIPT_DIR)

    raw_creds = args.credentials or os.getenv("GDRIVE_SERVICE_ACCOUNT_KEY")
    raw_token = args.token or os.getenv("GDRIVE_TOKEN_JSON") or os.getenv("GDRIVE_TOKEN_PATH") or "token.json"
    gdrive_folder_id = args.folder_id or os.getenv("GDRIVE_FOLDER_ID")

    search_dirs = [repo_root, DEFAULT_REPO_ROOT, SCRIPT_DIR]
    creds_json = gdrive_sync.resolve_config_path(raw_creds, search_dirs)
    token_json = gdrive_sync.resolve_config_path(raw_token, search_dirs)
    default_token_path = os.path.join(DEFAULT_REPO_ROOT, "token.json")

    if not gdrive_folder_id and not args.dry_run:
        print("Error: Missing target folder ID. Provide --folder-id or set GDRIVE_FOLDER_ID.")
        sys.exit(1)

    def make_service():
        if not creds_json:
            raise ValueError(
                "Missing credentials. Provide --credentials or set GDRIVE_SERVICE_ACCOUNT_KEY."
            )
        return gdrive_sync.get_gdrive_service(
            creds_json,
            token_json,
            non_interactive=False,
            default_token_path=default_token_path,
        )

    try:
        run_vault_migration(
            repo_root=repo_root,
            gdrive_folder_id=gdrive_folder_id or "DRY_RUN_ROOT_FOLDER_ID",
            service=None,
            service_factory=make_service,
            dry_run=args.dry_run,
            sync_md=not args.no_sync_md,
            sync_all_md=args.sync_all_md,
            backup_and_delete_orphans=args.backup_and_delete_orphans,
        )
    except Exception as e:
        print(f"\n[Migration Failed] {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
