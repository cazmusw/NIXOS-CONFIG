"""Bounded JSON and descriptor-relative, unprivileged user-project storage (Linux)."""
import contextlib
import ctypes
import decimal
import errno
import fcntl
import hashlib
import json
import os
from pathlib import Path
import secrets
import stat
import native_storage


class ModelError(ValueError):
    """Display to the user. Nothing has been activated."""


class ConflictError(ModelError):
    def __init__(self, paths, message="Сторонние изменения: требуется сравнение"):
        self.paths = tuple(paths)
        super().__init__(message + ": " + ", ".join(".".join(p) or "/" for p in self.paths))


MAX_BYTES = 8 * 1024 * 1024
FILE = "package-sources.json"
_INSTALLED = Path("/etc/nixos")
_MISSING = object()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def decode(raw, limit=MAX_BYTES):
    if not isinstance(raw, bytes) or len(raw) > limit:
        raise ModelError("Неверный тип или превышен лимит размера JSON")
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ModelError("Повторяющийся ключ JSON: " + key)
            result[key] = value
        return result

    def fail(_):
        raise ModelError("Число JSON должно быть конечным")

    try:
        # Keep *unknown* numeric data precise across unrelated edits.
        result = json.loads(raw.decode("utf-8"), object_pairs_hook=pairs,
                            parse_float=decimal.Decimal, parse_constant=fail)
        if not isinstance(result, dict):
            raise ModelError("В корне JSON нужен объект")
        return result
    except json.JSONDecodeError as exc:
        raise ModelError(f"Ошибка JSON: строка {exc.lineno}, столбец {exc.colno}: {exc.msg}") from exc
    except (UnicodeError, RecursionError, decimal.InvalidOperation, ValueError) as exc:
        if isinstance(exc, ModelError):
            raise
        raise ModelError(f"Недопустимый JSON: {exc}") from exc


def encode(value, depth=0):
    """Deterministic, readable UTF-8. Decimal values never round-trip through float."""
    if depth > 200:
        raise ModelError("Слишком глубокая вложенность JSON")
    if isinstance(value, (list, dict)):
        op, cl = ("{","}") if isinstance(value, dict) else ("[","]")
        lines = ([json.dumps(k, ensure_ascii=False) + ": " + encode(v, depth+1) for k,v in value.items()]
                 if isinstance(value, dict) else [encode(v,depth+1) for v in value])
        if not lines:
            return op+cl
        space = "  " * (depth+1)
        return op + "\n" + space + (",\n"+space).join(lines) + "\n" + "  "*depth + cl
    if isinstance(value, decimal.Decimal):
        return str(value)
    try:
        return json.dumps(value, ensure_ascii=False, allow_nan=False)
    except (ValueError,TypeError) as exc:
        raise ModelError("Неподдерживаемое значение JSON") from exc


def as_bytes(value):
    try:
        result = (encode(value)+"\n").encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ModelError("Непарный суррогат Unicode в JSON") from exc
    if len(result) > MAX_BYTES:
        raise ModelError("Превышен лимит размера документа")
    return result


DIR = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY | os.O_CLOEXEC


@contextlib.contextmanager
def directory_path(path):
    """Do not resolve directory symlinks, including ancestors of the chosen working copy."""
    parts=Path(path).absolute().parts
    if not parts or parts[0]!="/" or ".." in parts:
        raise ModelError("Нужен абсолютный путь к рабочей копии без переходов ..")
    fd=None
    try:
        if native_storage.enabled():
            fd=native_storage.open_directory(Path(path).absolute())
        else:
            fd=os.open("/", DIR)
            for part in parts[1:]:
                next_fd=os.open(part, DIR, dir_fd=fd)
                os.close(fd)
                fd=next_fd
        yield fd
    except OSError as exc:
        raise ModelError(f"Рабочая копия недоступна: {exc.strerror}") from exc
    finally:
        if fd is not None: os.close(fd)


def directory(root):
    return directory_path(Path(root)/"settings")


def read_relative(root,relative):
    rel=Path(relative)
    if rel.is_absolute() or ".." in rel.parts or not rel.name:
        raise ModelError("Неверный путь в проверенном списке файлов")
    with directory_path(Path(root)/rel.parent) as fd:
        return read_at(fd,rel.name)[0]


def stat_signature(s):
    return (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)


def read_at(fd, name=FILE):
    f = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=fd)
    with os.fdopen(f, "rb") as stream:
        st = os.fstat(f)
        if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_BYTES:
            raise ModelError("Нужен обычный файл JSON допустимого размера")
        if native_storage.enabled():
            try:
                raw=native_storage.read_regular(f,st.st_size,MAX_BYTES)
            except OSError as exc:
                if exc.errno in (errno.ESTALE,errno.EFBIG):
                    raise ConflictError([()], "Файл изменился во время чтения") from exc
                raise
        else:
            raw=stream.read(MAX_BYTES+1)
        if len(raw) > MAX_BYTES or stat_signature(st) != stat_signature(os.fstat(f)):
            raise ConflictError([()], "Файл изменился во время чтения")
        return raw, st


def read(root):
    with directory(root) as fd:
        return read_at(fd)[0]


