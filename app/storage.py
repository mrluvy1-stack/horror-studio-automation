"""Safe cleanup for temporary production assets.

Only files inside a dedicated per-job workspace are removed, and only after
YouTube returns a video ID confirming that the upload was accepted.
"""
from pathlib import Path
import shutil


def cleanup_after_verified_upload(
    workspace: str | Path,
    upload_result: dict,
    *,
    keep: tuple[str, ...] = (),
) -> int:
    """Remove a job workspace after a confirmed YouTube upload.

    Returns the number of files removed. Missing/invalid upload confirmation
    is a hard stop. Optional keep entries are relative paths inside workspace.
    """
    video_id = upload_result.get("id") if isinstance(upload_result, dict) else None
    if not isinstance(video_id, str) or not video_id.strip():
        raise ValueError("Refusing cleanup: YouTube upload has not been confirmed.")

    root = Path(workspace).resolve()
    if not root.exists():
        return 0
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Workspace must be a real directory.")

    keep_paths = set()
    for item in keep:
        candidate = (root / item).resolve()
        if root not in candidate.parents:
            raise ValueError("Kept paths must remain inside the workspace.")
        keep_paths.add(candidate)

    removed = 0
    for path in sorted(root.rglob("*"), reverse=True):
        resolved = path.resolve()
        if any(resolved == item or item in resolved.parents for item in keep_paths):
            continue
        if path.is_symlink() or path.is_file():
            path.unlink(missing_ok=True)
            removed += 1
        elif path.is_dir():
            try:
                path.rmdir()
            except OSError:
                pass
    try:
        root.rmdir()
    except OSError:
        pass
    return removed
