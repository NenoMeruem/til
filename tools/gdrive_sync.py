#!/usr/bin/env python3
"""
gdrive_sync.py
This script syncs project markdown files and image files to Google Drive,
replaces local image paths with direct Google Drive CDN URLs, and removes
original local images to optimize repository size.

Supports two execution modes:
1. Full directory mode (default): scans DOCS_DIR / IMAGES_DIR and mirrors docs.
2. Pre-commit staged mode (--staged): scans only Git staged .md files, blocks
   orphan staged local images, uploads embedded images, verifies uploads,
   updates .md links, cleans up local images, updates Git index, and syncs the
   staged .md files to Google Drive.
"""

import os
import sys
import re
import json
import time
import hashlib
import argparse
import subprocess
import urllib.parse
from datetime import datetime, timezone
from dotenv import load_dotenv

# Regex for wiki links: ![[filename.png]] or ![[filename.png|300]]
WIKI_IMAGE_RE = re.compile(r'!\[\[([^\]|]+)(?:\|([^\]]*))?\]\]')

# Regex for standard markdown links: ![alt](path) or ![alt](<path with spaces>)
MD_IMAGE_RE = re.compile(r'!\[([^\]]*)\]\(([^)]+)\)')

# Regex matching fenced code blocks (``` or ~~~) and inline code (`...`)
# Single capturing group so re.split yields alternating [text, code, text, code, ...]
CODE_SEGMENT_RE = re.compile(
    r'(^[ \t]*```[^\n]*\n[\s\S]*?^[ \t]*```[ \t]*$'
    r'|^[ \t]*~~~[^\n]*\n[\s\S]*?^[ \t]*~~~[ \t]*$'
    r'|`+[^`\n]+`+)',
    re.MULTILINE,
)

IMAGE_EXTENSIONS = {
    '.png', '.jpg', '.jpeg', '.gif', '.webp', '.svg',
    '.bmp', '.tiff', '.tif', '.ico', '.avif', '.heic',
}

IGNORED_DIRS = {'.git', '.venv', '.obsidian', '__pycache__', 'node_modules'}
SENSITIVE_FILES = {'.env', 'credentials.json', 'token.json'}


RETRYABLE_HTTP_STATUSES = {408, 410, 429, 500, 502, 503, 504}
RESUMABLE_THRESHOLD_BYTES = 5 * 1024 * 1024  # Use multipart upload for files <= 5 MB


def _is_retryable_error(exc):
    """Return True if exc is a transient Google Drive HTTP or network error."""
    status = getattr(getattr(exc, 'resp', None), 'status', None)
    if status is not None:
        try:
            status_int = int(status)
        except (TypeError, ValueError):
            status_int = None
        if status_int in RETRYABLE_HTTP_STATUSES:
            return True
        if status_int == 403 and any(
            reason in str(exc) for reason in ('rateLimitExceeded', 'userRateLimitExceeded', 'backendError')
        ):
            return True
    if isinstance(exc, (ConnectionError, TimeoutError)):
        return True
    return False


def execute_with_retry(fn, description="Google Drive request", max_retries=5, base_delay=1.5):
    """
    Execute a zero-arg callable with exponential backoff on transient Drive errors
    (including HTTP 410 Gone resumable upload drops, 429, 5xx, and network timeouts).
    """
    for attempt in range(1, max_retries + 1):
        try:
            return fn()
        except Exception as exc:
            if attempt >= max_retries or not _is_retryable_error(exc):
                raise
            delay = base_delay * (2 ** (attempt - 1))
            print(
                f"  [Retry {attempt}/{max_retries - 1}] Transient error during {description}: {exc}. "
                f"Retrying in {delay:.1f}s..."
            )
            time.sleep(delay)


def _import_google_libs():
    try:
        from google.oauth2 import service_account
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build
        from googleapiclient.http import MediaFileUpload
        return service_account, Credentials, build, MediaFileUpload
    except ImportError:
        print(
            "Error: Missing required libraries. Please run: "
            "pip install google-api-python-client google-auth-httplib2 google-auth-oauthlib"
        )
        sys.exit(1)


def escape_gdrive_query(value):
    """Escape backslashes and single quotes for Google Drive API query strings."""
    return value.replace("\\", "\\\\").replace("'", "\\'")


def compute_file_md5(file_path):
    """Compute the MD5 hex digest of a local file."""
    hasher = hashlib.md5()
    with open(file_path, 'rb') as f:
        for chunk in iter(lambda: f.read(8192), b''):
            hasher.update(chunk)
    return hasher.hexdigest()


def is_image_filename(path_or_name):
    """Return True if the filename has a recognized image extension."""
    _, ext = os.path.splitext(path_or_name.strip())
    return ext.lower() in IMAGE_EXTENSIONS


def is_subpath(path, parent):
    """Return True if path is a child or matches the parent directory path."""
    abs_path = os.path.abspath(path)
    abs_parent = os.path.abspath(parent)
    return abs_path.startswith(abs_parent + os.sep) or abs_path == abs_parent


def resolve_config_path(path_or_json, search_dirs):
    """
    Resolve a file path against CWD and search_dirs.
    If the value looks like raw JSON, return it unchanged.
    """
    if not path_or_json:
        return None
    stripped = path_or_json.strip()
    if stripped.startswith('{'):
        return stripped
    if os.path.exists(stripped):
        return os.path.abspath(stripped)
    for base_dir in search_dirs:
        candidate = os.path.join(base_dir, stripped)
        if os.path.exists(candidate):
            return os.path.abspath(candidate)
    # Return default path anchored to first search dir for new token creation
    return os.path.abspath(os.path.join(search_dirs[0], stripped)) if search_dirs else stripped


def load_env_files(repo_root, script_dir):
    """Load .env files from repo root and tools directory without overriding existing env vars."""
    for candidate in (
        os.path.join(repo_root, '.env'),
        os.path.join(script_dir, '.env'),
    ):
        if os.path.exists(candidate):
            load_dotenv(candidate, override=False)


