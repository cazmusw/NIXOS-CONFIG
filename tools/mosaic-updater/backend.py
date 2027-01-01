"""Inventory and staged updates for the Mosaic NixOS configuration."""

import concurrent.futures
from contextlib import nullcontext
from threading import BoundedSemaphore
from dataclasses import dataclass, replace
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import tempfile
from urllib.error import HTTPError
from urllib.request import Request, urlopen


NIX = ("nix", "--extra-experimental-features", "nix-command flakes")
READ_ONLY_NIX_OPTIONS = (
    "--option", "accept-flake-config", "false",
    "--option", "allow-import-from-derivation", "false",
    "--option", "pure-eval", "true",
)
PIN_FILES = ("flake.nix", "flake.lock", "versions/updates.json")
SETTINGS = "versions/updates.json"
REPOSITORIES = {
    "labwc": "labwc/labwc",
    "proton-wineland": "nanomatters/proton-salkim",
    "proton-ge-bin": "GloriousEggroll/proton-ge-custom",
    "xpipe": "xpipe-io/xpipe",
    **{f"{name}craft": f"storytold/{name}craft"
       for name in ("deck", "grid", "word", "photo", "pdf")},
}
NIX_OUTPUTS = re.compile(r"-(?:bin|out|dev|doc|man|lib|info|steamcompattool)$")
VERSION_PARTS = re.compile(r"[0-9]+|[a-z]+")
USER_AGENT = {"User-Agent": "Mosaic-Updater/0.1"}


@dataclass(frozen=True)
class Item:
    name: str
    title: str
    installed: str = ""
    configured: str = ""
    latest: str = ""
    source: str = ""
    update: bool = False
    details: str = ""
    check_error: str = ""


@dataclass(frozen=True)
class Release:
    version: str
    url: str
    digest: str = ""
    build: str = ""


_NIX_JOBS = BoundedSemaphore(2)


def command(*args, timeout=180, cwd=None):
    # Bound simultaneous Nix processes across windows, search, inventory and updates.
    executable = args[3] if args[:3] == ("nice", "-n", "15") else args[0]
    nix_command = executable in (NIX[0], "nix", "nix-store")
    # Match the transaction runner: no inherited NIX_CONFIG, path overrides,
    # credentials or other ambient settings from the GUI launcher.
    env = {k: os.environ[k] for k in (
        "PATH", "HOME", "TMPDIR", "LANG", "LC_ALL", "XDG_CACHE_HOME", "XDG_RUNTIME_DIR",
        "SSL_CERT_FILE", "NIX_SSL_CERT_FILE"
    ) if k in os.environ} if nix_command else None
    with (_NIX_JOBS if nix_command else nullcontext()):
        result = subprocess.run(args, capture_output=True, text=True, timeout=timeout,
                                check=False, cwd=cwd, env=env, stdin=subprocess.DEVNULL)
    if result.returncode:
        raise RuntimeError(result.stderr.strip()[-1800:] or f"{args[0]} завершился с кодом {result.returncode}")
    return result.stdout


def config_directory(value):
    entered = str(value).strip()
    if not entered:
        raise ValueError("Укажите папку NIXOS-CONFIG.")

    def candidate(text):
        path = Path(text).expanduser()
        return path.parent if path.name == "flake.nix" and path.is_file() else path

    raw = candidate(entered)
    if (raw / "flake.nix").is_file():
        return raw.resolve()
    if not raw.exists() and any(char in entered for char in "\\\"'"):
        try:
            unescaped = " ".join(shlex.split(entered))
        except ValueError:
            unescaped = ""
        if unescaped:
            path = candidate(unescaped)
            if (path / "flake.nix").is_file():
                return path.resolve()
            if path.exists():
                raw = path
    if raw.is_dir():
        raise ValueError(f"В папке {raw} отсутствует flake.nix.")
    raise ValueError(f"Папка NIXOS-CONFIG не найдена: {raw}")


def catalog(root):
    from apps_catalog import _eval
    return _eval(root, "mosaicUpdaterCatalog")


