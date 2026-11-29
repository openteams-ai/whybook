"""A module that an agent asks for, written beside its notebook without following a link (routes.AgentFileHandler).

Jupyter's contents API follows links, and a link in the notebook's folder can
come from a cell of a sandboxed kernel or from a folder of someone else: the
contents API then writes the module outside the folder. Here each part of the
path is opened from the folder above it, and none may be a link.
"""

from __future__ import annotations

import contextlib
import errno
import os
import re
import stat
from typing import Any

from . import agent
from .guard import rules

# A part of the path as agentFilePath in src/model/agent.ts takes it: a Python name.
PART = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
DRIVE = re.compile(r"[A-Za-z]:")
EXTENSIONS = (".py", ".R")
# The view writes a first line before the agent's text: who wrote the file, for which notebook and when.
MAX_CHARS = agent.MAX_FILE_CHARS + 1_000
# The most of a file that is read back before it is replaced: a sparse file of gigabytes takes no room on a disk.
MAX_PREVIOUS_BYTES = 10_000_000
# A folder, and no link to one; supported() is false where a flag is missing.
FOLDER_FLAGS = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)


class AgentFileError(Exception):
    """A module that is not written, with the HTTP status that says why."""

    def __init__(self, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.status = status


def supported() -> bool:
    """Whether this system opens a file from a folder's descriptor without following a link."""
    return (
        hasattr(os, "O_NOFOLLOW")
        and hasattr(os, "O_DIRECTORY")
        and os.open in os.supports_dir_fd
        and os.mkdir in os.supports_dir_fd
    )


def parts_of(name: Any) -> list[str]:
    """The parts of a module's path from the notebook's folder, such as ["pkg", "tools.py"], or AgentFileError with 400."""
    if not isinstance(name, str) or not name:
        raise AgentFileError("the file needs a path", 400)
    if name.startswith("/") or DRIVE.match(name):
        raise AgentFileError("the path must start from the notebook's folder", 400)
    parts = name.split("/")
    if ".." in parts:
        raise AgentFileError("the path must stay inside the notebook's folder", 400)
    extension = next((ending for ending in EXTENSIONS if parts[-1].endswith(ending)), None)
    if extension is None:
        raise AgentFileError("only a Python or an R module, a name ending in .py or .R", 400)
    stem = parts[-1][: -len(extension)]
    if not all(PART.fullmatch(part) for part in [*parts[:-1], stem]):
        raise AgentFileError("each part of the path must be a Python name: letters, digits and _", 400)
    # A kernel that starts in the folder imports its modules first: pandas.py, json/__init__.py or sitecustomize.py would run in place of Python's.
    module = parts[-2] if stem == "__init__" and len(parts) > 1 else stem
    if extension == ".py" and rules.shadows(module):
        raise AgentFileError(f"{module} is the name of a module that Python runs or imports, and a kernel that starts in this folder would run this file in its place: choose another name", 400)
    return parts


def notebook_folder(root: str, notebook: Any) -> str:
    """The real path of the folder of a notebook, named as the contents API names it; AgentFileError when it leaves the server's real root."""
    if not isinstance(notebook, str) or not notebook.strip("/"):
        raise AgentFileError("the body needs the notebook's path", 400)
    base = os.path.realpath(root)
    folders = notebook.strip("/").split("/")[:-1]
    try:
        folder = os.path.realpath(os.path.join(base, *folders))
    except ValueError as error:
        # A NUL byte, which no file's name holds.
        raise AgentFileError("the notebook's path names no file", 400) from error
    if os.path.commonpath([base, folder]) != base:
        raise AgentFileError("the notebook's folder leaves the server's root", 403)
    return folder


def write(root: str, notebook: Any, name: Any, content: Any, replace: Any) -> str | None:
    """Write the module ``name`` beside the notebook, and give the text that the file held, or None for a new file.

    ``replace`` is false for a new module, which no file may have the name of,
    and true for one that the agent wrote before. AgentFileError says why a
    module is not written: 400 for a request that names no module, 403 for a
    notebook's folder outside the server's root, 409 for what the folder holds,
    such as a link on the path.
    """
    parts = parts_of(name)
    if not isinstance(content, str) or len(content) > MAX_CHARS:
        raise AgentFileError(f"the content must be text of at most {agent.MAX_FILE_CHARS} characters", 400)
    try:
        data = content.encode("utf-8")
    except UnicodeEncodeError as error:
        # JSON can hold a lone surrogate, such as \ud800, and UTF-8 cannot.
        raise AgentFileError("the content must be text", 400) from error
    if not isinstance(replace, bool):
        raise AgentFileError("replace must be true or false", 400)
    folder = notebook_folder(root, notebook)
    opened: list[int] = []
    try:
        opened.append(_open_folder(None, folder, "the notebook's folder"))
        for count, part in enumerate(parts[:-1], start=1):
            opened.append(_subfolder(opened[-1], part, "/".join(parts[:count])))
        if replace:
            return _replace(opened[-1], parts[-1], name, data)
        _create(opened[-1], parts[-1], data)
        return None
    except OSError as error:
        raise AgentFileError(f"the file could not be written: {error.strerror}") from error
    finally:
        for descriptor in opened:
            os.close(descriptor)


def _open_folder(parent: int | None, path: str, shown: str) -> int:
    """A folder opened without following a link, or AgentFileError when it is a link or no folder."""
    try:
        return os.open(path, FOLDER_FLAGS, dir_fd=parent)
    except OSError as error:
        if error.errno in (errno.ENOTDIR, errno.ELOOP):
            raise AgentFileError(f"{shown} is a link or not a folder") from error
        raise


def _subfolder(parent: int, part: str, shown: str) -> int:
    """The folder ``part`` of the folder ``parent``, opened without following a link, and made when it is missing."""
    try:
        return _open_folder(parent, part, shown)
    except FileNotFoundError:
        # Another program can make it meanwhile: the open below checks that folder as any other.
        with contextlib.suppress(FileExistsError):
            os.mkdir(part, dir_fd=parent)
    return _open_folder(parent, part, shown)


def _create(folder: int, file: str, data: bytes) -> None:
    try:
        # O_EXCL also refuses a link of this name, and makes no file where the link points.
        descriptor = os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o666, dir_fd=folder)
    except FileExistsError as error:
        raise AgentFileError("a file of this name exists, and the agent did not write it: choose another name") from error
    try:
        _write_all(descriptor, data)
    finally:
        os.close(descriptor)