def get_gdrive_service(creds_path_or_json, token_path_or_json=None, non_interactive=False, default_token_path=None):
    """
    Authenticate with Google Drive API.
    Supports:
    1. Google Cloud Service Account JSON.
    2. Google OAuth 2.0 Client credentials (if JSON has 'installed' or 'web' section).
    """
    service_account, Credentials, build, _ = _import_google_libs()
    scopes = ['https://www.googleapis.com/auth/drive']

    # 1. Parse credentials JSON
    try:
        if os.path.exists(creds_path_or_json):
            with open(creds_path_or_json, 'r', encoding='utf-8') as f:
                creds_data = json.load(f)
        else:
            creds_data = json.loads(creds_path_or_json)
    except Exception as e:
        raise ValueError(f"Failed to parse credentials JSON: {e}")

    # Check if it is a Service Account key
    if creds_data.get('type') == 'service_account':
        print("Authenticating using Google Cloud Service Account...")
        if os.path.exists(creds_path_or_json):
            creds = service_account.Credentials.from_service_account_file(
                creds_path_or_json, scopes=scopes
            )
        else:
            creds = service_account.Credentials.from_service_account_info(
                creds_data, scopes=scopes
            )
        return build('drive', 'v3', credentials=creds)

    # Check if it is an OAuth 2.0 Client secrets
    if 'installed' in creds_data or 'web' in creds_data:
        print("Authenticating using Google OAuth 2.0 User Credentials...")
        creds = None
        token_file_to_save = default_token_path or "token.json"

        # Load token if provided
        if token_path_or_json:
            if not token_path_or_json.strip().startswith('{'):
                token_file_to_save = token_path_or_json
            if os.path.exists(token_path_or_json):
                creds = Credentials.from_authorized_user_file(token_path_or_json, scopes)
            else:
                try:
                    token_data = json.loads(token_path_or_json)
                    creds = Credentials.from_authorized_user_info(token_data, scopes)
                except json.JSONDecodeError:
                    pass

        # If token is invalid/expired, refresh or prompt browser authentication
        if not creds or not creds.valid:
            refreshed = False
            if creds and creds.expired and creds.refresh_token:
                try:
                    from google.auth.transport.requests import Request
                    creds.refresh(Request())
                    refreshed = True
                    # Persist refreshed token when backed by a local file
                    if token_file_to_save and not token_file_to_save.strip().startswith('{'):
                        try:
                            with open(token_file_to_save, 'w', encoding='utf-8') as tf:
                                tf.write(creds.to_json())
                        except OSError as save_err:
                            print(f"  [Warning] Could not save refreshed token to {token_file_to_save}: {save_err}")
                except Exception as refresh_err:
                    print(f"  [Warning] Failed to refresh OAuth token: {refresh_err}")

            if not refreshed:
                if non_interactive:
                    raise RuntimeError(
                        "OAuth token is missing or expired and cannot open a browser in non-interactive mode. "
                        "Please run '.venv/bin/python tools/gdrive_sync.py --auth-only' in your terminal to re-authenticate."
                    )
                from google_auth_oauthlib.flow import InstalledAppFlow
                if os.path.exists(creds_path_or_json):
                    flow = InstalledAppFlow.from_client_secrets_file(
                        creds_path_or_json, scopes
                    )
                else:
                    flow = InstalledAppFlow.from_client_config(
                        creds_data, scopes
                    )
                creds = flow.run_local_server(port=0)

                with open(token_file_to_save, "w", encoding="utf-8") as token_file:
                    token_file.write(creds.to_json())
                print(
                    f"New OAuth token has been saved to {token_file_to_save}. "
                    "You should add this file's content to your secrets if using CI/CD."
                )

        return build('drive', 'v3', credentials=creds)

    raise ValueError(
        "Unknown credentials JSON format. Must be a Service Account key or OAuth Client Secrets file."
    )


def get_or_create_gdrive_folder(service, name, parent_id):
    """Find a folder by name under the specified parent. Create it if it doesn't exist."""
    escaped_name = escape_gdrive_query(name)
    query = (
        f"name = '{escaped_name}' and '{parent_id}' in parents "
        f"and mimeType = 'application/vnd.google-apps.folder' and trashed = false"
    )
    results = execute_with_retry(
        lambda: service.files().list(
            q=query,
            spaces='drive',
            fields='files(id)',
            supportsAllDrives=True,
            includeItemsFromAllDrives=True,
        ).execute(),
        description=f"listing folder '{name}'",
    )
    items = results.get('files', [])

    if items:
        return items[0]['id']

    file_metadata = {
        'name': name,
        'mimeType': 'application/vnd.google-apps.folder',
        'parents': [parent_id],
    }
    folder = execute_with_retry(
        lambda: service.files().create(
            body=file_metadata,
            fields='id',
            supportsAllDrives=True,
        ).execute(),
        description=f"creating folder '{name}'",
    )
    return folder.get('id')


def build_image_index(root_dir):
    """
    Walk root_dir once and map image basename -> list of absolute paths.
    Skips hidden/ignored directories.
    """
    index = {}
    for root, dirs, files in os.walk(root_dir):
        dirs[:] = [d for d in dirs if not d.startswith('.') and d not in IGNORED_DIRS]
        for filename in files:
            if filename.startswith('.'):
                continue
            if is_image_filename(filename):
                abs_path = os.path.abspath(os.path.join(root, filename))
                index.setdefault(filename, []).append(abs_path)
    return index


def pick_closest_path(candidates, md_dir):
    """Choose the candidate path closest in directory hierarchy to md_dir."""
    if len(candidates) == 1:
        return candidates[0]

    abs_md_dir = os.path.abspath(md_dir)

    def score(candidate):
        cand_dir = os.path.dirname(os.path.abspath(candidate))
        try:
            common = os.path.commonpath([abs_md_dir, cand_dir])
            common_depth = len(common.split(os.sep))
        except ValueError:
            common_depth = 0
        # Prefer files inside md_dir subtree, then highest common directory depth, then shortest path
        in_subtree = 1 if is_subpath(candidate, abs_md_dir) else 0
        return (-in_subtree, -common_depth, len(candidate))

    return sorted(candidates, key=score)[0]


