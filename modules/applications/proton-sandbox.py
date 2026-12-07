"""Run an explicitly selected Windows executable in a private desktop and network."""
import argparse
from contextlib import ExitStack, contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import select
import stat
import subprocess
import sys
import tempfile
import time

NS_GET_USERNS = 0xB701


def private_dir(path):
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    metadata = path.lstat()
    if not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != os.getuid():
        raise ValueError(f"Invalid application data directory: {path}")
    if metadata.st_mode & 0o077:
        raise ValueError(f"Application data directory must be private: {path}")
    return path


def ready(pipe, timeout, message):
    if not select.select([pipe], [], [], timeout)[0]:
        raise RuntimeError(message)
    data = os.read(pipe.fileno(), 4096)
    if not data:
        raise RuntimeError(message)
    return data


def close_process(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def playback_daemon(config, audio):
    command = [
        config["bubblewrap"],
        "--unshare-user", "--unshare-pid", "--unshare-net", "--unshare-ipc",
        "--new-session", "--die-with-parent", "--cap-drop", "ALL",
        "--clearenv", "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
        "--dir", "/home/mosaic-audio", "--bind", str(audio), "/run/audio",
        "--ro-bind", str(audio / "passwd"), "/etc/passwd",
        "--setenv", "HOME", "/home/mosaic-audio",
        "--setenv", "XDG_RUNTIME_DIR", "/run/audio",
        "--setenv", "PULSE_RUNTIME_PATH", "/run/audio",
        "--setenv", "PULSE_STATE_PATH", "/run/audio",
    ]
    for path in Path(config["audio_closure"]).read_text().splitlines():
        command.extend(["--ro-bind", path, path])
    command.extend([
        "--", config["pulseaudio"], "-n", "--daemonize=no", "--use-pid-file=no",
        "--exit-idle-time=-1", "--disallow-module-loading", "--disallow-exit",
        "--disable-shm", "--high-priority=no", "--realtime=no", "--log-level=error",
        "-L", "module-pipe-sink sink_name=mosaic_output file=/run/audio/pcm rate=48000 channels=2 format=s16le",
        "-L", "module-suspend-on-idle timeout=3",
        "-L", "module-native-protocol-unix socket=/run/audio/native auth-anonymous=1",
    ])
    return command


@contextmanager
def playback_bridge(config, temporary, executable, host_socket):
    # The audio daemon can only write PCM to the FIFO. Only pacat, which
    # reads those samples, gets a connection to the user's sound server.
    with ExitStack() as stack:
        if host_socket.is_socket():
            audio = temporary / "audio"
            audio.mkdir(mode=0o700)
            (audio / "passwd").write_text(
                f"mosaic:x:{os.getuid()}:{os.getgid()}:Mosaic:/home/mosaic-audio:/bin/false\n"
            )
            pcm = audio / "pcm"
            socket = audio / "native"
            try:
                os.mkfifo(pcm, mode=0o600)
                daemon = subprocess.Popen(playback_daemon(config, audio), stdin=subprocess.DEVNULL)
                stack.callback(close_process, daemon)
                deadline = time.monotonic() + 3
                while not socket.is_socket():
                    if daemon.poll() is not None or time.monotonic() >= deadline:
                        raise RuntimeError("The private audio server did not start")
                    time.sleep(.025)
                descriptor = os.open(pcm, os.O_RDONLY | os.O_NONBLOCK)
                with os.fdopen(descriptor, "rb") as samples:
                    os.set_blocking(descriptor, True)
                    name = "".join(char for char in executable.stem if char.isprintable())[:100]
                    player = subprocess.Popen([
                        config["pacat"], "--playback", "--raw",
                        "--rate=48000", "--channels=2", "--format=s16le",
                        "--latency-msec=70", f"--server=unix:{host_socket}",
                        f"--client-name=Mosaic Windows · {name}",
                        f"--stream-name={name or 'Mosaic Windows'}",
                    ], stdin=samples)
                stack.callback(close_process, player)
            except (OSError, RuntimeError) as error:
                stack.close()
                socket.unlink(missing_ok=True)
                print(f"mosaic-umu-run: audio unavailable: {error}", file=sys.stderr)
        yield


def networked(command, network):
    # Bubblewrap holds the application until slirp has configured its network.
    # No networking descriptors survive into the Windows process.
    with ExitStack() as stack:
        def pipe():
            reader, writer = os.pipe()
            return (stack.enter_context(os.fdopen(reader, "rb")),
                    stack.enter_context(os.fdopen(writer, "wb")))

        info, info_out = pipe()
        gate, gate_out = pipe()
        signal, signal_out = pipe()
        shutdown, _shutdown_out = pipe()
        container = subprocess.Popen(
            [command[0], "--info-fd", str(info_out.fileno()), "--block-fd",
             str(gate.fileno()), *command[1:]],
            pass_fds=(info_out.fileno(), gate.fileno()),
        )
        stack.callback(close_process, container)
        info_out.close()
        gate.close()
        pid = json.loads(ready(info, 10, "Could not create Windows sandbox"))["child-pid"]
        # The namespace that owns the network can differ from the final
        # user namespace that Bubblewrap assigns to the Windows process.
        netns = os.open(f"/proc/{pid}/ns/net", os.O_RDONLY)
        stack.callback(os.close, netns)
        userns = fcntl.ioctl(netns, NS_GET_USERNS)
        stack.callback(os.close, userns)
        slirp = subprocess.Popen(
            [network, "--configure", "--disable-host-loopback", "--enable-seccomp",
             "--ready-fd", str(signal_out.fileno()), "--exit-fd", str(shutdown.fileno()),
             "--userns-path", f"/proc/self/fd/{userns}", "--netns-type", "path",
             f"/proc/self/fd/{netns}", "tap0"],
            pass_fds=(signal_out.fileno(), shutdown.fileno(), userns, netns),
        )
        stack.callback(close_process, slirp)
        signal_out.close()
        if ready(signal, 10, "Could not start sandbox networking") != b"1":
            raise RuntimeError("Sandbox networking did not initialize")
        gate_out.write(b"1")
        gate_out.close()
        return container.wait()


def sandbox_command(config, exe, share, writable, data, temporary, display):
    compatibility = config.get("compatibility", {}).get(exe.name.casefold(), {})
    user, group = os.getuid(), os.getgid()
    local_etc = temporary / "etc"
    (local_etc / "ssl/certs").mkdir(parents=True)
    (local_etc / "ssl/certs/ca-certificates.crt").symlink_to(Path(config["certs"]) / "ca-bundle.crt")
    (local_etc / "passwd").write_text(f"mosaic:x:{user}:{group}:Mosaic:/home/mosaic:/bin/sh\n")
    (local_etc / "group").write_text(f"mosaic:x:{group}:\n")
    (local_etc / "hosts").write_text("127.0.0.1 localhost\n::1 localhost\n")
    (local_etc / "resolv.conf").write_text("nameserver 10.0.2.3\n")
    (local_etc / "nsswitch.conf").write_text("passwd: files\ngroup: files\nhosts: files dns\n")
    (local_etc / "machine-id").write_text(data.name[:32] + "\n")

    command = [
        config["bubblewrap"],
        "--unshare-user", "--unshare-pid", "--unshare-ipc", "--unshare-net", "--unshare-uts",
        "--hostname", "mosaic-windows", "--new-session", "--die-with-parent",
        "--cap-drop", "ALL", "--clearenv", "--proc", "/proc", "--dev", "/dev",
        "--tmpfs", "/tmp", "--ro-bind", str(local_etc), "/etc",
        "--bind", str(data), "/data",
        "--dir", "/home/mosaic", "--perms", "0700", "--dir", "/run/mosaic",
        "--ro-bind", str(display), "/run/mosaic/wayland-0",
        "--ro-bind", config["runtime"], "/usr",
    ]
    for path in ("bin", "sbin", "lib", "lib32", "lib64"):
        command.extend(["--symlink", f"usr/{path}", f"/{path}"])
    for path in Path(config["closure"]).read_text().splitlines():
        command.extend(["--ro-bind", path, path])
    # Wine needs these sysfs entries to implement Windows CPU topology APIs.
    # Leave unrelated device paths and kernel controls outside the sandbox.
    topology = Path("/sys/devices/system")
    for pattern in ("cpu/online", "cpu/present", "cpu/cpu[0-9]*/topology",
                    "cpu/cpu[0-9]*/cache/index[0-9]*", "node/online",
                    "node/node[0-9]*/cpumap"):
        for path in topology.glob(pattern):
            command.extend(["--ro-bind-try", str(path), str(path)])
    program = Path("/program")
    if share is not None and exe.is_relative_to(share):
        command.extend(["--bind" if writable else "--ro-bind", str(share), str(program)])
        guest_exe = program / exe.relative_to(share)
    else:
        guest_exe = program / exe.name
        command.extend(["--ro-bind", str(exe), str(guest_exe)])
        if share is not None:
            command.extend(["--bind" if writable else "--ro-bind", str(share), "/shared"])

    env = {
        "HOME": "/home/mosaic",
        "USER": "mosaic",
        "PATH": "/usr/bin:/usr/sbin",
        "LANG": "C.UTF-8",
        "SSL_CERT_FILE": "/etc/ssl/certs/ca-certificates.crt",
        "FONTCONFIG_PATH": "/usr/etc/fonts",
        "XDG_DATA_HOME": "/home/mosaic/.local/share",
        "XDG_CACHE_HOME": "/data/cache",
        "XDG_CONFIG_HOME": "/data/config",
        "XDG_RUNTIME_DIR": "/run/mosaic",
        "WAYLAND_DISPLAY": "wayland-0",
        "SteamAppId": "0",
        "SteamGameId": "0",
        "UMU_ID": "umu-default",
        "STEAM_COMPAT_APP_ID": "0",
        "STEAM_COMPAT_CLIENT_INSTALL_PATH": "/home/mosaic",
        "STEAM_COMPAT_DATA_PATH": "/data",
        "STEAM_COMPAT_INSTALL_PATH": str(guest_exe.parent),
        "PROTON_USE_WINED3D": "1",
    }
    if compatibility.get("xwayland"):
        # Cage assigns DISPLAY after the launcher clears the host value.
        display_name = os.environ.get("DISPLAY", "")
        number = display_name[1:]
        if not display_name.startswith(":") or not number.isascii() or not number.isdigit():
            raise RuntimeError("Cage did not provide a private Xwayland display")
        socket = Path(f"/tmp/.X11-unix/X{number}")
        if not socket.is_socket():
            raise RuntimeError("The private Xwayland socket could not be opened")
        command.extend(["--ro-bind", str(socket), str(socket)])
        env["DISPLAY"] = display_name
        env["LIBGL_ALWAYS_SOFTWARE"] = "1"
    else:
        env["PROTON_ENABLE_WAYLAND"] = "1"
    if compatibility.get("java_tcp_loopback"):
        # JBR 17 can crash after connecting a Wine Unix socket. A missing
        # socket directory makes its selector choose the built-in TCP fallback.
        env["JAVA_TOOL_OPTIONS"] = r"-Djdk.net.unixdomain.tmpdir=C:\mosaic-no-unix-sockets"
    audio = temporary / "audio/native"
    if audio.is_socket():
        command.extend(["--ro-bind", str(audio), "/run/mosaic/audio"])
        env["PULSE_SERVER"] = "unix:/run/mosaic/audio"
    for key, value in env.items():
        command.extend(["--setenv", key, value])
    command.extend(["--chdir", str(guest_exe.parent), "--", "/usr/bin/python3.13",
                    f"{config['proton']}/proton", "run", str(guest_exe)])
    return command


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("config", type=Path)
    parser.add_argument("--display-worker", type=Path, help=argparse.SUPPRESS)
    grants = parser.add_mutually_exclusive_group()
    grants.add_argument("--read-only", type=Path)
    grants.add_argument("--read-write", type=Path)
    parser.add_argument("executable", type=Path)
    args = parser.parse_args()
    if os.getuid() == 0:
        raise ValueError("Launch Windows applications as a regular user")

    config = json.loads(args.config.read_text())
    exe = args.executable.resolve(strict=True)
    if not exe.is_file() or exe.suffix.lower() != ".exe":
        raise ValueError("Choose a local .exe file")
    share = args.read_write or args.read_only
    if share is not None:
        share = share.resolve(strict=True)
        if not share.is_dir() or share == Path("/") or share.parts[1] in {"dev", "proc", "sys", "run", "nix"}:
            raise ValueError("Choose a specific directory to share")

    state = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    root = private_dir(state / "mosaic-shell/windows-sandbox")
    if share is not None and (share == root or share in root.parents or root in share.parents):
        raise ValueError("Choose a directory outside the Windows application data")
    if args.display_worker is not None:
        display = Path(os.environ["XDG_RUNTIME_DIR"]) / os.environ["WAYLAND_DISPLAY"]
        if display.parent != args.display_worker or not display.is_socket():
            raise ValueError("The private Wayland display could not be opened")
        key = hashlib.sha256(os.fsencode(exe)).hexdigest()
        lock_path = private_dir(root / ".locks") / key
        # Keep the lock outside /data and keep its inode after release. The
        # display worker owns it until networking and the sandbox have exited.
        with os.fdopen(os.open(lock_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600), "rb") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise RuntimeError("This Windows application is already running") from error
            app = private_dir(root / key)
            command = sandbox_command(config, exe, share, args.read_write is not None,
                                      app, args.display_worker, display)
            return networked(command, config["network"])

    host_socket = Path(os.environ["XDG_RUNTIME_DIR"]) / os.environ["WAYLAND_DISPLAY"]
    if not host_socket.is_socket():
        raise ValueError("A Wayland session is required")
    with tempfile.TemporaryDirectory(prefix="mosaic-windows-", dir=os.environ["XDG_RUNTIME_DIR"]) as path:
        env = dict(os.environ, XDG_RUNTIME_DIR=path, WAYLAND_DISPLAY=str(host_socket),
                   WLR_BACKENDS="wayland", WLR_RENDERER="pixman")
        env.pop("WAYLAND_SOCKET", None)
        env.pop("DISPLAY", None)
        env.pop("XAUTHORITY", None)
        command = [config["compositor"], "--", sys.executable, __file__,
                   str(args.config), "--display-worker", path]
        if share is not None:
            command.extend(["--read-write" if args.read_write else "--read-only", str(share)])
        command.extend(["--", str(exe)])
        host_audio = Path(os.environ["XDG_RUNTIME_DIR"]) / "pulse/native"
        with playback_bridge(config, Path(path), exe, host_audio):
            return subprocess.run(command, env=env, check=False).returncode


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, ValueError, KeyError) as error:
        print(f"mosaic-umu-run: {error}", file=sys.stderr)
        raise SystemExit(1)