def _replace(folder: int, file: str, name: str, data: bytes) -> str | None:
    """Write over the module ``file`` of ``folder``, and give the text that it held, or None when no file has its name."""
    try:
        # A FIFO of this name opens at once with O_NONBLOCK, and the test of its kind below refuses it.
        descriptor = os.open(file, os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    except FileNotFoundError:
        _create(folder, file, data)
        return None
    except OSError as error:
        if error.errno in (errno.ELOOP, errno.EISDIR, errno.ENXIO):
            raise AgentFileError(f"{name} is a link or not a regular file") from error
        raise
    try:
        found = os.fstat(descriptor)
        # A hard link gives the file a second name, which can be outside the notebook's folder.
        if not stat.S_ISREG(found.st_mode) or found.st_nlink > 1:
            raise AgentFileError(f"{name} is a link or not a regular file")
        previous = _text(descriptor, name)
        os.ftruncate(descriptor, 0)
        os.lseek(descriptor, 0, os.SEEK_SET)
        _write_all(descriptor, data)
    finally:
        os.close(descriptor)
    return previous


def _text(descriptor: int, name: str) -> str:
    """The text of an open file, read to its end."""
    data = bytearray()
    while chunk := os.read(descriptor, 65_536):
        data += chunk
        if len(data) > MAX_PREVIOUS_BYTES:
            raise AgentFileError(f"{name} holds more than {MAX_PREVIOUS_BYTES} bytes: choose another name")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise AgentFileError(f"{name} is not UTF-8 text: choose another name") from error


def _write_all(descriptor: int, data: bytes) -> None:
    view = memoryview(data)
    while view:
        view = view[os.write(descriptor, view) :]