def exchange(fd, a, b):
    # Atomic exchange leaves the exact displaced inode accessible for validation
    # (a pre-rename stat alone could silently clobber a concurrent external save).
    fn = getattr(ctypes.CDLL(None,use_errno=True),"renameat2",None)
    if fn is None:
        raise ModelError("Файловая система не поддерживает безопасную атомарную замену")
    if fn(fd,os.fsencode(a),fd,os.fsencode(b),2):
        no = ctypes.get_errno()
        raise OSError(no, os.strerror(no))


def replace_at(fd, expected, content):
    old, initially = read_at(fd)
    if old != expected:
        raise ConflictError([()])
    if initially.st_nlink != 1 or initially.st_uid != os.geteuid():
        raise ModelError("Файл принадлежит другому пользователю или имеет другие жёсткие ссылки")
    name = ".mosaic-save-" + secrets.token_hex(12)
    native=native_storage.enabled()
    out = os.open(name, os.O_CREAT | os.O_EXCL | (os.O_RDWR if native else os.O_WRONLY) | os.O_CLOEXEC,
                  0o600, dir_fd=fd)
    cleanup = True
    try:
        with os.fdopen(out, "wb") as stream:
            if native:
                old_fd=os.open(FILE,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,dir_fd=fd)
                try:
                    if stat_signature(os.fstat(old_fd))!=stat_signature(initially):
                        raise ConflictError([()])
                    try:
                        native_storage.stage_manifest(old_fd,out,content)
                    except OSError as exc:
                        if exc.errno==errno.ESTALE:
                            raise ConflictError([()]) from exc
                        raise
                finally:
                    os.close(old_fd)
            else:
                stream.write(content)
                stream.flush()
                if os.fstat(out).st_gid != initially.st_gid:
                    os.fchown(out, -1, initially.st_gid)
                os.fchmod(out, stat.S_IMODE(initially.st_mode))
                old_fd = os.open(FILE, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
                try:
                    for attr in os.listxattr(old_fd):
                        val = os.getxattr(old_fd, attr)
                        os.setxattr(out, attr, val)
                finally:
                    os.close(old_fd)
                os.fsync(out)
            staged = os.fstat(out)
        cur, st = read_at(fd)
        if cur != expected or stat_signature(st) != stat_signature(initially):
            raise ConflictError([()])
        exchange(fd, name, FILE)
        # Keep both versions on any unanticipated filesystem/read error.
        cleanup = False
        try:
            displaced, ds = read_at(fd,name)
            previous = (ds.st_dev, ds.st_ino, ds.st_mode, ds.st_uid, ds.st_gid, ds.st_mtime_ns)
            expected_stat = (initially.st_dev, initially.st_ino, initially.st_mode,
                             initially.st_uid, initially.st_gid, initially.st_mtime_ns)
            if displaced != expected or previous != expected_stat:
                raise ConflictError([()])
        except (OSError,ModelError) as original:
            # Even a symlink/non-regular replacement is someone else's namespace
            # entry. Never read through it. Exchange it back if ours is still there.
            try:
                published, current = read_at(fd)
                if (current.st_dev,current.st_ino)==(staged.st_dev,staged.st_ino) and published==content:
                    exchange(fd,name,FILE)
                    restored, after = read_at(fd,name)
                    cleanup = ((after.st_dev,after.st_ino)==(staged.st_dev,staged.st_ino)
                               and restored==content)
                    os.fsync(fd)
            except (OSError,ModelError):
                cleanup=False
            suffix="" if cleanup else f"; проверьте обе версии в settings, резервное имя {name}"
            raise ConflictError([()],"Не удалось подтвердить замену; требуется сравнение"+suffix) from original
        cleanup = True
        os.fsync(fd)
    finally:
        if cleanup:
            os.unlink(name, dir_fd=fd)


def _forbid_installed(root, project_fd, settings_fd):
    # Saving a user working copy is not system publication, even if an unusual
    # installation grants the user write permissions to /etc/nixos. Detect the
    # installed name, canonical target and same-inode aliases (e.g. bind mounts).
    try:
        candidate=Path(root).absolute()
        installed_real=_INSTALLED.resolve()
        if candidate.is_relative_to(_INSTALLED) or candidate.is_relative_to(installed_real):
            raise ModelError("Активная конфигурация /etc/nixos доступна только для просмотра; выберите отдельную рабочую копию")
        for path,fd in ((_INSTALLED,project_fd),(_INSTALLED/"settings",settings_fd)):
            try:
                installed_stat=path.stat()
            except FileNotFoundError:
                continue
            if os.path.samestat(installed_stat,os.fstat(fd)):
                raise ModelError("Выбран путь к активной конфигурации /etc/nixos; выберите отдельную рабочую копию")
    except (OSError,RuntimeError) as exc:
        # A non-ENOENT error would leave the installed identity unverified.
        raise ModelError("Не удалось отличить рабочую копию от активной конфигурации; запись остановлена") from exc


@contextlib.contextmanager
def locked_directory(root):
    # Same lock identity and order as Transaction.prepare. No waiting on the
    # GTK main thread, no lock file to create or remove, no root→settings inversion.
    def take(fd):
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ModelError("Проект уже участвует в другой операции") from exc

    with directory_path(root) as project:
        take(project)
        try:
            fd = os.open("settings", DIR, dir_fd=project)
            try:
                take(fd)
                _forbid_installed(root, project, fd)
                yield fd
            finally:
                os.close(fd)
        except OSError as exc:
            raise ModelError(f"Рабочая копия недоступна: {exc.strerror}") from exc
