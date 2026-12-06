"""Safe file browsing, chunked upload with SHA-256 verification, and streaming downloads."""

from __future__ import annotations

import hashlib
import os
import shutil
import string
import tempfile
import zipfile
from pathlib import Path
from typing import Any


class FileManager:
    """Handles safe drive/folder navigation and file transfers within optional root bounds."""

    def __init__(self, file_root: Path | None = None, staging_dir: Path | None = None) -> None:
        self.file_root = file_root.resolve() if file_root else None
        self.staging_dir = (staging_dir or Path(tempfile.gettempdir()) / "PocketDeskUploads").resolve()
        self.staging_dir.mkdir(parents=True, exist_ok=True)

    def resolve_safe(self, raw_path: str) -> Path:
        if not raw_path or not raw_path.strip():
            if self.file_root:
                return self.file_root
            return Path.home()

        candidate = Path(raw_path).expanduser().resolve()
        if self.file_root is not None:
            try:
                candidate.relative_to(self.file_root)
            except ValueError as exc:
                raise PermissionError("Path is outside the configured POCKETDESK_FILE_ROOT.") from exc
        return candidate

    def list_roots(self) -> list[dict[str, Any]]:
        if self.file_root is not None:
            return [{"name": str(self.file_root), "path": str(self.file_root), "type": "root"}]

        roots: list[dict[str, Any]] = []
        if os.name == "nt":
            for letter in string.ascii_uppercase:
                drive = Path(f"{letter}:\\")
                if drive.exists():
                    try:
                        usage = shutil.disk_usage(drive)
                        roots.append(
                            {
                                "name": f"{letter}:\\",
                                "path": str(drive),
                                "type": "drive",
                                "total": usage.total,
                                "free": usage.free,
                            }
                        )
                    except OSError:
                        roots.append({"name": f"{letter}:\\", "path": str(drive), "type": "drive"})
        else:
            roots.append({"name": "/", "path": "/", "type": "drive"})

        for label, special in [("Home", Path.home()), ("Desktop", Path.home() / "Desktop"), ("Downloads", Path.home() / "Downloads")]:
            if special.exists():
                roots.append({"name": label, "path": str(special), "type": "shortcut"})
        return roots

    def list_dir(self, raw_path: str) -> dict[str, Any]:
        target = self.resolve_safe(raw_path)
        if not target.exists():
            raise FileNotFoundError("Directory does not exist.")
        if not target.is_dir():
            raise NotADirectoryError("Target is not a directory.")

        entries: list[dict[str, Any]] = []
        with os.scandir(target) as it:
            for entry in it:
                try:
                    stat_res = entry.stat(follow_symlinks=False)
                    is_dir = entry.is_dir(follow_symlinks=False)
                    entries.append(
                        {
                            "name": entry.name,
                            "path": str(Path(entry.path)),
                            "is_dir": is_dir,
                            "size": 0 if is_dir else stat_res.st_size,
                            "mtime": int(stat_res.st_mtime),
                        }
                    )
                except OSError:
                    continue

        entries.sort(key=lambda item: (not item["is_dir"], item["name"].lower()))
        parent = str(target.parent) if target.parent != target else None
        if parent and self.file_root is not None:
            try:
                Path(parent).relative_to(self.file_root)
            except ValueError:
                parent = None

        return {"path": str(target), "parent": parent, "entries": entries}

    def save_chunk(
        self,
        upload_id: str,
        chunk_index: int,
        data: bytes,
    ) -> int:
        if not upload_id.isalnum() or len(upload_id) > 64:
            raise ValueError("Invalid upload_id.")
        part_file = self.staging_dir / f"{upload_id}.part"
        mode = "r+b" if part_file.exists() and chunk_index > 0 else "wb"
        if mode == "wb" and chunk_index > 0:
            raise FileNotFoundError("Upload session missing initial chunk.")
        with part_file.open(mode) as fh:
            if chunk_index > 0:
                fh.seek(0, os.SEEK_END)
            fh.write(data)
            return fh.tell()

    def finalize_upload(
        self,
        upload_id: str,
        dest_dir: str,
        filename: str,
        expected_sha256: str | None = None,
    ) -> dict[str, Any]:
        if not upload_id.isalnum() or len(upload_id) > 64:
            raise ValueError("Invalid upload_id.")
        safe_name = Path(filename).name
        if not safe_name or safe_name in {".", ".."}:
            raise ValueError("Invalid filename.")

        target_dir = self.resolve_safe(dest_dir)
        if not target_dir.is_dir():
            raise NotADirectoryError("Destination directory does not exist.")

        part_file = self.staging_dir / f"{upload_id}.part"
        if not part_file.exists():
            raise FileNotFoundError("Upload staging file not found.")

        sha256 = hashlib.sha256()
        size = 0
        with part_file.open("rb") as fh:
            while block := fh.read(1024 * 1024):
                sha256.update(block)
                size += len(block)

        digest = sha256.hexdigest()
        if expected_sha256 and digest.lower() != expected_sha256.strip().lower():
            part_file.unlink(missing_ok=True)
            raise ValueError("SHA-256 verification failed for uploaded file.")

        dest_path = (target_dir / safe_name).resolve()
        if self.file_root is not None:
            dest_path.relative_to(self.file_root)

        shutil.move(str(part_file), str(dest_path))
        return {"path": str(dest_path), "size": size, "sha256": digest}

    def create_zip_temp(self, raw_path: str) -> Path:
        source = self.resolve_safe(raw_path)
        if not source.exists():
            raise FileNotFoundError("Path not found.")
        tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".zip", dir=self.staging_dir)
        tmp.close()
        zip_path = Path(tmp.name)
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            if source.is_file():
                zf.write(source, arcname=source.name)
            else:
                for root, _, files in os.walk(source):
                    for fname in files:
                        fpath = Path(root) / fname
                        try:
                            zf.write(fpath, arcname=str(fpath.relative_to(source.parent)))
                        except OSError:
                            continue
        return zip_path

    def delete_path(self, raw_path: str) -> None:
        target = self.resolve_safe(raw_path)
        if not target.exists():
            raise FileNotFoundError("Path not found.")
        if target == target.anchor or (self.file_root and target == self.file_root):
            raise PermissionError("Refusing to delete root directory.")
        if target.is_dir():
            shutil.rmtree(target)
        else:
            target.unlink()

    def mkdir(self, parent_path: str, folder_name: str) -> Path:
        safe_name = Path(folder_name).name
        if not safe_name or safe_name in {".", ".."}:
            raise ValueError("Invalid folder name.")
        parent = self.resolve_safe(parent_path)
        new_dir = (parent / safe_name).resolve()
        new_dir.mkdir(parents=True, exist_ok=True)
        return new_dir