def package_parts(path):
    store_name = Path(path).name.partition("-")[2]
    match = re.fullmatch(r"(.+?)-((?:[0-9]|GE-Proton).*)", store_name)
    return (match[1], NIX_OUTPUTS.sub("", match[2])) if match else None


def version_key(version):
    return tuple((1, int(part)) if part.isdigit() else (0, part)
                 for part in VERSION_PARTS.findall(version.lower()))


def inventory_version():
    paths = command("nix-store", "--query", "--references",
                    str(Path("/run/current-system/sw").resolve())).splitlines()
    try:
        profile = json.loads(command(*NIX, "profile", "list", "--json", timeout=15))
        elements = profile.get("elements", {})
        for elem in (elements.values() if isinstance(elements, dict) else elements):
            if elem.get("active", True):
                paths.extend(elem.get("storePaths", []))
    except (RuntimeError, ValueError, subprocess.TimeoutExpired):
        pass
    import native_runtime
    if native_runtime.ENGINE is not None:
        # Send only basenames of the already-read store outputs, in one batch.
        installed = dict(native_runtime.evaluate(
            "legacy_versions", paths=[Path(path).name for path in paths]))
    else:
        installed = {}
        for path in paths:
            parsed = package_parts(path)
            if parsed:
                name, version = parsed
                if name not in installed or version_key(version) > version_key(installed[name]):
                    installed[name] = version
    # Proton is a dependency of the wrapper, outside the profile's direct references.
    runner = Path("/run/current-system/sw/bin/mosaic-umu-run")
    if runner.is_file():
        match = re.search(r"/nix/store/[a-z0-9]+-proton-ge-bin-(GE-Proton[^/\s]+?)-steamcompattool",
                          runner.read_text(errors="replace"))
        if match:
            installed["proton-ge-bin"] = match[1]
    return installed


def items(configured, desktops):
    installed = inventory_version()
    try:
        active = json.loads(Path("/etc/mosaic-updater/catalog.json").read_text())
        if "mosaic-shell-tools" in installed and "mosaic-shell-tools" in active:
            installed["mosaic-shell-tools"] = active["mosaic-shell-tools"]["version"]
    except (OSError, ValueError, KeyError):
        pass

    import native_runtime
    if native_runtime.ENGINE is not None:
        # Preserve Python insertion order and never forward the rest of the project.
        pairs = native_runtime.evaluate(
            "legacy_items",
            configured=[[name, value["title"], value["version"], value["source"]]
                        for name, value in configured.items()
                        if isinstance(value.get("version"), str)],
            installed=list(installed.items()), desktops=list(desktops))
        return {key: Item(**row) for key, row in pairs}

    rows = {name: Item(name, value["title"], installed.get(name, ""), value["version"],
                      source=value["source"]) for name, value in configured.items()
            if isinstance(value.get("version"), str)}
    for name, version in installed.items():
        rows.setdefault(name, Item(name, name, version))
    desktop_rows = {}
    for ident, title, store, executable, version in desktops:
        name = next((name for name in (store, executable, ident)
                     if name and name in rows), ident)
        row = rows.get(name, Item(name, title, version, details="Внешний ярлык"))
        desktop_rows.setdefault(name, []).append(
            (ident, replace(row, title=title, installed=row.installed or version))
        )
    for name, entries in desktop_rows.items():
        if len(entries) == 1:
            rows[name] = entries[0][1]
        else:
            rows.update({f"desktop:{ident}": row for ident, row in entries})
    return rows


def request(url, as_json=True):
    with urlopen(Request(url, headers=USER_AGENT), timeout=12) as result:
        body = result.read(2 * 1024 * 1024)
    return json.loads(body) if as_json else body.decode("utf-8").strip()


