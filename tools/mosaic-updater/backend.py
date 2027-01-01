"""Inventory and staged updates for the Mosaic NixOS configuration."""

import concurrent.futures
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
INSTALLED_LOCAL = Path("/etc/nixos/local")
SOURCES = "settings/package-sources.json"
PIN_FILES = ("flake.nix", "flake.lock", SOURCES)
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


def command(*args, timeout=180, cwd=None):
    result = subprocess.run(args, capture_output=True, text=True, timeout=timeout,
                            check=False, cwd=cwd)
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
    # Keep the actual path out of the flake reference, where spaces and # are special.
    return json.loads(command(*NIX, "eval", "--no-update-lock-file", "--json",
                              "path:.#mosaicUpdaterCatalog", cwd=root))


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


def release_entry(manifest, name):
    if name == manifest["shell"]["name"]:
        return manifest["shell"]
    if name == manifest.get("editor", {}).get("name"):
        return manifest["editor"]
    if name in manifest["packages"]:
        return manifest["packages"][name]
    for app in manifest["appImages"]:
        if app["name"] == name:
            return app
    raise ValueError(f"Нет записи {name} в {SOURCES}")


def upstream(name, entry):
    if entry.get("type") == "flake":
        url = f"github:{entry['repo']}?ref={entry['ref']}"
        locked = json.loads(command(*NIX, "flake", "metadata", "--refresh", "--json",
                                    "--no-write-lock-file", url))["locked"]
        rev = locked["rev"]
        return Release(rev[:7], url, locked["narHash"], rev)
    if "productCode" in entry:
        code = entry["productCode"]
        result = request(f"https://data.services.jetbrains.com/products/releases?code={code}&latest=true&type=release")
        release = result[code][0]
        build = release["build"]
        download = release["downloads"]["linux"]
        if not re.fullmatch(r"[0-9.]+", build):
            raise ValueError("JetBrains вернул неизвестный формат номера сборки")
        version = release["version"]
        url = entry["url"].replace("{version}", version)
        digest = request(download["checksumLink"], as_json=False).split()[0] if download["link"] == url else ""
        return Release(version, url, digest, build)

    repo = entry["repo"]
    tag, assets = github_release(repo)
    version = tag.removeprefix("v")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,62}", version):
        raise ValueError("Неподдерживаемый тег выпуска")
    if entry.get("type") == "github":
        return Release(version, f"https://github.com/{repo}/archive/refs/tags/{tag}.tar.gz")
    url = entry["url"].replace("{repo}", repo).replace("{name}", name).replace("{version}", version)
    path = url.removeprefix("https://github.com")
    filename = path.rsplit("/", 1)[-1]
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
    shutil.copytree(root, destination, ignore=shutil.ignore_patterns(
        ".git", "result", "result-*", "__pycache__", "https:"),
        symlinks=True)
    # Match install.sh: a writable checkout is not authoritative for machine settings.
    # On a configured Mosaic system, use the installed profile for validation only.
    local = destination / "local"
    if local.is_symlink():
        local.unlink()
    elif local.exists():
        shutil.rmtree(local)
    if INSTALLED_LOCAL.exists() or INSTALLED_LOCAL.is_symlink():
        if (INSTALLED_LOCAL.is_symlink() or
                not all((INSTALLED_LOCAL / name).is_file()
                        for name in ("machine.json", "hardware-configuration.nix")) or
                any(p.is_symlink() or not (p.is_file() or p.is_dir())
                    for p in INSTALLED_LOCAL.rglob("*"))):
            raise ValueError("Неполный или небезопасный локальный профиль /etc/nixos/local")
        shutil.copytree(INSTALLED_LOCAL, local)
    for name in PIN_FILES:
        if (destination / name).is_symlink():
            raise ValueError(f"{name} должен быть обычным файлом")


def update_inputs(staged, *names):
    command(*NIX, "flake", "update", "--flake", "path:.", *names, cwd=staged)


def compare_sources(root, rows):
    names = {row.name for row in rows.values() if row.source == "upstream"}
    errors = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        manifest = json.loads((root / SOURCES).read_bytes())
        pending = {pool.submit(upstream, name, release_entry(manifest, name)): name for name in names}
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
            except (OSError, RuntimeError, subprocess.TimeoutExpired, ValueError, KeyError, IndexError, TypeError) as error:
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
        if name == manifest["shell"]["name"]:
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


def pin(entry, release):
    kind = entry.get("type")
    if kind == "flake":
        return {"rev": release.build, "narHash": release.digest}
    if kind == "github":
        return {"version": release.version, "hash": hash_file(release, True)}
    if kind in ("tarball", "fetchzip"):
        return {"expectedVersion": release.version, "archiveHash": hash_file(release, kind == "fetchzip")}
    result = {"version": release.version, "sha256": hash_file(release, False)}
    if "productCode" in entry:
        result["buildNumber"] = release.build
    return result


def write_update(root, item, release):
    target = SOURCES if release else "flake.lock"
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
                updates = json.loads(original[SOURCES])
                entry = release_entry(updates, item.name)
                entry.update(pin(entry, release))
                (staged / SOURCES).write_text(json.dumps(updates, indent=2) + "\n")
            else:
                update_inputs(staged, item.source)
            resolved = catalog(staged)
            if resolved[item.name]["version"] != item.latest:
                raise RuntimeError("Последняя доступная версия изменилась. Повтори проверку.")
            command(*NIX, "eval", "--no-update-lock-file", "--raw",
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
    values = json.loads(path.read_bytes()).get("choices")
    if not isinstance(values, dict) or any(
        not PACKAGE_NAME.fullmatch(key) or value not in ("stable", "unstable")
        for key, value in values.items()
    ):
        raise ValueError(f"Неверный формат {SOURCES}")
    return values


def search_eval(root, args):
    return json.loads(command("nice", "-n", "15", *NIX, "eval", "--json",
                              "--no-update-lock-file", "path:.#mosaicPackageSearch",
                              "--apply", "search: search { " + args + " }", cwd=root))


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
        original = {name: (root / name).read_bytes() for name in PIN_FILES}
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
            manifest = json.loads(original[SOURCES])
            manifest["choices"] = choices
            content = json.dumps(manifest, indent=2) + "\n"
            (staged / SOURCES).write_text(content)
            resolved = catalog(staged)
            if not remove and resolved.get(package.name, {}).get("version") != package.version:
                raise RuntimeError("Конфигурация не выбрала предложенную версию.")
            command("nice", "-n", "15", *NIX, "eval", "--no-update-lock-file", "--raw",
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