def resolve_local_image(target_raw, md_path, search_root, image_index, is_wiki=False):
    """
    Resolve a markdown or wiki image link target to an existing local image path inside search_root.
    Returns absolute path or None if external / non-image / not found.
    """
    target = target_raw.strip()
    if not target:
        return None

    # Strip optional angle brackets in Markdown: ![alt](<path with spaces.png>)
    if not is_wiki and target.startswith('<') and target.endswith('>'):
        target = target[1:-1].strip()

    # Strip optional Markdown title: path.png "title" or path.png 'title'
    if not is_wiki:
        title_match = re.match(r'^(.+?)\s+["\'][^"\']*["\']$', target)
        if title_match:
            target = title_match.group(1).strip()

    if target.startswith(('http://', 'https://', 'data:', '#')):
        return None

    img_path = target if is_wiki else urllib.parse.unquote(target)
    if not is_image_filename(img_path):
        return None

    md_dir = os.path.dirname(os.path.abspath(md_path))
    abs_search_root = os.path.abspath(search_root)

    # 1. Direct relative path from the markdown file's directory
    candidate = os.path.abspath(os.path.join(md_dir, img_path))
    if os.path.isfile(candidate) and is_subpath(candidate, abs_search_root):
        return candidate

    # 2. Direct path relative to search_root (for root-relative Obsidian wiki paths)
    candidate_root = os.path.abspath(os.path.join(abs_search_root, img_path.lstrip('/')))
    if os.path.isfile(candidate_root) and is_subpath(candidate_root, abs_search_root):
        return candidate_root

    # 3. Fallback: lookup by basename in pre-built image index
    basename = os.path.basename(img_path)
    matches = [p for p in image_index.get(basename, []) if is_subpath(p, abs_search_root) and os.path.isfile(p)]
    if matches:
        return pick_closest_path(matches, md_dir)

    return None


def apply_outside_code_blocks(content, transform_fn):
    """Apply transform_fn only to markdown text outside fenced code blocks and inline code."""
    segments = CODE_SEGMENT_RE.split(content)
    for idx in range(0, len(segments), 2):
        segments[idx] = transform_fn(segments[idx])
    return "".join(segments)


def find_referenced_images_in_markdown(md_path, search_root, image_index):
    """
    Scan a markdown file (ignoring code blocks) and return a set of absolute local image paths
    embedded in the file.
    """
    with open(md_path, 'r', encoding='utf-8') as f:
        content = f.read()

    referenced = set()

    def scan_segment(segment):
        for match in WIKI_IMAGE_RE.finditer(segment):
            resolved = resolve_local_image(
                match.group(1), md_path, search_root, image_index, is_wiki=True
            )
            if resolved:
                referenced.add(resolved)
        for match in MD_IMAGE_RE.finditer(segment):
            resolved = resolve_local_image(
                match.group(2), md_path, search_root, image_index, is_wiki=False
            )
            if resolved:
                referenced.add(resolved)
        return segment

    apply_outside_code_blocks(content, scan_segment)
    return referenced


def ensure_public_permission(service, file_id):
    """Ensure the Google Drive file has anyone/reader permission for public hotlinking."""
    try:
        perms_resp = service.permissions().list(
            fileId=file_id,
            fields='permissions(type, role)',
            supportsAllDrives=True,
        ).execute()
        for perm in perms_resp.get('permissions', []):
            if perm.get('type') == 'anyone' and perm.get('role') in ('reader', 'commenter', 'writer'):
                return
    except Exception:
        # Fall through and attempt to create permission directly
        pass

    permission = {'role': 'reader', 'type': 'anyone'}
    execute_with_retry(
        lambda: service.permissions().create(
            fileId=file_id,
            body=permission,
            supportsAllDrives=True,
        ).execute(),
        description=f"setting public permission on {file_id}",
    )


def list_folder_files(service, folder_id):
    """
    List all non-trashed non-folder files in a Google Drive folder (with pagination).
    Returns dict: filename -> list[{'id': ..., 'name': ..., 'md5Checksum': ...}].
    """
    files_by_name = {}
    page_token = None
    query = (
        f"'{folder_id}' in parents "
        f"and mimeType != 'application/vnd.google-apps.folder' and trashed = false"
    )
    while True:
        resp = execute_with_retry(
            lambda pt=page_token: service.files().list(
                q=query,
                spaces='drive',
                fields='nextPageToken, files(id, name, md5Checksum)',
                pageSize=1000,
                pageToken=pt,
                supportsAllDrives=True,
                includeItemsFromAllDrives=True,
            ).execute(),
            description=f"listing backup folder {folder_id}",
        )
        for item in resp.get('files', []):
            files_by_name.setdefault(item['name'], []).append(item)
        page_token = resp.get('nextPageToken')
        if not page_token:
            break
    return files_by_name


