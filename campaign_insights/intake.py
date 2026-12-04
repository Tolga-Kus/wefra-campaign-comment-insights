"""Resolve the same CSV inputs from a monitored directory or a ZIP document."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
import stat
from zipfile import BadZipFile, ZipFile
from zlib import error as ZipDecodeError

from .ingest import TABLES, DataError, NUMBERED_DELIVERY, required_tables

CSV_FILES = tuple(f"{name}.csv" for name in TABLES)
LABELS = "labelled_sample.csv"
ZIP_BYTES = 64 * 1024 * 1024
ZIP_MEMBERS = 1000


class ArchiveInputError(DataError):
    """The input archive needs a correction before its contents can be used."""


@dataclass
class ArchiveInbox:
    deliveries: dict[str, list[tuple[str, dict[str, bytes]]]] = field(default_factory=dict)
    samples: list[tuple[str, bytes]] = field(default_factory=list)
    records: list[dict] = field(default_factory=list)


@dataclass(frozen=True)
class DeliveryInput:
    files: dict[str, bytes]
    source: str
    archived: bool = False
    delivery: str = ""

    @property
    def missing(self):
        needed = required_tables(self.delivery or self.source)
        return [f"{table}.csv" for table in needed if f"{table}.csv" not in self.files]


def archive_member(name, default_delivery):
    """Map a relevant member to a canonical slot, never to its supplied path."""
    relative = PurePosixPath(name.replace("\\", "/"))
    if relative.is_absolute() or ".." in relative.parts or not relative.parts:
        return None
    file_name = relative.name.casefold()
    if file_name == LABELS:
        return None, LABELS
    if file_name not in (*CSV_FILES, ".synthetic"):
        return None
    delivery = next((part.casefold() for part in reversed(relative.parts[:-1])
                     if NUMBERED_DELIVERY.fullmatch(part)), default_delivery)
    return (delivery, file_name) if delivery else None


def read_archive(path):
    """Read the selected CSVs with limits on both archive size and expanded bytes."""
    if path.stat().st_size > ZIP_BYTES:
        raise ArchiveInputError("Das ZIP darf höchstens 64 MiB groß sein.")
    stem = path.stem.casefold()
    default_delivery = stem if NUMBERED_DELIVERY.fullmatch(stem) else None
    selections = {}
    with ZipFile(path) as archive:
        members = archive.infolist()
        if len(members) > ZIP_MEMBERS:
            raise ArchiveInputError("Das ZIP enthält mehr als 1.000 Einträge.")
        for member in members:
            if member.is_dir() or "__MACOSX" in PurePosixPath(member.filename).parts:
                continue
            slot = archive_member(member.filename, default_delivery)
            if slot is None:
                continue
            if slot in selections:
                raise ArchiveInputError(f"Mehrere Dateien für {slot[0] or 'Referenz'} / {slot[1]}.")
            if stat.S_ISLNK(member.external_attr >> 16):
                raise ArchiveInputError("Eine benötigte CSV-Datei ist nur eine Verknüpfung.")
            if member.flag_bits & 1:
                raise ArchiveInputError("Die benötigten ZIP-Dateien sind passwortgeschützt.")
            selections[slot] = member
        if not selections:
            raise ArchiveInputError("Erwartet werden Ordner wie delivery_1 oder ein ZIP namens delivery_1.zip.")
        if sum(member.file_size for member in selections.values()) > ZIP_BYTES:
            raise ArchiveInputError("Die benötigten Dateien sind entpackt größer als 64 MiB.")
        deliveries = {}
        labels = None
        for (delivery, name), member in selections.items():
            contents = archive.read(member)
            if delivery is None:
                labels = contents
            else:
                deliveries.setdefault(delivery, {})[name] = contents
    return deliveries, labels


def archive_revision(path):
    """Detect replacements and in-progress copies without hashing an unchanged ZIP."""
    info = path.stat()
    return info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def inspect_archives(inbox, cache=None):
    """Collect relevant ZIP entries and retain parse results until the file changes."""
    cache = {} if cache is None else cache
    inbox = Path(inbox)
    candidates = sorted(inbox.iterdir()) if inbox.is_dir() else [inbox]
    paths = [path for path in candidates if path.is_file() and not path.is_symlink()
             and path.suffix.casefold() == ".zip" and not path.name.startswith(".")]
    for path in cache.keys() - set(paths):
        del cache[path]
    result = ArchiveInbox()
    for path in paths:
        try:
            revision = archive_revision(path)
            saved = cache.get(path)
            if saved is not None and saved[0] == revision:
                _, deliveries, labels, error = saved
            else:
                deliveries, labels, error = {}, None, None
                try:
                    deliveries, labels = read_archive(path)
                except ArchiveInputError as exc:
                    error = str(exc)
                except (BadZipFile, ZipDecodeError, RuntimeError, NotImplementedError, ValueError, EOFError):
                    error = "ZIP ist beschädigt, unvollständig oder verwendet ein nicht unterstütztes Format."
                if archive_revision(path) != revision:
                    result.records.append({"name": path.name, "status": "stabilising"})
                    continue
                cache[path] = revision, deliveries, labels, error
        except OSError:
            result.records.append({"name": path.name, "status": "stabilising"})
            continue
        if error is not None:
            result.records.append({"name": path.name, "status": "invalid", "message": error})
            continue
        result.records.append({"name": path.name, "status": "read",
                               "deliveries": sorted(deliveries), "labels": labels is not None})
        for name, files in deliveries.items():
            result.deliveries.setdefault(name, []).append((path.name, files))
        if labels is not None:
            result.samples.append((path.name, labels))
    return result


def compatible_copy(candidates, label):
    """Accept byte-identical copies and stop when sources disagree."""
    first = candidates[0][1]
    if any(value != first for _, value in candidates[1:]):
        sources = ", ".join(name for name, _ in candidates)
        raise ArchiveInputError(f"Unterschiedliche Dateien für {label} in {sources}.")
    return candidates[0]


def resolve_delivery(folder, archives):
    """Resolve one logical delivery and fail clearly if an archive disagrees."""
    packed = archives.deliveries.get(folder.name.casefold(), [])
    direct = folder.is_dir() and not folder.is_symlink()
    if not direct:
        if packed:
            name, files = compatible_copy(packed, folder.name)
            return DeliveryInput(files, name, archived=True, delivery=folder.name)
        return DeliveryInput({}, folder.name, delivery=folder.name)
    paths = [folder / name for name in (*CSV_FILES, ".synthetic")]
    files = {path.name: path.read_bytes() for path in paths if path.is_file() and not path.is_symlink()}
    if packed:
        compatible_copy([(folder.name, files), *packed], folder.name)
    return DeliveryInput(files, folder.name, delivery=folder.name)


def reference_input(inbox, archives):
    """Read the optional reference from the same directory and archive sources."""
    file = Path(inbox) / LABELS
    candidates = list(archives.samples)
    if file.is_file() and not file.is_symlink():
        candidates.insert(0, (file.name, file.read_bytes()))
    if candidates:
        return compatible_copy(candidates, LABELS)[1]
    return None
