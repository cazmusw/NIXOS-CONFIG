"""Nonprivileged Mosaic preflight. There is deliberately no subprocess route to activation.

Each transaction owns a directory flock, a private candidate, and (after build) an
indirect GC root for that exact result. Neither opening nor closing writes the project.
"""
from __future__ import annotations

import collections
import contextlib
import errno
import native_storage
import dataclasses
import datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import selectors
import shutil
import signal
import stat
import subprocess
import tempfile
import threading
import time

_INSTALLED = Path("/etc/nixos")
_MANIFEST = "settings/package-sources.json"
_PROFILE = "hosts/nixos/hardware-configuration.nix"
_OPTIONAL_PROFILE = "settings/easyeffects-local.nix"
_TOP = "path:.#nixosConfigurations.nixos.config.system.build.toplevel"
_MAX_FILES, _MAX_BYTES = 50_000, 512 * 1024**2
_SKIP = {".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".direnv"}
_DFLAGS = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_RDONLY
_FFLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
_HASH = re.compile(r"[a-f0-9]{64}\Z")
_STORE = re.compile(r"/nix/store/[0123456789abcdfghijklmnpqrsvwxyz]{32}-[A-Za-z0-9+._?=-]+\Z")
_STAGES = {"prepared", "checked", "built", "cancelled", "check-failed", "build-failed", "changed",
           "activation-blocked", "recovery-blocked"}


# Loaded from the installed editor, never from the project being evaluated.
_INPUTS = frozenset(json.loads((Path(__file__).parent / "resources/transaction-inputs.json").read_text()))
_INPUT_DIRS = frozenset(str(p) for name in _INPUTS for p in Path(name).parents if str(p) != ".")


def _audit_only(rel):
    return (rel in {".gitignore", ".github", ".github/workflows", ".github/workflows/mosaic-apps-package.yml",
                    "README.ru.md", "VERIFICATION.txt", "install.sh", "restart-mosaic.sh",
                    "modules/applications/windows/README.md", "tests", "docs"}
            or rel.startswith(("tests/", "docs/")))


class TransactionError(Exception):
    """Short, displayable diagnosis; never contains raw command output or environment."""


def _reject(message):
    raise TransactionError(message)


def _json(raw):
    def pairs(items):
        result = {}
        for k, v in items:
            if k in result:
                _reject("Повторяющийся ключ в JSON.")
            result[k] = v
        return result
    try:
        if len(raw) > 8 * 1024**2:
            _reject("Документ JSON слишком большой для предварительной проверки.")
        doc = json.loads(raw.decode("utf-8"), object_pairs_hook=pairs, parse_constant=lambda _: _reject("Недопустимое число JSON."))
    except json.JSONDecodeError as e:
        raise TransactionError(f"Ошибка JSON: строка {e.lineno}, столбец {e.colno}.") from None
    except (ValueError, RecursionError, UnicodeError):
        raise TransactionError("Документ не является корректным JSON UTF-8.") from None
    if not isinstance(doc, dict):
        _reject("В корне документа JSON нужен объект.")
    return doc


def _hash(data):
    return hashlib.sha256(data).hexdigest()


def _open_dir(path):
    path = Path(path).absolute()
    if ".." in path.parts:
        _reject("Путь к проекту не должен содержать '..'.")
    if native_storage.enabled():
        return native_storage.open_directory(path)
    fd = os.open("/", _DFLAGS)
    try:
        for name in path.parts[1:]:
            nextfd = os.open(name, _DFLAGS, dir_fd=fd)
            os.close(fd)
            fd = nextfd
        return fd
    except BaseException:
        os.close(fd)
        raise


def _protected_profile(root, included):
    """All profile component *and parent* identities are fixed, root-owned, nonwritable."""
    try:
        paths = {Path("/")}
        for name in included:
            path = root / name
            paths.add(path)
            paths.update(path.parents)
        return all(not stat.S_ISLNK(s.st_mode) and s.st_uid == 0 and not s.st_mode & 0o022
                   for p in paths for s in [p.lstat()])
    except OSError:
        return False


@dataclasses.dataclass(frozen=True)
class _Entry:
    mode: int
    digest: str  # directories use ""


def _stamp(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _capture(root, dest=None, *, installed=False):
    """Read through directory fds, including untracked files. Refuse links/devices/races."""
    result = {}
    consumed = 0

    def crawl(fd, prefix):
        nonlocal consumed
        before_dir = os.fstat(fd)
        if prefix.count("/") > 80:
            _reject("Слишком глубокое дерево проекта.")
        for name in sorted(os.listdir(fd)):
            if name in _SKIP:
                continue
            if any(not c.isprintable() for c in name):
                _reject("Управляющий символ в имени файла.")
            rel = f"{prefix}/{name}" if prefix else name
            s = os.stat(name, dir_fd=fd, follow_symlinks=False)
            if not prefix and stat.S_ISLNK(s.st_mode) and re.fullmatch(r"result(?:-[0-9]+)?",name):
                continue
            export = rel in _INPUTS or rel in _INPUT_DIRS
            if not export and not _audit_only(rel):
                if not installed:
                    _reject("Неизвестный вход Nix: "+rel+". Он не скопирован. Нужен проверенный список входов.")
                # Inventory unexpected installed objects without opening them or reading private bytes.
                result[rel] = _Entry(stat.S_IMODE(s.st_mode), "non-input:" + repr(_stamp(s)))
                continue
            if len(result) >= _MAX_FILES:
                _reject("Слишком много файлов для безопасного снимка.")
            if stat.S_ISDIR(s.st_mode):
                sub = os.open(name, _DFLAGS, dir_fd=fd)
                try:
                    if _stamp(os.fstat(sub)) != _stamp(s):
                        _reject("Каталог изменился во время чтения.")
                    result[rel] = _Entry(stat.S_IMODE(s.st_mode),"")
                    if dest is not None and export:
                        (dest / rel).mkdir(mode=0o700)
                    crawl(sub, rel)
                    if dest is not None and export:
                        (dest / rel).chmod(s.st_mode & 0o777)
                finally:
                    os.close(sub)
            elif stat.S_ISREG(s.st_mode):
                if export and s.st_nlink!=1:
                    _reject("Жёсткая ссылка не является отдельным входом Nix: "+rel)
                with os.fdopen(os.open(name, _FFLAGS, dir_fd=fd),"rb") as src:
                    if _stamp(os.fstat(src.fileno())) != _stamp(s):
                        _reject("Файл изменился во время чтения.")
                    # A copy is private until it has been completely verified,
                    # then the original source mode is restored inside the private tree.
                    sink = os.fdopen(os.open(dest/rel,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_CLOEXEC,0o600),"wb") if dest is not None and export else None
                    try:
                        if native_storage.enabled():
                            try:
                                count,hex_digest=native_storage.hash_copy(src.fileno(),sink.fileno() if sink is not None else None,
                                                                          _MAX_BYTES-consumed)
                            except OSError as exc:
                                if exc.errno==errno.EFBIG:
                                    _reject("Снимок проекта превышает допустимый размер.")
                                if exc.errno==errno.ESTALE:
                                    _reject("Файл изменился во время чтения.")
                                raise
                            consumed+=count
                        else:
                            sha=hashlib.sha256()
                            while block := src.read(65536):
                                consumed += len(block)
                                if consumed > _MAX_BYTES:
                                    _reject("Снимок проекта превышает допустимый размер.")
                                sha.update(block)
                                if sink is not None:
                                    sink.write(block)
                            hex_digest=sha.hexdigest()
                    finally:
                        if sink is not None:
                            sink.close()
                    if _stamp(os.fstat(src.fileno())) != _stamp(s):
                        _reject("Файл изменился во время чтения.")
                if dest is not None and export:
                    (dest / rel).chmod(s.st_mode & 0o777)
                result[rel] = _Entry(stat.S_IMODE(s.st_mode),hex_digest)
            else:
                _reject("Снимок содержит ссылку или специальный файл. Применение запрещено.")
        if _stamp(os.fstat(fd)) != _stamp(before_dir):
            _reject("Каталог изменился во время копирования.")

    fd = _open_dir(root)
    try:
        crawl(fd, "")
    finally:
        os.close(fd)
    return result


def verify_lock_sources(root):
    """Only supported public remote pins, never local/relative/file:// flake inputs."""
    lock=_json((Path(root)/"flake.lock").read_bytes())
    nodes=lock.get("nodes")
    if not isinstance(nodes,dict) or lock.get("version")!=7:
        _reject("Неподдерживаемая структура flake.lock.")
    for key,node in nodes.items():
        if not isinstance(node,dict):
            _reject("Повреждён узел flake.lock.")
        if key==lock.get("root","root") and "locked" not in node:
            continue
        for field in ("locked","original"):
            item=node.get(field)
            if (not isinstance(item,dict) or item.get("type")!="github" or
                    set(item)-{"type","owner","repo","ref","rev","lastModified","narHash","revCount"} or
                    not all(isinstance(item.get(k),str) and re.fullmatch(r"[a-zA-Z0-9._-]+",item[k])
                            and item[k] not in {".",".."} for k in ("owner","repo"))):
                _reject("Этот источник flake не проверен: для локальных путей и нестандартных входов нужен отдельный обзор.")
            if field=="locked" and (not re.fullmatch(r"[0-9a-f]{40}",str(item.get("rev",""))) or
                    not re.fullmatch(r"sha256-[a-zA-Z0-9+/]{43}=",str(item.get("narHash","")))):
                _reject("Источник flake не закреплён полной ревизией и narHash.")


def _fingerprint(entries):
    return _hash(json.dumps([(p,e.mode,e.digest) for p,e in sorted(entries.items())],
                            ensure_ascii=True,separators=(",",":")).encode())


def _diff(a,b):
    return tuple(sorted(k for k in a.keys()|b.keys() if a.get(k) != b.get(k)))


def _read_installed():
    try:
        return _capture(_INSTALLED,installed=True)
    except FileNotFoundError:
        # ENOENT during a walk is a race, not a missing initial configuration.
        if _INSTALLED.exists():
            _reject("Файлы установленной конфигурации изменились во время чтения.")
        return None


def _state_path(root):
    key = _hash(os.fsencode(str(Path(root).absolute())))
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home()/".local/state") / "mosaic-updater" / "transactions" / key


def _outside(project, path):
    return path != project and project not in path.parents


def _safe_temp(root):
    base = Path(tempfile.gettempdir()).resolve()
    if not _outside(root, base) or not _outside(_INSTALLED, base):
        _reject("Временная копия не может находиться внутри конфигурации.")
    return base


@contextlib.contextmanager
def source_snapshot(root):
    """Known Nix sources only. All other real inputs require classification before export."""
    root=Path(root).absolute()
    if os.geteuid()==0:
        _reject("Подготовка проекта не запускается от root.")
    try:
        with tempfile.TemporaryDirectory(prefix="mosaic-source-",dir=_safe_temp(root)) as name:
            clean=Path(name)
            old=_capture(root,clean)
            if old!=_capture(root):
                _reject("Входы проекта изменились во время копирования.")
            verify_lock_sources(clean)
            yield clean
    except OSError as exc:
        raise TransactionError("Не удалось прочитать безопасную копию проекта: "+type(exc).__name__+".") from None


def history(root):
    """Only records created in our small, closed schema; ignore damaged history lines."""
    records = collections.deque(maxlen=200)
    try:
        fd = os.open(_state_path(root)/"events.jsonl", _FFLAGS)
        with os.fdopen(fd,"rb") as f:
            s = os.fstat(f.fileno())
            if not stat.S_ISREG(s.st_mode) or s.st_uid != os.getuid() or s.st_mode & 0o077:
                return ()
            if s.st_size>65536:
                f.seek(-65536,2)
                f.readline()
            for line in f:
                try:
                    obj=json.loads(line)
                    if (isinstance(obj,dict) and set(obj)=={"time","stage","plan_id"} and
                        isinstance(obj["plan_id"],str) and _HASH.fullmatch(obj["plan_id"]) and
                        obj["stage"] in _STAGES and isinstance(obj["time"],str) and
                        re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:]{8}\+00:00",obj["time"])):
                        records.append(obj)
                except (TypeError,ValueError,UnicodeError):
                    continue
    except OSError:
        return ()
    return tuple(reversed(records))


def _event(root, plan_id, stage):
    if stage not in _STAGES:
        raise ValueError("invalid transaction event")
    path=_state_path(root)
    if not path.is_absolute() or not _outside(root,path.resolve()) or not _outside(_INSTALLED,path.resolve()):
        return
    # A history I/O failure must not discard a build or change any other file.
    try:
        path.mkdir(mode=0o700,parents=True,exist_ok=True)
        dfd=_open_dir(path)
        try:
            s=os.fstat(dfd)
            if s.st_uid!=os.getuid() or s.st_mode & 0o077:
                return
            fd=os.open("events.jsonl",os.O_APPEND|os.O_WRONLY|os.O_CREAT|os.O_CLOEXEC|os.O_NOFOLLOW|os.O_NONBLOCK,0o600,dir_fd=dfd)
            try:
                s=os.fstat(fd)
                if s.st_uid!=os.getuid() or s.st_nlink!=1 or not stat.S_ISREG(s.st_mode) or s.st_mode & 0o077:
                    return
                row={"time":datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
                     "plan_id":plan_id,"stage":stage}
                os.write(fd,json.dumps(row,separators=(",",":")).encode()+b"\n")
            finally:
                os.close(fd)
        finally:
            os.close(dfd)
    except OSError:
        pass


def _staged_updates(tree,original,proposals):
    """Apply only explicit backend data proposals to this disposable, private copy."""
    documents={}
    for proposal in proposals:
        if not isinstance(proposal,dict) or set(proposal)!={"file","path","before","after","baseline_sha256"}:
            _reject("Неверная структура предложения обновления.")
        name=proposal["file"]
        if not isinstance(name,str) or name not in ("flake.lock","versions/updates.json"):
            _reject("Изменения этого файла не поддерживаются.")
        if name not in original or original[name].digest!=proposal["baseline_sha256"]:
            _reject("Исходный файл обновления изменился.")
        parts=proposal["path"]
        if not isinstance(parts,list) or len(parts)>32 or not all(isinstance(k,str) and k for k in parts):
            _reject("Путь поля обновления недопустим.")
        if name not in documents:
            documents[name]=_json((tree/name).read_bytes())
        doc=documents[name]
        previous=doc
        for key in parts:
            if not isinstance(previous,dict) or key not in previous:
                _reject("Поле обновления отсутствует.")
            previous=previous[key]
        canonical=lambda x: json.dumps(x,sort_keys=True,ensure_ascii=True,allow_nan=False)
        if canonical(previous)!=canonical(proposal["before"]):
            _reject("Значение поля обновления уже изменилось.")
        # Copy JSON values; never trust an object that can be changed by the caller.
        new=json.loads(canonical(proposal["after"]))
        if parts:
            parent=doc
            for key in parts[:-1]: parent=parent[key]
            parent[parts[-1]]=new
        else:
            if not isinstance(new,dict): _reject("В корне обновления нужен объект JSON.")
            documents[name]=new
    for name,obj in documents.items():
        data=(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False)+"\n").encode()
        _json(data)
        (tree/name).write_bytes(data)