def github_release(repo):
    try:
        release = request(f"https://api.github.com/repos/{repo}/releases/latest")
        return release["tag_name"], release["assets"]
    except HTTPError as error:
        if error.code != 429 and (error.code != 403 or error.headers.get("X-RateLimit-Remaining") != "0"):
            raise

    page = f"https://github.com/{repo}/releases"
    with urlopen(Request(f"{page}/latest", headers=USER_AGENT), timeout=12) as response:
        location = response.geturl()
    prefix = f"{page}/tag/"
    if not location.startswith(prefix):
        raise ValueError("GitHub не указал тег последнего релиза.")
    return location.removeprefix(prefix), None


def upstream(name):
    if name == "idea":
        result = request("https://data.services.jetbrains.com/products/releases?code=IIU&latest=true&type=release")
        release = result["IIU"][0]
        build = release["build"]
        download = release["downloads"]["linux"]
        if not re.fullmatch(r"[0-9.]+", build):
            raise ValueError("JetBrains вернул неизвестный формат номера сборки")
        version = release["version"]
        url = f"https://download.jetbrains.com/idea/idea-{version}.tar.gz"
        digest = request(download["checksumLink"], as_json=False).split()[0] if download["link"] == url else ""
        return Release(version, url, digest, build)

    repo = REPOSITORIES[name]
    tag, assets = github_release(repo)
    version = tag.removeprefix("wineland-") if name == "proton-wineland" else tag.removeprefix("v")
    if name == "proton-wineland" and not re.fullmatch(r"wineland-[0-9][0-9.]*-[0-9]{8}", tag):
        raise ValueError("Unexpected Proton Wineland release tag")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,62}", version):
        raise ValueError("Неподдерживаемый тег выпуска")
    if name == "labwc":
        return Release(version, f"https://github.com/{repo}/archive/refs/tags/{tag}.tar.gz")
    filename = {
        "xpipe": f"xpipe-portable-linux-x86_64.tar.gz",
        "proton-ge-bin": f"{tag}-x86_64.tar.gz",
        "proton-wineland": f"proton-{tag}-x86_64.tar.xz",
    }.get(name, f"{name}-{version}-linux-x86_64.AppImage")
    path = f"/{repo}/releases/download/{tag}/{filename}"
    url = f"https://github.com{path}"
    if assets is None:
        page = request(f"https://github.com/{repo}/releases/expanded_assets/{tag}", as_json=False)
        if f'href="{path}"' in page:
            return Release(version, url)
        assets = []
    asset = next((asset for asset in assets if asset["name"] == filename), None)
    if not asset:
        raise ValueError("В выпуске нет архива Linux x86_64 для этой конфигурации")
    return Release(version, url, (asset.get("digest") or "").removeprefix("sha256:"))


def stage(root, destination):
    from apps_catalog import source_snapshot
    with source_snapshot(root) as clean:
        shutil.copytree(clean, destination)


def update_inputs(staged, *names):
    command(*NIX, *READ_ONLY_NIX_OPTIONS, "flake", "update", "--flake", "path:.", *names, cwd=staged)


def compare_sources(root, rows):
    names = {row.name for row in rows.values() if row.source == "upstream"}
    errors = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        pending = {pool.submit(upstream, name): name for name in names}
        try:
            with tempfile.TemporaryDirectory(prefix="mosaic-updates-") as directory:
                staged = Path(directory) / "config"
                stage(root, staged)
                update_inputs(staged)
                candidates = catalog(staged)
        except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as error:
            candidates = {}
            errors["Nix"] = str(error)

        releases = {}
        for future in concurrent.futures.as_completed(pending):
            name = pending[future]
            try:
                releases[name] = future.result()
            except (OSError, ValueError, KeyError, IndexError, TypeError) as error:
                errors[name] = str(error)

    result = {}
    for key, row in rows.items():
        name = row.name
        if row.source == "upstream":
            release = releases.get(name)
            newer = release.version if release else ""
            error = errors.get(name, "")
        elif row.source:
            newer = candidates.get(name, {}).get("version", "")
            error = errors.get("Nix", "")
        else:
            newer, error = "", ""
        if row.source and not newer and not error:
            error = "Источник не сообщил версию для этого пакета."
        if name == "mosaic-shell-tools":
            update = bool(newer and newer != row.configured)
        else:
            update = bool(newer and version_key(newer) > version_key(row.configured))
        result[key] = replace(row, latest=newer, update=update, check_error=error)
    return result, releases


