"""Automatic snapshot backup and rollback helpers for FreeCAD (.FCStd) files."""

from __future__ import annotations

import hashlib
import shutil
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


@dataclass(frozen=True)
class BackupRecord:
    """Metadata describing a single .FCStd backup snapshot."""

    backup_path: Path
    source_name: str
    timestamp: str
    size_bytes: int
    sha256: str


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _default_backup_dir(model_path: Path) -> Path:
    return model_path.parent / ".backups"


def backup_fcstd(
    model_path: str | Path,
    backup_dir: str | Path | None = None,
    tag: str | None = None,
) -> BackupRecord:
    """Create a timestamped backup copy of a .FCStd file before modifying it."""
    src = Path(model_path).expanduser().resolve()
    if not src.exists():
        raise FileNotFoundError(f"Model file does not exist: {src}")
    if not src.is_file():
        raise ValueError(f"Expected a file path, got: {src}")

    target_dir = Path(backup_dir).expanduser().resolve() if backup_dir else _default_backup_dir(src)
    target_dir.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    safe_tag = ""
    if tag:
        cleaned = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in tag.strip())
        if cleaned:
            safe_tag = f"_{cleaned}"

    backup_name = f"{src.stem}__{timestamp}{safe_tag}{src.suffix}"
    dst = target_dir / backup_name
    shutil.copy2(src, dst)

    return BackupRecord(
        backup_path=dst,
        source_name=src.name,
        timestamp=timestamp,
        size_bytes=dst.stat().st_size,
        sha256=_sha256_file(dst),
    )


def list_backups(
    model_path: str | Path,
    backup_dir: str | Path | None = None,
) -> list[BackupRecord]:
    """List available snapshots for a .FCStd model, newest first."""
    src = Path(model_path).expanduser().resolve()
    target_dir = Path(backup_dir).expanduser().resolve() if backup_dir else _default_backup_dir(src)
    if not target_dir.exists():
        return []

    prefix = f"{src.stem}__"
    records: list[BackupRecord] = []
    for candidate in sorted(target_dir.iterdir(), key=lambda p: p.name, reverse=True):
        if not candidate.is_file():
            continue
        if not candidate.name.startswith(prefix) or candidate.suffix != src.suffix:
            continue
        remainder = candidate.stem[len(prefix) :]
        timestamp = remainder.split("_", 1)[0]
        records.append(
            BackupRecord(
                backup_path=candidate,
                source_name=src.name,
                timestamp=timestamp,
                size_bytes=candidate.stat().st_size,
                sha256=_sha256_file(candidate),
            )
        )
    return records


def restore_fcstd(
    model_path: str | Path,
    backup_path: str | Path | None = None,
    backup_dir: str | Path | None = None,
    create_safety_snapshot: bool = True,
) -> Path:
    """Restore a .FCStd file from a specific backup or the latest snapshot."""
    dst = Path(model_path).expanduser().resolve()

    if backup_path is not None:
        chosen = Path(backup_path).expanduser().resolve()
        if not chosen.exists():
            raise FileNotFoundError(f"Backup snapshot not found: {chosen}")
    else:
        snapshots = list_backups(dst, backup_dir=backup_dir)
        if not snapshots:
            raise FileNotFoundError(f"No backups found for {dst}")
        chosen = snapshots[0].backup_path

    if create_safety_snapshot and dst.exists():
        backup_fcstd(dst, backup_dir=backup_dir, tag="pre_restore")

    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(chosen, dst)
    return chosen


def prune_backups(
    model_path: str | Path,
    keep: int = 10,
    backup_dir: str | Path | None = None,
) -> list[Path]:
    """Delete older snapshots beyond the most recent `keep` backups."""
    if keep < 1:
        raise ValueError("keep must be >= 1")
    snapshots = list_backups(model_path, backup_dir=backup_dir)
    removed: list[Path] = []
    for record in snapshots[keep:]:
        record.backup_path.unlink(missing_ok=True)
        removed.append(record.backup_path)
    return removed