def _nix_command(tree, args, cancel, stop):
    """Stream bounded stdout only; never export credentials or publish raw build logs."""
    if cancel is not None and cancel.is_set() or stop.is_set():
        _reject("Операция отменена. Черновик не изменён.")
    exe=shutil.which("nix")
    if not exe:
        _reject("Команда nix не найдена. Проверка не выполнена.")
    env={k:os.environ[k] for k in ("PATH","HOME","TMPDIR","LANG","LC_ALL","XDG_CACHE_HOME","XDG_RUNTIME_DIR",
                                   "SSL_CERT_FILE","NIX_SSL_CERT_FILE") if k in os.environ}
    # Avoid accepting flake-supplied settings. Force pure evaluation; nested imports from
    # builds are not needed for this configuration and may start unexpected jobs.
    argv=[exe,"--extra-experimental-features","nix-command flakes","--option","accept-flake-config","false",
          "--option","pure-eval","true","--option","allow-import-from-derivation","false",*args]
    p=subprocess.Popen(argv,cwd=tree,stdin=subprocess.DEVNULL,stderr=subprocess.PIPE,
                       stdout=subprocess.PIPE,start_new_session=True,env=env)
    data=bytearray()
    diagnostic=bytearray()
    end=time.monotonic()+(2*3600 if "build" in args else 300)
    try:
        with selectors.DefaultSelector() as selector:
            selector.register(p.stdout,selectors.EVENT_READ)
            selector.register(p.stderr,selectors.EVENT_READ)
            while selector.get_map() or p.poll() is None:
                if stop.is_set() or cancel is not None and cancel.is_set():
                    _reject("Операция отменена. Ожидание Nix прекращено; состояние фоновой сборки daemon не подтверждено.")
                if time.monotonic()>end:
                    _reject("Время ожидания Nix истекло.")
                if not selector.get_map():
                    time.sleep(.05)
                    continue
                for key,_ in selector.select(.1):
                    block=os.read(key.fd,65536)
                    if not block:
                        selector.unregister(key.fileobj)
                        continue
                    if key.fileobj is p.stderr:
                        diagnostic.extend(block)
                        del diagnostic[:-32768]
                        continue
                    data.extend(block)
                    if len(data)>8*1024**2:
                        _reject("Слишком большой ответ Nix.")
        if p.wait()!=0:
            details=bytes(diagnostic).lower()
            for terms, message in (
                    ((b"hash mismatch",b"nar hash mismatch"),"Не совпал хеш закреплённого источника. Новый хеш не принят."),
                    ((b"no space left",b"disk quota"),"Недостаточно места для операции. Поколения не удалялись."),
                    ((b"could not resolve",b"network is unreachable",b"could not connect"),"Не удалось подключиться к источнику или кешу Nix."),
                    ((b"too many requests",b"http error 429"),"Источник временно ограничил число запросов."),
                    ((b"lock file changes",b"requires lock file changes"),"Операция потребовала изменения flake.lock; неявное обновление запрещено.")):
                if any(term in details for term in terms): _reject(message)
            _reject("Nix завершился с ошибкой. Проверьте конфигурацию, источники и свободное место.")
        return bytes(data)
    finally:
        if p.poll() is None:
            try: os.killpg(p.pid,signal.SIGTERM)
            except ProcessLookupError: pass
            try: p.wait(timeout=1)
            except subprocess.TimeoutExpired:
                try: os.killpg(p.pid,signal.SIGKILL)
                except ProcessLookupError: pass
                p.wait()
        p.stdout.close()
        p.stderr.close()