def hash_file(release, unpack):
    if not unpack and re.fullmatch(r"[0-9a-f]{64}", release.digest):
        return release.digest
    options = ["--unpack", "--name", "source"] if unpack else []
    result = json.loads(command(*NIX, "store", "prefetch-file", "--json", *options,
                                release.url, timeout=900))
    return result["hash"]


def pin(name, release):
    if name == "labwc":
        return {"version": release.version, "hash": hash_file(release, True)}
    if name in ("proton-ge-bin", "xpipe"):
        return {"expectedVersion": release.version, "archiveHash": hash_file(release, name == "xpipe")}
    result = {"version": release.version, "sha256": hash_file(release, False)}
    if name == "idea":
        result["buildNumber"] = release.build
    return result


def write_update(root, item, release):
    target = SETTINGS if release else "flake.lock"
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "mosaic-updater"
    cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    key = hashlib.sha256(os.fsencode(root)).hexdigest()
    with (cache / f"{key}.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        original = {name: (root / name).read_bytes() for name in PIN_FILES}
        with tempfile.TemporaryDirectory(prefix="mosaic-updates-") as directory:
            staged = Path(directory) / "config"
            stage(root, staged)
            if catalog(staged)[item.name]["version"] != item.configured:
                raise RuntimeError("Выбранная версия в конфиге изменилась. Повтори проверку.")
            if release:
                updates = json.loads(original[SETTINGS])
                updates[item.name] = pin(item.name, release)
                (staged / SETTINGS).write_text(json.dumps(updates, indent=2) + "\n")
            else:
                update_inputs(staged, item.source)
            resolved = catalog(staged)
            if resolved[item.name]["version"] != item.latest:
                raise RuntimeError("Последняя доступная версия изменилась. Повтори проверку.")
            command(*NIX, *READ_ONLY_NIX_OPTIONS, "eval", "--no-update-lock-file", "--no-write-lock-file", "--raw",
                    "path:.#nixosConfigurations.nixos.config.system.build.toplevel.drvPath",
                    timeout=300, cwd=staged)
            if any((root / name).read_bytes() != content for name, content in original.items()):
                raise RuntimeError("Конфигурация изменилась во время проверки. Повтори проверку.")
            destination = root / target
            with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as pending:
                temp = Path(pending.name)
                try:
                    pending.write((staged / target).read_bytes())
                    pending.flush()
                    os.fsync(pending.fileno())
                    temp.chmod(destination.stat().st_mode & 0o777)
                    temp.replace(destination)
                finally:
                    temp.unlink(missing_ok=True)
            return resolved


SOURCES = "settings/package-sources.json"
PACKAGE_NAME = re.compile(r"[A-Za-z0-9_+-]+(?:\.[A-Za-z0-9_+-]+)*")
PAGE = 24


@dataclass(frozen=True)
class Package:
    name: str
    stable: str
    unstable: str
    configured: str
    preferred: str
    choice: str
    blocked: str

    @property
    def version(self):
        return self.unstable if self.preferred == "unstable" else self.stable

    @property
    def snippet(self):
        return json.dumps({self.name: self.preferred})


def package_sources(root):
    path = root / SOURCES
    if path.parent.is_symlink() or path.is_symlink() or not path.is_file():
        raise ValueError(f"Нужен обычный файл {SOURCES}. Открой актуальную копию NIXOS-CONFIG.")
    values = json.loads(path.read_bytes())
    if not isinstance(values, dict) or any(
        not PACKAGE_NAME.fullmatch(key) or value not in ("stable", "unstable")
        for key, value in values.items()
    ):
        raise ValueError(f"Неверный формат {SOURCES}")
    return values


def search_eval(root, args):
    from apps_catalog import _eval
    return _eval(root, "mosaicPackageSearch", "search: search { " + args + " }")


def package_matches(root, query):
    package_sources(root)
    query = query.strip().removeprefix("pkgs.")
    if not PACKAGE_NAME.fullmatch(query):
        raise ValueError("Введите имя пакета, например ripgrep или python3Packages.requests.")
    prefix, _, term = query.rpartition(".")
    # Only validated attribute names enter the expression. No regex evaluation or shell.
    names = search_eval(root, f'prefix = "{prefix}";')
    term = term.casefold()
    names = {name for name in names if term in name.casefold()
             and "." not in name and PACKAGE_NAME.fullmatch(name)}
    ordered = sorted(names, key=lambda n: (n.casefold() != term, not n.casefold().startswith(term),
                                           len(n), n.casefold(), n))
    return [f"{prefix}.{name}" if prefix else name for name in ordered]


def package_page(root, names, configured):
    choices = package_sources(root)
    if not names:
        return []
    if any(not PACKAGE_NAME.fullmatch(name) for name in names):
        raise ValueError("Недопустимое имя пакета.")
    data = search_eval(root, "packages = [ " + " ".join(map(json.dumps, names)) + " ];")
    results = []
    for name in names:
        info = data[name]
        choice = choices.get(name, "")
        if not info["stable"] and not info["unstable"] and not choice:
            continue
        current = configured.get(name, {}).get("version", "")
        selected = info["preferred"]
        blocked = ""
        if info["protected"] or (name in configured and not choice and not info["grouped"]):
            blocked = "Пакет управляется отдельным модулем или закреплённой сборкой."
        elif current and version_key(info[selected]) <= version_key(current):
            blocked = "В выбранных каналах нет более новой версии."
        results.append(Package(name, info["stable"], info["unstable"], current,
                               selected, choice, blocked))
    return results


def write_package(root, package, remove=False):
    """Validate a single source selection against a disposable copy before replacing it."""
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "mosaic-updater"
    cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    key = hashlib.sha256(os.fsencode(root)).hexdigest()
    with (cache / f"{key}.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        package_sources(root)
        paths = (*PIN_FILES, SOURCES, "settings/package-groups.nix", "versions/packages.nix")
        original = {name: (root / name).read_bytes() for name in paths}
        with tempfile.TemporaryDirectory(prefix="mosaic-packages-") as directory:
            staged = Path(directory) / "config"
            stage(root, staged)
            choices = package_sources(staged)
            current = package_page(staged, [package.name], catalog(staged))
            if current != [package]:
                raise RuntimeError("Выбор или версия устарели. Повторите поиск.")
            if remove:
                if not package.choice:
                    raise ValueError("Для этого пакета нет отдельного выбора.")
                del choices[package.name]
            else:
                if package.blocked:
                    raise ValueError(package.blocked)
                choices[package.name] = package.preferred
            content = json.dumps(choices, indent=2, sort_keys=True) + "\n"
            (staged / SOURCES).write_text(content)
            resolved = catalog(staged)
            if not remove and resolved.get(package.name, {}).get("version") != package.version:
                raise RuntimeError("Конфигурация не выбрала предложенную версию.")
            command("nice", "-n", "15", *NIX, *READ_ONLY_NIX_OPTIONS, "eval", "--no-update-lock-file", "--no-write-lock-file", "--raw",
                    "path:.#nixosConfigurations.nixos.config.system.build.toplevel.drvPath",
                    timeout=300, cwd=staged)
            package_sources(root)
            if any((root / name).read_bytes() != data for name, data in original.items()):
                raise RuntimeError("Конфигурация изменилась во время проверки. Повторите поиск.")
            destination = root / SOURCES
            with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as pending:
                temp = Path(pending.name)
                try:
                    pending.write(content.encode())
                    pending.flush()
                    os.fsync(pending.fileno())
                    temp.chmod(destination.stat().st_mode & 0o777)
                    temp.replace(destination)
                finally:
                    temp.unlink(missing_ok=True)
            return resolved
