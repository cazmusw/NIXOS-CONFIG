# Mosaic Windows runtime

Mosaic Files routes EXE, MSI, MSP, LNK, REG, BAT and CMD to the separate, unprivileged
Mosaic Windows UI when the v1 runtime and frontend are both installed. Settings →
Applications → Windows applications opens the catalog. Registration, discovery and the
original installer run outside the GTK process. The ordinary Wine account is **not**
a sandbox: open only applications you trust. No automatic multi-runner retries.

The system wrapper selects Wineland 11.0-20261226 (general x86_64, not v3),
GE-Proton when it is unavailable before starting, Wine Stable or opt-in Wine Staging.
The official archive SHA-256 was checked against the downloaded 356,614,076-byte
artifact. Its toolmanifest declares Steam Runtime app 4183110; UMU may download
the appropriate runtime on first use. A downloaded package is not evidence that
it runs on a particular GPU. Wine/Mono special cases for LoliLand and Claude Setup
are preserved. The updater requires a reviewed change plus a normal Nix rebuild;
Mosaic never rebuilds or activates the host as part of file activation.

## Storage, recovery and boundaries

User data lives under the absolute XDG data home in `mosaic/windows/`. SQLite
contains permanent application and environment UUIDs. Moving an unchanged file
on the same filesystem retains its identity; a copy to another device can explicitly
reuse its existing environment. Legacy hash-named directories are imported in place
on request. New environments are not keyed by installer paths. Installed files
inside a registered C: drive select that environment automatically. Multiple programs
can share an environment. Opaque UUID desktop entries never embed registry commands.
The library reads Wine's uninstall registry and local Start Menu/Desktop links;
links with arguments, UNC paths and relative/unverified targets are not imported.
Installers without a trusted discovered executable are reported as needing discovery.
The original file can be deleted after its installed entry is registered.

Only a recognized local uninstall executable or canonical MSI product command is
eligible for uninstall. Close the running application first. A successful process
exit alone never claims removal of a still-present program. Leftover cleanup only
offers the unique **unchanged known executable** under Program Files after native
uninstall; size, digest, links and mount identities are rechecked. It is
moved to backups, never recursively deleted. Environment retirement requires
confirmation, no active environment lock, and no other registered active application.
It moves a single private environment to backups and refuses all legacy prefixes.
Keep a backup before using any third-party uninstaller; its behavior cannot be
constrained by a compatibility prefix.

The bounded catalog event log records requested operations and results. Available
compatibility controls include runner, display, logging, DXVK/VKD3D defaults or
disabling, plus validated argv/env/cwd/virtual desktop via the typed backend. The
UI does not claim per-app Wine registry isolation for Windows version/DPI, hardware
verification, a complete inventory of every helper or installer format, a full MSI
database parser, comprehensive uninstall cleanup, or independently retained old Nix
generations. Do not remove Nix generations needed by an application.

## Evidence and operator checks

Run `python3 -m unittest discover -s tests -p 'test_mosaic_windows*.py'` and
`python3 -m unittest discover -s tests -p test_proton_launch.py` as a regular user.
Lifecycle tests use fake scoped runners and synthetic PE/registry/LNK/MSI fixtures;
they never run a downloaded installer. The pinned Nix expressions can be evaluated
without running a system switch. Before deploying, independently check the final
flake integration, real Wine/UMU/Steam Runtime startup, Wayland/XWayland, GPU and
interactive workflows on a disposable authorized host.

References: [Wineland release](https://github.com/nanomatters/proton-salkim/releases/tag/wineland-11.0-20261226),
[UMU runtime usage](https://github.com/Open-Wine-Components/umu-launcher),
[Windows installer records](https://learn.microsoft.com/en-us/windows/win32/msi/uninstall-registry-key),
[Shell Link LinkInfo](https://learn.microsoft.com/en-us/openspecs/windows_protocols/ms-shllink/6813269d-0cc8-4be2-933f-e96e8e3412dc),
[desktop Exec handling](https://specifications.freedesktop.org/desktop-entry/latest/exec-variables.html).