def find_or_upload_image(
    service, image_name, local_image_path, backup_folder_id,
    dry_run=False, remote_files_cache=None
):
    """
    Check if the image is already in the GDrive backup folder (matching MD5 to avoid collisions).
    If a file with the same name has different content, disambiguate with an MD5 suffix.
    Optional remote_files_cache (from list_folder_files) avoids repeated list API calls.
    Returns (direct_view_url, file_id).
    """
    if dry_run:
        print(f"  [Dry-run] Would check and upload image '{image_name}' to backup folder")
        return "https://lh3.googleusercontent.com/d/DRY_RUN_PLACEHOLDER_ID", "DRY_RUN_PLACEHOLDER_ID"

    _, _, _, MediaFileUpload = _import_google_libs()
    local_md5 = compute_file_md5(local_image_path)

    def query_by_name(name):
        if remote_files_cache is not None:
            return list(remote_files_cache.get(name, []))
        escaped = escape_gdrive_query(name)
        query = f"name = '{escaped}' and '{backup_folder_id}' in parents and trashed = false"
        results = service.files().list(
            q=query,
            spaces='drive',
            fields='files(id, md5Checksum)',
            supportsAllDrives=True,
            includeItemsFromAllDrives=True,
        ).execute()
        return results.get('files', [])

    upload_name = image_name
    items = query_by_name(upload_name)

    if items:
        # Reuse existing file only if content matches (or remote has no md5Checksum metadata)
        for item in items:
            remote_md5 = item.get('md5Checksum')
            if remote_md5 is None or remote_md5 == local_md5:
                file_id = item['id']
                ensure_public_permission(service, file_id)
                print(f"  [Found on GDrive] Image '{upload_name}' already backed up (ID: {file_id})")
                return f"https://lh3.googleusercontent.com/d/{file_id}", file_id

        # Same filename exists on Drive with DIFFERENT content -> disambiguate using MD5 prefix
        stem, ext = os.path.splitext(image_name)
        upload_name = f"{stem}_{local_md5[:8]}{ext}"
        disambiguated_items = query_by_name(upload_name)
        if disambiguated_items:
            file_id = disambiguated_items[0]['id']
            ensure_public_permission(service, file_id)
            print(f"  [Found on GDrive] Image '{upload_name}' already backed up (ID: {file_id})")
            return f"https://lh3.googleusercontent.com/d/{file_id}", file_id

    print(f"  [Uploading] Image '{upload_name}' to backup folder...")
    file_metadata = {
        'name': upload_name,
        'parents': [backup_folder_id],
    }
    use_resumable = os.path.getsize(local_image_path) > RESUMABLE_THRESHOLD_BYTES

    def _upload():
        media = MediaFileUpload(local_image_path, resumable=use_resumable)
        return service.files().create(
            body=file_metadata,
            media_body=media,
            fields='id',
            supportsAllDrives=True,
        ).execute()

    file_obj = execute_with_retry(_upload, description=f"uploading image '{upload_name}'")
    file_id = file_obj.get('id')

    ensure_public_permission(service, file_id)
    if remote_files_cache is not None:
        remote_files_cache.setdefault(upload_name, []).append({
            'id': file_id,
            'name': upload_name,
            'md5Checksum': local_md5,
        })
    print(f"  [Success] Image '{upload_name}' uploaded and made public (ID: {file_id})")
    return f"https://lh3.googleusercontent.com/d/{file_id}", file_id


def prepare_markdown_update(
    service, md_path, search_root, image_index, backup_folder_id,
    upload_cache, files_to_delete, dry_run=False, remote_files_cache=None
):
    """
    Scan a markdown file (outside code blocks), upload embedded local images,
    and return the updated markdown content (or None if no changes were made).
    Does NOT write to disk yet so callers can verify uploads before mutating files.
    """
    with open(md_path, 'r', encoding='utf-8') as f:
        content = f.read()

    modified = False

    def process_image(local_img_path):
        local_img_path = os.path.abspath(local_img_path)
        if not is_subpath(local_img_path, search_root):
            return None
        if not os.path.isfile(local_img_path):
            return None

        if local_img_path in upload_cache:
            files_to_delete.add(local_img_path)
            return upload_cache[local_img_path]

        img_name = os.path.basename(local_img_path)
        gdrive_url, _ = find_or_upload_image(
            service, img_name, local_img_path, backup_folder_id,
            dry_run=dry_run, remote_files_cache=remote_files_cache
        )

        upload_cache[local_img_path] = gdrive_url
        files_to_delete.add(local_img_path)
        return gdrive_url

    def repl_wiki(match):
        nonlocal modified
        img_target = match.group(1).strip()
        attrs = match.group(2)

        resolved_path = resolve_local_image(
            img_target, md_path, search_root, image_index, is_wiki=True
        )
        if resolved_path:
            gdrive_url = process_image(resolved_path)
            if gdrive_url:
                modified = True
                alt_text = os.path.basename(img_target)
                if attrs:
                    alt_text = f"{alt_text}|{attrs.strip()}"
                return f"![{alt_text}]({gdrive_url})"
        return match.group(0)

    def repl_md(match):
        nonlocal modified
        alt_text = match.group(1)
        img_target_raw = match.group(2)

        resolved_path = resolve_local_image(
            img_target_raw, md_path, search_root, image_index, is_wiki=False
        )
        if resolved_path:
            gdrive_url = process_image(resolved_path)
            if gdrive_url:
                modified = True
                return f"![{alt_text}]({gdrive_url})"
        return match.group(0)

    def transform_segment(segment):
        segment = WIKI_IMAGE_RE.sub(repl_wiki, segment)
        segment = MD_IMAGE_RE.sub(repl_md, segment)
        return segment

    new_content = apply_outside_code_blocks(content, transform_segment)
    if modified and new_content != content:
        return new_content
    return None


def verify_uploads(service, upload_cache):
    """Verify that all uploaded images actually exist and are not trashed on Google Drive."""
    print("\n[Verifying] Verifying uploaded images on Google Drive...")
    for local_path, gdrive_url in upload_cache.items():
        if "DRY_RUN_PLACEHOLDER_ID" in gdrive_url:
            continue
        file_id = gdrive_url.split('/')[-1]
        try:
            meta = execute_with_retry(
                lambda fid=file_id: service.files().get(
                    fileId=fid,
                    fields='id, name, trashed',
                    supportsAllDrives=True,
                ).execute(),
                description=f"verifying file {file_id}",
            )
            if meta.get('trashed', False):
                raise RuntimeError(f"File {meta.get('name')} (ID: {file_id}) is marked as trashed.")
            print(f"  [Verified] GDrive file ID {file_id} is active and verified.")
        except Exception as e:
            raise RuntimeError(
                f"Verification failed for {local_path} (ID: {file_id}). GDrive returned: {e}"
            )
    print("[Success] All images verified successfully on Google Drive!")
    return True


def parse_gdrive_time(gdrive_time_str):
    t_str = gdrive_time_str.replace('Z', '+00:00')
    return datetime.fromisoformat(t_str)


