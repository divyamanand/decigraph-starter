"""All-or-nothing writes across several files.

Nothing touches disk until ``commit()``. If any step of the commit fails, every
file that was already changed is put back as it was, and the original error is
re-raised.

Two limits remain, because a plain filesystem has no multi-file transaction:

* If a file cannot be put back (for example another program has it locked),
  rollback carries on with the rest and the re-raised error lists those files
  in its ``unrestored`` attribute.
* A power cut in the middle of a commit can leave a partial state.
"""
from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path


def _temp_path(directory: Path) -> Path:
    fd, name = tempfile.mkstemp(prefix=".uow.", suffix=".tmp", dir=directory)
    os.close(fd)
    return Path(name)


def _remove_quietly(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


class UnitOfWork:
    def __init__(self, *, bulk: bool = False) -> None:
        # bulk: thousands of new files at once. One os.sync() at the end replaces an fsync per file.
        self._bulk = bulk
        self._writes: dict[Path, str] = {}
        self._deletes: list[Path] = []
        self._committed = False

    def write(self, path: Path, content: str) -> None:
        self._writes[Path(path)] = content

    def delete(self, path: Path) -> None:
        if Path(path) not in self._deletes:
            self._deletes.append(Path(path))

    def commit(self) -> None:
        if self._committed:
            raise RuntimeError("this unit of work has already been committed")
        self._committed = True
        for target in self._deletes:
            if not target.exists():
                raise FileNotFoundError(f"cannot delete missing file: {target}")

        staged: dict[Path, Path] = {}    # target -> temp file holding the new content
        backups: dict[Path, Path] = {}   # target -> copy of the original content
        applied: list[Path] = []         # targets that were actually replaced or removed
        try:
            for target, content in self._writes.items():
                target.parent.mkdir(parents=True, exist_ok=True)
                temp = _temp_path(target.parent)
                staged[target] = temp
                with open(temp, "w", encoding="utf-8", newline="\n") as handle:
                    handle.write(content)
                    handle.flush()
                    if not self._bulk:
                        os.fsync(handle.fileno())
            for target in [*self._writes, *self._deletes]:
                if target.exists() and target not in backups:
                    backup = _temp_path(target.parent)
                    backups[target] = backup
                    shutil.copy2(target, backup)
            # A target joins ``applied`` only after its change succeeded: a file whose
            # replace failed is still untouched and must not be "restored".
            for target, temp in staged.items():
                os.replace(temp, target)
                applied.append(target)
            for target in self._deletes:
                target.unlink()
                applied.append(target)
        except BaseException as error:
            # Best effort per file: one file that cannot be put back must not stop
            # the others from being put back. Restoring copies the backup instead of
            # renaming it, so it does not depend on the call that just failed.
            unrestored: list[Path] = []
            for target in reversed(applied):
                try:
                    if target in backups:
                        shutil.copy2(backups[target], target)
                    else:
                        target.unlink(missing_ok=True)
                except OSError:
                    unrestored.append(target)
            for leftover in [*staged.values(), *backups.values()]:
                _remove_quietly(leftover)
            error.unrestored = unrestored
            raise
        for backup in backups.values():
            _remove_quietly(backup)
        if self._bulk and hasattr(os, "sync"):
            os.sync()
        events = [target for target in self._writes if target.parent.name == "journal" and target.suffix == ".json"]
        if events:
            from decigraph import journal_witness
            journal_witness.record(events[0].parent.parent.parent, events)