class Transaction:
    """Single prepared plan; one background job per transaction. close() cancels it."""
    @classmethod
    def prepare(cls, root, content, baseline_sha256, *, proposals=()):
        if os.geteuid()==0:
            _reject("Графическая транзакция не запускается от root.")
        t=cls()
        t._fd=None; t._tmp=None; t._stop=threading.Event(); t._mutex=threading.RLock()
        t._checked=None; t._built=None
        t._root=Path(root).absolute()
        if not isinstance(content,bytes) or not isinstance(baseline_sha256,str) or not _HASH.fullmatch(baseline_sha256):
            _reject("Требуются байты плана и контрольная сумма исходного файла.")
        _json(content)
        try:
            t._fd=_open_dir(t._root)
            try: fcntl.flock(t._fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError: _reject("Проект уже участвует в другой операции.")
            if not all((t._root/name).is_file() for name in ("flake.nix","flake.lock",_MANIFEST)):
                _reject("Не найдены обязательные файлы проекта Mosaic.")
            base=_safe_temp(t._root)
            state=_state_path(t._root)
            if not state.is_absolute() or not _outside(t._root,state.resolve()) or not _outside(_INSTALLED,state.resolve()):
                _reject("Каталог истории не должен находиться внутри проекта.")
            t._tmp=tempfile.TemporaryDirectory(prefix="mosaic-plan-",dir=base)
            t._tree=Path(t._tmp.name)/"project"; t._tree.mkdir(mode=0o700)
            t._old=_capture(t._root,t._tree)
            if t._old[_MANIFEST].digest!=baseline_sha256:
                _reject("Исходный JSON изменился. Пересчитайте план.")
            t._system=_read_installed()
            profile=[_PROFILE]
            t._verified=bool(t._system and _OPTIONAL_PROFILE not in t._system and
                             _PROFILE in t._system and t._system[_PROFILE].digest and
                             _protected_profile(_INSTALLED,profile))
            if t._verified:
                for name in profile:
                    with (_INSTALLED/name).open("rb") as f: data=f.read(8*1024**2+1)
                    if len(data)>8*1024**2 or _hash(data)!=t._system[name].digest:
                        _reject("Системный профиль изменился.")
                    (t._tree/name).write_bytes(data)
                    (t._tree/name).chmod(t._system[name].mode & 0o777)
            original_raw=(t._tree/_MANIFEST).read_bytes()
            _json(original_raw)
            try:
                from project_model import _effective_doc, _legacy_checks, _locked_channels
                from project_storage import decode
                from project_validation import diagnostics, incomplete_structured, legacy
                plain_before=decode(original_raw)
                plain_after=decode(content)
                if incomplete_structured(plain_before) or incomplete_structured(plain_after):
                    _reject("Неполный структурированный JSON без packages: требуется явный перенос конфигурации.")
                legacy_before=legacy(plain_before)
                legacy_after=legacy(plain_after)
                if legacy_after and not legacy_before:
                    _reject("Переход с нового формата на старый список каналов запрещён.")
                # Verify the original frozen snapshot BEFORE any candidate or
                # explicit update proposal replaces its legacy inputs.
                if legacy_before:
                    problem=_legacy_checks(t._tree)
                    if problem:
                        _reject(problem)
                before=_effective_doc(original_raw)
                (t._tree/_MANIFEST).write_bytes(content)
                _staged_updates(t._tree,t._old,proposals)
                verify_lock_sources(t._tree)
                # Retaining legacy syntax requires the candidate to retain the
                # independently verified legacy inputs, too.
                if legacy_after:
                    problem=_legacy_checks(t._tree)
                    if problem:
                        _reject(problem)
                errors,t._warnings=diagnostics(_effective_doc(content), _locked_channels(t._tree), t._tree,
                                               previous=before)
            except ImportError:
                _reject("В установленной программе нет проверенного валидатора схемы.")
            if errors:
                _reject("План не прошёл проверку схемы: "+errors[0])
            t._new=_capture(t._tree)
            t._full={**{k:v for k,v in t._old.items() if _audit_only(k)}, **t._new}
            t._plan_id=_hash(("\0".join([_fingerprint(t._old),_fingerprint(t._new),
                                        _fingerprint(t._system) if t._system is not None else "absent",
                                        str(t._verified)])).encode())
            t._assert_current()
            _event(t._root,t._plan_id,"prepared")
            return t
        except (OSError,ValueError,TypeError,KeyError,RecursionError) as e:
            t.close()
            raise TransactionError("Не удалось создать безопасный снимок проекта: "+type(e).__name__+".") from None
        except BaseException:
            t.close()
            raise

    @property
    def preview(self):
        return {"plan_id":self._plan_id,"project_changes":_diff(self._old,self._full),"warnings":self._warnings,
                "installed_changes":None if self._system is None else _diff(self._system,self._full),
                "profile_verified":self._verified}

    def _assert_current(self):
        if self._fd is None or self._stop.is_set(): _reject("Операция закрыта.")
        fd=_open_dir(self._root)
        try:
            if not os.path.samestat(os.fstat(self._fd),os.fstat(fd)):
                _reject("Корень проекта был заменён.")
        finally: os.close(fd)
        if self._old!=_capture(self._root) or self._system!=_read_installed() or self._new!=_capture(self._tree):
            _event(self._root,self._plan_id,"changed")
            _reject("Проект, установленная конфигурация или подготовленный снимок изменились. Пересчитайте план.")
        if self._verified:
            paths=[_PROFILE]+([_OPTIONAL_PROFILE] if _OPTIONAL_PROFILE in self._system else [])
            if not _protected_profile(_INSTALLED,paths):
                _reject("Права доверенного профиля изменились.")

    def _run(self, args, cancel):
        return _nix_command(self._tree,args,cancel,self._stop)

    def check(self,cancel_event=None):
        with self._mutex:
            try:
                self._assert_current()
                if self._checked is not None: return dict(self._checked)
                cat=_json(self._run(["eval","--json","--no-update-lock-file","path:.#mosaicUpdaterCatalog"],cancel_event))
                def attr(suffix):
                    value=self._run(["eval","--raw","--no-update-lock-file",_TOP+suffix],cancel_event).decode("ascii").strip()
                    if not _STORE.fullmatch(value): _reject("Nix не вернул ожидаемый путь в хранилище.")
                    return value
                drv=attr(".drvPath"); out=attr(".outPath")
                if not drv.endswith(".drv") or out.endswith(".drv"):
                    _reject("Неподходящий результат вычисления Nix.")
                self._assert_current()
                self._expected=out
                self._checked={"status":"checked","plan_id":self._plan_id,"derivation":drv,
                               "catalog_count":len(cat),"profile_verified":self._verified}
                _event(self._root,self._plan_id,"checked")
                return dict(self._checked)
            except TransactionError:
                _event(self._root,self._plan_id,"cancelled" if self._stop.is_set() or cancel_event and cancel_event.is_set() else "check-failed")
                raise
            except (OSError,UnicodeError,ValueError):
                _event(self._root,self._plan_id,"check-failed")
                raise TransactionError("Не удалось прочитать снимок или ответ Nix.") from None

    def build(self,cancel_event=None):
        with self._mutex:
            self.check(cancel_event)
            try:
                link=Path(self._tmp.name)/"result"
                if self._built is not None:
                    if not link.is_symlink() or os.readlink(link)!=self._expected: _reject("Утрачена ссылка на результат сборки.")
                    return dict(self._built)
                out=self._run(["build","--no-update-lock-file","--print-out-paths","--out-link",str(link),
                               "--max-jobs","1","--cores","1",_TOP],cancel_event).decode("ascii").strip()
                if out!=self._expected or not link.is_symlink() or os.readlink(link)!=out:
                    _reject("Результат сборки отличается от проверенного плана.")
                self._assert_current()
                self._built={"status":"built","plan_id":self._plan_id,"result":out}
                _event(self._root,self._plan_id,"built")
                return dict(self._built)
            except TransactionError:
                _event(self._root,self._plan_id,"cancelled" if self._stop.is_set() or cancel_event and cancel_event.is_set() else "build-failed")
                raise
            except (OSError,UnicodeError,ValueError):
                _event(self._root,self._plan_id,"build-failed")
                raise TransactionError("Не удалось проверить результат сборки.") from None

    def apply(self):
        _event(self._root,self._plan_id,"activation-blocked")
        _reject("Применение недоступно: нет проверенного системного сервиса с авторизацией Polkit. Поколение не изменено.")

    def rollback_generation(self):
        _event(self._root,self._plan_id,"recovery-blocked")
        _reject("Возврат к поколению требует проверенной системной службы. Файлы проекта и поколение не изменены.")

    def close(self):
        self._stop.set()
        with self._mutex:
            try:
                if self._tmp is not None:
                    self._tmp.cleanup()
                    self._tmp=None
            finally:
                if self._fd is not None:
                    os.close(self._fd); self._fd=None

    def __enter__(self): return self
    def __exit__(self,*_): self.close()