def upload_or_update_file(service, local_file_path, filename, parent_folder_id, dry_run=False):
    """
    Mirror a local document/file to Google Drive. Updates the file on Drive
    if local modification time is newer (> 2s) or file sizes differ.
    """
    if dry_run:
        print(f"  [Dry-run] Would upload/update document: '{filename}'")
        return

    _, _, _, MediaFileUpload = _import_google_libs()

    local_mtime = datetime.fromtimestamp(os.path.getmtime(local_file_path), tz=timezone.utc)
    local_size = os.path.getsize(local_file_path)

    escaped_name = escape_gdrive_query(filename)
    query = (
        f"name = '{escaped_name}' and '{parent_folder_id}' in parents "
        f"and mimeType != 'application/vnd.google-apps.folder' and trashed = false"
    )
    results = execute_with_retry(
        lambda: service.files().list(
            q=query,
            spaces='drive',
            fields='files(id, modifiedTime, size)',
            supportsAllDrives=True,
            includeItemsFromAllDrives=True,
        ).execute(),
        description=f"checking document '{filename}'",
    )
    items = results.get('files', [])

    file_metadata = {
        'name': filename,
        'parents': [parent_folder_id],
    }
    use_resumable = local_size > RESUMABLE_THRESHOLD_BYTES

    if items:
        file_id = items[0]['id']
        remote_mtime_str = items[0].get('modifiedTime')
        remote_size = int(items[0].get('size', 0))

        should_update = False
        if remote_mtime_str:
            remote_mtime = parse_gdrive_time(remote_mtime_str)
            if (local_mtime - remote_mtime).total_seconds() > 2 or local_size != remote_size:
                should_update = True
        else:
            should_update = True

        if should_update:
            print(f"  [Updating] Document: '{filename}'...")

            def _update_doc():
                media = MediaFileUpload(local_file_path, resumable=use_resumable)
                return service.files().update(
                    fileId=file_id,
                    media_body=media,
                    supportsAllDrives=True,
                ).execute()

            execute_with_retry(_update_doc, description=f"updating document '{filename}'")
    else:
        print(f"  [Uploading] New document: '{filename}'...")

        def _create_doc():
            media = MediaFileUpload(local_file_path, resumable=use_resumable)
            return service.files().create(
                body=file_metadata,
                media_body=media,
                fields='id',
                supportsAllDrives=True,
            ).execute()

        execute_with_retry(_create_doc, description=f"uploading document '{filename}'")


def ensure_gdrive_folder_path(service, relative_dirpath, root_gdrive_folder_id, gdrive_folders, dry_run=False):
    """Ensure every folder component in relative_dirpath exists under root_gdrive_folder_id."""
    if not relative_dirpath or relative_dirpath == '.':
        return root_gdrive_folder_id
    if relative_dirpath in gdrive_folders:
        return gdrive_folders[relative_dirpath]

    parts = relative_dirpath.split(os.sep)
    curr_rel = ""
    curr_parent_id = root_gdrive_folder_id
    for part in parts:
        curr_rel = part if not curr_rel else os.path.join(curr_rel, part)
        if curr_rel not in gdrive_folders:
            if dry_run:
                print(f"  [Dry-run] Would create/find folder '{part}' under parent ID {curr_parent_id}")
                curr_parent_id = f"DRY_RUN_FOLDER_{curr_rel}"
                gdrive_folders[curr_rel] = curr_parent_id
            else:
                curr_parent_id = get_or_create_gdrive_folder(service, part, curr_parent_id)
                gdrive_folders[curr_rel] = curr_parent_id
        else:
            curr_parent_id = gdrive_folders[curr_rel]

    return curr_parent_id


def sync_specific_files_to_gdrive(service, file_paths, base_dir, root_gdrive_folder_id, dry_run=False):
    """Mirror only the specified list of local files to their corresponding paths on Google Drive."""
    if not file_paths:
        return

    print(f"\n[Mirroring] Syncing {len(file_paths)} markdown file(s) to Google Drive...")
    gdrive_folders = {'.': root_gdrive_folder_id}

    for file_path in sorted(set(file_paths)):
        if not os.path.isfile(file_path):
            continue
        rel_dir = os.path.relpath(os.path.dirname(file_path), base_dir)
        filename = os.path.basename(file_path)
        parent_id = ensure_gdrive_folder_path(
            service, rel_dir, root_gdrive_folder_id, gdrive_folders, dry_run=dry_run
        )
        upload_or_update_file(service, file_path, filename, parent_id, dry_run=dry_run)


def sync_docs_to_gdrive(service, docs_dir, images_dir, root_gdrive_folder_id, dry_run=False):
    """
    Recursively mirror all documents and folders from local docs_dir to Google Drive.
    Skips hidden directories, IGNORED_DIRS, SENSITIVE_FILES, and images_dir.
    """
    print(f"\n[Mirroring] Syncing directories & documents from '{docs_dir}' to Google Drive folder...")
    gdrive_folders = {'.': root_gdrive_folder_id}

    for dirpath, dirnames, filenames in os.walk(docs_dir):
        dirnames[:] = [d for d in dirnames if not d.startswith('.') and d not in IGNORED_DIRS]

        if is_subpath(dirpath, images_dir):
            continue

        relative_dirpath = os.path.relpath(dirpath, docs_dir)
        parent_gdrive_id = ensure_gdrive_folder_path(
            service, relative_dirpath, root_gdrive_folder_id, gdrive_folders, dry_run=dry_run
        )

        # Exclude images_dir from further traversal
        for sub_dir in list(dirnames):
            sub_path = os.path.join(dirpath, sub_dir)
            if is_subpath(sub_path, images_dir):
                dirnames.remove(sub_dir)

        for filename in filenames:
            if filename.startswith('.') or filename in SENSITIVE_FILES:
                continue
            file_path = os.path.join(dirpath, filename)
            if is_subpath(file_path, images_dir):
                continue
            if any(part in file_path.split(os.sep) for part in IGNORED_DIRS):
                continue

            upload_or_update_file(service, file_path, filename, parent_gdrive_id, dry_run=dry_run)


# ---------------------------------------------------------------------------
# Git Helpers for Pre-Commit (--staged) Mode
# ---------------------------------------------------------------------------

def run_git(args, repo_root, check=True):
    """Run a git command in repo_root and return CompletedProcess."""
    return subprocess.run(
        ['git', *args],
        cwd=repo_root,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=check,
    )


def get_staged_files(repo_root):
    """Return list of absolute paths of Added/Copied/Modified files currently staged in Git."""
    res = run_git(['diff', '--cached', '--name-only', '--diff-filter=ACM', '-z'], repo_root)
    raw = res.stdout.decode('utf-8', errors='surrogateescape')
    rel_paths = [p for p in raw.split('\0') if p]
    return [os.path.abspath(os.path.join(repo_root, p)) for p in rel_paths]


def get_unstaged_modified_files(repo_root, target_files):
    """Return set of absolute paths (subset of target_files) that also have unstaged working-tree edits."""
    if not target_files:
        return set()
    rel_targets = [os.path.relpath(p, repo_root) for p in target_files]
    res = run_git(['diff', '--name-only', '-z', '--', *rel_targets], repo_root)
    raw = res.stdout.decode('utf-8', errors='surrogateescape')
    rel_paths = [p for p in raw.split('\0') if p]
    return {os.path.abspath(os.path.join(repo_root, p)) for p in rel_paths}


def find_unstaged_md_references(repo_root, excluded_md_files, candidate_images, image_index):
    """
    Check if any markdown file outside excluded_md_files still references any image in candidate_images.
    Returns dict: image_abs_path -> list[md_abs_path].
    """
    if not candidate_images:
        return {}

    excluded_set = {os.path.abspath(p) for p in excluded_md_files}
    candidate_set = {os.path.abspath(p) for p in candidate_images}
    shared_refs = {}

    for root, dirs, files in os.walk(repo_root):
        dirs[:] = [d for d in dirs if not d.startswith('.') and d not in IGNORED_DIRS]
        for filename in files:
            if not filename.endswith('.md'):
                continue
            md_path = os.path.abspath(os.path.join(root, filename))
            if md_path in excluded_set:
                continue
            try:
                refs = find_referenced_images_in_markdown(md_path, repo_root, image_index)
            except OSError:
                continue
            for img in refs.intersection(candidate_set):
                shared_refs.setdefault(img, []).append(md_path)

    return shared_refs


def run_staged_sync(
    repo_root,
    gdrive_folder_id,
    service=None,
    service_factory=None,
    dry_run=False,
    sync_md=True,
):
    """
    Execute pre-commit sync workflow on Git staged files.
    - Scans staged .md files for embedded local images.
    - Blocks commit if any staged local image is NOT embedded in a staged .md file.
    - Uploads embedded images -> verifies -> rewrites .md -> deletes local images
      (keeping local copies if still referenced by unstaged .md files) -> updates Git index.
    - Syncs staged .md files to Google Drive (if sync_md=True).

    Returns integer exit code (0 = allow commit, 1 = block commit).
    """
    staged_files = get_staged_files(repo_root)
    staged_md_files = []
    staged_image_files = []

    for abs_path in staged_files:
        rel_parts = os.path.relpath(abs_path, repo_root).split(os.sep)
        if any(part.startswith('.') or part in IGNORED_DIRS for part in rel_parts[:-1]):
            continue
        if not os.path.isfile(abs_path):
            continue
        if abs_path.lower().endswith('.md'):
            staged_md_files.append(abs_path)
        elif is_image_filename(abs_path):
            staged_image_files.append(abs_path)

    # Fast-path: nothing relevant staged
    if not staged_md_files and not staged_image_files:
        print("[pre-commit] No staged markdown or image files. Skipping Google Drive sync.")
        return 0

    image_index = build_image_index(repo_root)

    # Pre-scan staged markdown files for referenced local images
    md_referenced_images = {}
    all_referenced_images = set()
    for md_path in staged_md_files:
        refs = find_referenced_images_in_markdown(md_path, repo_root, image_index)
        md_referenced_images[md_path] = refs
        all_referenced_images.update(refs)

    # Block commit if there are staged local images NOT embedded in any staged .md file
    orphan_staged_images = [
        img for img in staged_image_files if img not in all_referenced_images
    ]
    if orphan_staged_images:
        print("\n[BLOCKED] Found staged local image(s) NOT embedded in any staged markdown file:")
        for img in orphan_staged_images:
            print(f"  - {os.path.relpath(img, repo_root)}")
        print("\nTo keep the repository lightweight, raw local images should not be committed directly.")
        print("How to resolve:")
        print("  1. Embed the image in a markdown file and stage that .md file together, OR")
        print("  2. Unstage it: git reset HEAD -- <image_path> (and delete if unused), OR")
        print("  3. Bypass once (if intentional): git commit --no-verify")
        return 1

    # Protect against partial staging on markdown files that need link rewrites
    mds_needing_rewrite = [md for md, refs in md_referenced_images.items() if refs]
    if mds_needing_rewrite and not dry_run:
        partially_staged = get_unstaged_modified_files(repo_root, mds_needing_rewrite)
        if partially_staged:
            print("\n[BLOCKED] The following staged markdown file(s) have both staged and unstaged changes:")
            for md_path in sorted(partially_staged):
                print(f"  - {os.path.relpath(md_path, repo_root)}")
            print(
                "Please stage all changes ('git add <file>') or stash unstaged edits before committing "
                "so the pre-commit hook does not overwrite or auto-stage unintended edits."
            )
            return 1

    print("==========================================================")
    print("         Google Drive Pre-Commit Sync (Staged)            ")
    print(f"  Repo Root:       {repo_root}")
    print(f"  Staged .md:      {len(staged_md_files)}")
    print(f"  Embedded images: {len(all_referenced_images)}")
    print(f"  Dry-run Mode:    {dry_run}")
    print("==========================================================")

    # Lazily initialize Google Drive client only now that we know work is required
    if service is None and not dry_run:
        if service_factory is None:
            raise RuntimeError("No Google Drive service or service_factory provided.")
        service = service_factory()

    upload_cache = {}
    files_to_delete = set()
    pending_md_updates = {}

    # 1. Upload embedded images and prepare markdown rewrites in memory
    if all_referenced_images:
        if dry_run:
            print("[Dry-run] Would verify or create 'backup' folder in Google Drive")
            backup_folder_id = "DRY_RUN_BACKUP_FOLDER_ID"
        else:
            backup_folder_id = get_or_create_gdrive_folder(service, "backup", gdrive_folder_id)
            print(f"Images will be backed up to GDrive folder 'backup' (ID: {backup_folder_id})")

        print("\n[Scanning] Processing embedded images in staged markdown files...")
        for md_path in mds_needing_rewrite:
            new_content = prepare_markdown_update(
                service,
                md_path,
                repo_root,
                image_index,
                backup_folder_id,
                upload_cache,
                files_to_delete,
                dry_run=dry_run,
            )
            if new_content is not None:
                pending_md_updates[md_path] = new_content
                print(f"  Prepared link updates for: {os.path.relpath(md_path, repo_root)}")

        # 2. Verify all uploaded images BEFORE modifying local .md files or deleting local images
        if not dry_run and upload_cache:
            verify_uploads(service, upload_cache)

        # 3. Write updated markdown files to disk
        for md_path, new_content in pending_md_updates.items():
            rel_md = os.path.relpath(md_path, repo_root)
            if dry_run:
                print(f"  [Dry-run] Would update and re-stage markdown: {rel_md}")
            else:
                with open(md_path, 'w', encoding='utf-8') as f:
                    f.write(new_content)
                print(f"  [Updated] Markdown links in: {rel_md}")

        # 4. Delete local images (unless still referenced by another unstaged .md file)
        shared_refs = find_unstaged_md_references(
            repo_root, staged_md_files, files_to_delete, image_index
        )
        print("\n[Cleanup] Cleaning up synced local image files...")
        total_saved_bytes = 0
        images_to_unstage = []

        for local_img in sorted(files_to_delete):
            rel_img = os.path.relpath(local_img, repo_root)
            images_to_unstage.append(rel_img)

            if local_img in shared_refs:
                other_mds = ", ".join(os.path.relpath(p, repo_root) for p in shared_refs[local_img])
                print(f"  [Keep local] '{rel_img}' is still referenced by unstaged file(s): {other_mds}")
                continue

            if os.path.exists(local_img):
                total_saved_bytes += os.path.getsize(local_img)
                if dry_run:
                    print(f"  [Dry-run] Would delete local image: {rel_img}")
                else:
                    os.remove(local_img)
                    print(f"  [Deleted] Local image: {rel_img}")

        print(f"Cleanup finished. Saved {total_saved_bytes / 1024:.2f} KB of local space.")

        # 5. Update Git index: remove synced images from staging area & re-stage updated .md files
        if not dry_run:
            if images_to_unstage:
                run_git(['rm', '--cached', '--ignore-unmatch', '--', *images_to_unstage], repo_root)
            if pending_md_updates:
                updated_rels = [os.path.relpath(p, repo_root) for p in pending_md_updates]
                run_git(['add', '--', *updated_rels], repo_root)
                print(f"[Git] Re-staged {len(updated_rels)} updated markdown file(s).")
        else:
            if images_to_unstage:
                print(f"  [Dry-run] Would unstage {len(images_to_unstage)} image file(s) from Git index.")

    # 6. Sync staged .md files to Google Drive
    if sync_md and staged_md_files:
        sync_specific_files_to_gdrive(
            service, staged_md_files, repo_root, gdrive_folder_id, dry_run=dry_run
        )

    print("\n==========================================================")
    print("             Pre-Commit Sync Completed!                   ")
    print("==========================================================")
    return 0


# ---------------------------------------------------------------------------
# Full Directory Sync Mode (Legacy / Manual / CI)
# ---------------------------------------------------------------------------

def run_full_sync(service, repo_root, docs_dir, images_dir, gdrive_folder_id, dry_run=False):
    """Original full-directory sync mode with safer verify-before-write semantics."""
    print("==========================================================")
    print("                Google Drive Sync Script                  ")
    print(f"  Repo Root:     {repo_root}")
    print(f"  Docs Scan Dir: {docs_dir}")
    print(f"  Images Dir:    {images_dir}")
    print(f"  GDrive Root:   {gdrive_folder_id}")
    print(f"  Dry-run Mode:  {dry_run}")
    print("==========================================================")

    if dry_run:
        print("[Dry-run] Would verify or create 'backup' folder in Google Drive")
        backup_folder_id = "DRY_RUN_BACKUP_FOLDER_ID"
    else:
        backup_folder_id = get_or_create_gdrive_folder(service, "backup", gdrive_folder_id)
        print(f"Images will be backed up to GDrive folder 'backup' (ID: {backup_folder_id})")

    image_index = build_image_index(images_dir)
    upload_cache = {}
    files_to_delete = set()
    pending_md_updates = {}

    print("\n[Scanning] Finding and updating image references in documents...")
    for root, dirs, files in os.walk(docs_dir):
        dirs[:] = [d for d in dirs if not d.startswith('.') and d not in IGNORED_DIRS]
        if is_subpath(root, images_dir):
            continue

        for filename in files:
            if filename.endswith('.md'):
                md_path = os.path.join(root, filename)
                new_content = prepare_markdown_update(
                    service,
                    md_path,
                    images_dir,
                    image_index,
                    backup_folder_id,
                    upload_cache,
                    files_to_delete,
                    dry_run=dry_run,
                )
                if new_content is not None:
                    pending_md_updates[md_path] = new_content
                    print(f"  Prepared image link updates in: {os.path.relpath(md_path, docs_dir)}")

    print(f"\nScan completed. Files with updated links: {len(pending_md_updates)}")
    print(f"Total local images queued for sync: {len(files_to_delete)}")

    if not files_to_delete:
        print("No new local images found in docs. Proceeding to document mirror...")
    else:
        if not dry_run:
            verify_uploads(service, upload_cache)

        for md_path, new_content in pending_md_updates.items():
            if not dry_run:
                with open(md_path, 'w', encoding='utf-8') as f:
                    f.write(new_content)

        print(f"\n[Cleanup] Removing local image files from '{images_dir}'...")
        total_saved_bytes = 0
        for local_file in sorted(files_to_delete):
            if os.path.exists(local_file):
                total_saved_bytes += os.path.getsize(local_file)
                if dry_run:
                    print(f"  [Dry-run] Would delete local image: {os.path.relpath(local_file, images_dir)}")
                else:
                    try:
                        os.remove(local_file)
                        print(f"  [Deleted] Local image: {os.path.relpath(local_file, images_dir)}")
                    except Exception as e:
                        print(f"  [Warning] Failed to delete {local_file}: {e}")

        print(f"Cleanup finished. Saved {total_saved_bytes / 1024:.2f} KB of local space.")

    sync_docs_to_gdrive(service, docs_dir, images_dir, gdrive_folder_id, dry_run=dry_run)

    print("\n==========================================================")
    print("                  Sync Process Completed!                 ")
    print("==========================================================")


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Sync Obsidian Vault Documents and Images to Google Drive, "
            "update image links, and release local attachments."
        )
    )
    parser.add_argument("--credentials", help="Google Service Account or OAuth secrets JSON string or file path.")
    parser.add_argument("--token", help="Google OAuth authorized user token JSON string or file path (required for OAuth user mode).")
    parser.add_argument("--folder-id", help="Google Drive Root Folder ID.")
    parser.add_argument("--docs-dir", help="Path to local documents directory to scan and mirror (full mode).")
    parser.add_argument("--images-dir", help="Path to local images directory containing files to backup and remove (full mode).")
    parser.add_argument("--staged", action="store_true", help="Pre-commit mode: process only Git staged .md files and block orphan staged images.")
    parser.add_argument("--repo-root", help="Explicit Git repository root directory (defaults to git top-level or parent of tools/).")
    parser.add_argument("--no-sync-md", action="store_true", help="In --staged mode, skip uploading staged .md files to Google Drive.")
    parser.add_argument("--non-interactive", action="store_true", help="Fail instead of opening a browser if OAuth re-authentication is required.")
    parser.add_argument("--auth-only", action="store_true", help="Only authenticate/refresh Google Drive credentials and exit.")
    parser.add_argument("--dry-run", action="store_true", help="Run without uploading, deleting, or modifying any files.")

    args = parser.parse_args()

    script_dir = os.path.dirname(os.path.abspath(__file__))
    default_repo_root = os.path.abspath(os.path.join(script_dir, ".."))
    if args.repo_root:
        repo_root = os.path.abspath(args.repo_root)
    elif args.staged:
        git_top = subprocess.run(
            ['git', 'rev-parse', '--show-toplevel'],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        repo_root = os.path.abspath(git_top.stdout.strip()) if git_top.returncode == 0 and git_top.stdout.strip() else default_repo_root
    else:
        repo_root = default_repo_root

    load_env_files(repo_root, script_dir)
    if repo_root != default_repo_root:
        load_env_files(default_repo_root, script_dir)

    raw_creds = args.credentials or os.getenv("GDRIVE_SERVICE_ACCOUNT_KEY")
    raw_token = args.token or os.getenv("GDRIVE_TOKEN_JSON") or os.getenv("GDRIVE_TOKEN_PATH") or "token.json"
    gdrive_folder_id = args.folder_id or os.getenv("GDRIVE_FOLDER_ID")

    search_dirs = [repo_root, default_repo_root, script_dir]
    creds_json = resolve_config_path(raw_creds, search_dirs)
    token_json = resolve_config_path(raw_token, search_dirs)
    default_token_path = os.path.join(default_repo_root, "token.json")
    non_interactive = args.non_interactive or (not sys.stdin.isatty())

    def make_service():
        if not creds_json:
            raise ValueError(
                "Missing credentials. Provide --credentials or set GDRIVE_SERVICE_ACCOUNT_KEY."
            )
        return get_gdrive_service(
            creds_json,
            token_json,
            non_interactive=non_interactive,
            default_token_path=default_token_path,
        )

    if args.auth_only:
        try:
            get_gdrive_service(
                creds_json,
                token_json,
                non_interactive=False,
                default_token_path=default_token_path,
            )
            print("Authentication succeeded!")
            sys.exit(0)
        except Exception as e:
            print(f"Authentication Error: {e}")
            sys.exit(1)

    if args.staged:
        if not gdrive_folder_id and not args.dry_run:
            print("Error: Missing target folder ID. Provide --folder-id or set GDRIVE_FOLDER_ID.")
            sys.exit(1)
        try:
            exit_code = run_staged_sync(
                repo_root=repo_root,
                gdrive_folder_id=gdrive_folder_id or "DRY_RUN_ROOT_FOLDER_ID",
                service=None,
                service_factory=make_service,
                dry_run=args.dry_run,
                sync_md=not args.no_sync_md,
            )
            sys.exit(exit_code)
        except Exception as e:
            print(f"\n[pre-commit Error] {e}")
            sys.exit(1)

    # Full directory mode
    docs_dir = args.docs_dir or os.getenv("DOCS_DIR")
    images_dir = args.images_dir or os.getenv("IMAGES_DIR")

    if not creds_json and not args.dry_run:
        print("Error: Missing credentials. Provide --credentials or set GDRIVE_SERVICE_ACCOUNT_KEY.")
        sys.exit(1)
    if not gdrive_folder_id and not args.dry_run:
        print("Error: Missing target folder ID. Provide --folder-id or set GDRIVE_FOLDER_ID.")
        sys.exit(1)
    if not docs_dir:
        print("Error: Missing documents scan directory. Provide --docs-dir or set DOCS_DIR.")
        sys.exit(1)
    if not images_dir:
        print("Error: Missing images attachment directory. Provide --images-dir or set IMAGES_DIR.")
        sys.exit(1)

    docs_dir = resolve_config_path(docs_dir, [repo_root])
    images_dir = resolve_config_path(images_dir, [repo_root])

    if not os.path.exists(docs_dir):
        print(f"Error: Documents directory '{docs_dir}' does not exist.")
        sys.exit(1)
    if not os.path.exists(images_dir):
        print(f"Error: Images directory '{images_dir}' does not exist.")
        sys.exit(1)

    service = None
    if not args.dry_run:
        try:
            service = make_service()
        except Exception as e:
            print(f"Authentication Error: Failed to initialize Google Drive client: {e}")
            sys.exit(1)

    try:
        run_full_sync(
            service=service,
            repo_root=repo_root,
            docs_dir=docs_dir,
            images_dir=images_dir,
            gdrive_folder_id=gdrive_folder_id or "DRY_RUN_ROOT_FOLDER_ID",
            dry_run=args.dry_run,
        )
    except Exception as e:
        print(f"\nSync Failed: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
