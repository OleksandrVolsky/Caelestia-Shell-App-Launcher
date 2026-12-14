# Caelestia App Grid

A standalone Python and GTK4 application launcher for Hyprland. It uses
layer-shell to display a centered widget over the desktop.

The launcher uses a Caelestia Lua hook and a user-owned Wayland layer.
It keeps the existing panel configuration and stores app folders separately.

## Screenshots

![Centered four-column app grid with language, Favorites and New folder controls](docs/screenshots/app-grid.png)

<details>
<summary>Search results for “te”</summary>

![Telegram and Text Editor appear first for the query “te”](docs/screenshots/search.png)

</details>

## Official Caelestia repositories

- [Caelestia Shell](https://github.com/caelestia-dots/shell) provides the desktop shell and its widgets.
- [Caelestia Dotfiles](https://github.com/caelestia-dots/caelestia) contains the desktop configuration and installation guide.
- [Caelestia CLI](https://github.com/caelestia-dots/cli) provides command-line controls for Caelestia.

## Project layout

```text
Caelestia-Shell-App-Launcher/
├── install.sh               # Install from a checkout or GitHub
├── LICENSE                  # MIT license
├── docs/screenshots/        # README images
├── main.py                  # Launcher UI, search and folders
├── src/
│   ├── install.py           # Installation and backup logic
│   ├── languages.json      # Launcher translations
│   ├── instance.py          # Single instance and Unix socket
│   └── styles/
│       ├── variables.css    # Colors, opacity, sizes and fonts
│       └── style.css        # Component styles
├── config/bindings.lua      # Shortcuts and layer blur
├── bin/
│   ├── check                # Offline tests and dependency checks
│   ├── package              # Build and test the distribution archive
│   ├── enable.sh            # Enable App Grid
│   ├── disable.sh           # Restore the default bindings
│   ├── switch               # Shared on/off implementation
│   └── restart-and-check    # Restart and verify the layer
├── tests/test_launcher.py   # Tests without a graphical session
├── state/enabled            # Optional activation flag
└── backups/                 # Local snapshots excluded from Git
```

## Install from GitHub

Run as your desktop user without sudo. This project targets the Lua version of
Caelestia on Hyprland. Install Git, Python at `/usr/bin/python`, PyGObject,
Pycairo, GTK4 with CSS variable support and gtk4-layer-shell first.

```sh
git clone --depth 1 https://github.com/OleksandrVolsky/Caelestia-Shell-App-Launcher.git
cd Caelestia-Shell-App-Launcher
./install.sh
```

For a standalone copy of the installer, download it to a new directory.
The `--github` option clones the main branch into a temporary directory.

```sh
curl -fL https://raw.githubusercontent.com/OleksandrVolsky/Caelestia-Shell-App-Launcher/main/install.sh -o install.sh
sh install.sh --github
```

From an extracted release, use `sh install.sh` without arguments. To update a
checkout, run `git pull --ff-only` and then `./install.sh`.

The installer checks dependencies and CSS, copies the release files into
`~/.config/caelestia/Caelestia-Shell-App-Launcher`, and adds the bindings
to `~/.config/caelestia/hypr-user.lua` once. It preserves existing
`src/styles/variables.css`, app folders, favorites and language settings.
Files being replaced are backed up in `backups/install-*` under the installation.
The installer enables the widget on each run and requests a restart in Hyprland.
Outside a running session, run these commands after signing in.

```sh
cd ~/.config/caelestia/Caelestia-Shell-App-Launcher
./bin/restart-and-check
```

## Enable or disable

Run `./bin/enable.sh` from the installed directory to re-enable the bindings.

The restart script checks the new files and compositor connection before
stopping the previous instance. It reloads Hyprland, starts the widget and
verifies its process version, layer namespace and absence from regular windows.
The script also recognizes the older `app-grid` installation path.

To restore the original bindings, close the launcher and run `./bin/disable.sh`.
Both scripts request a Hyprland reload. If the compositor is unavailable,
the selected mode takes effect on the next reload or login.
The original `bin/switch on` and `bin/switch off` commands remain available.
Remove the Lua hook before deleting the installation directory. Your folders,
favorites and language preference remain in the separate data directory.

## Language

Click the language code in the toolbar (initially **EN**) and choose a language
by its native name. The interface updates immediately and remembers your choice.
Ukrainian and all 24 official EU languages are available offline. The choice
affects launcher controls only. System messages and app-provided actions can
remain in their original language.

## Controls

- Double-tap Super within 400 ms or press Super+A to toggle the launcher.
- Press Super+Ctrl+Space to open the default Caelestia launcher.
- Search receives focus every time the launcher opens. Type immediately.
  Clicking elsewhere releases focus without clearing the query. Typing again
  returns focus to search and appends the first character to the existing query.
- Enter in search launches the first matching app. Press any arrow to select the first tile.
  Use Shift+Left or Shift+Right to select text in the search field.
- Use the arrow keys to navigate tiles. Up from the first row returns to search.
  Enter or keypad Enter launches the selected app or opens the selected folder.
- Tab and Shift+Tab move between controls.
- Right-click a tile or press Menu or Shift+F10 to open its context menu.
- Escape clears search, leaves a folder or closes the launcher.
- Clicking outside the panel closes it without passing the click to the app behind it.
- Choose **New folder** or drag one app onto another to create a folder.
- Drag an app onto a folder or use **Move to** in the context menu.
- Right-click a folder to rename or ungroup it. Ungrouping keeps the apps.
- Choose **Add to favorites** to mark an app with a star.

Search includes apps inside folders. Exact names and name prefixes come first,
followed by other name matches, desktop IDs and descriptions. You can split
a name into words or type its words in a different order.
The launcher requests English names and actions from desktop entries. Apps
without English metadata use their default names. Custom folder names and
the language settings of launched apps are preserved.

## Appearance and sizing

Edit `src/styles/variables.css` to customize the panel.

- The dark panel uses 0.88 opacity, a soft shadow and a thin translucent outline.
- App icons use 64 × 64 px without a background. Only folder previews have a tinted background.
- Each button is centered in its column. Adjust its 128 × 124 px target with `--tile-width` and `--tile-height`.
- The grid has up to four columns, 36 px between rows and 10 px between icons and labels.
- Centered labels use up to two lines with an ellipsis. Tooltips and accessible
  names provide the full title. Labels have no separate background.
- `--label-offset-y` and `--search-text-offset-y` shift the respective text down by 1 px.
- The centered panel fits within 1000 × 680 logical pixels with 16 px of screen
  margin on each side. GDK handles display scaling. Narrow panels hide header
  button text while retaining icons and accessible names.

The [Hyprland layer rule](https://wiki.hypr.land/configuring/core/rules/layer-rules/)
in `config/bindings.lua` targets `caelestia-app-grid`. The setting
`ignore_alpha = 0.25` excludes the transparent area around the panel.
Blur radius and intensity follow the existing Hyprland settings.

Reopen the launcher to reload CSS and sizes. After changing Python or Lua,
run `bin/restart-and-check`. Use integer pixel values for geometry read by
Python and unitless integers for column, line and character counts. These
values cannot use `calc()`, percentages, `var()` or media queries.
Other styles follow GTK CSS syntax.

## Data and dependencies

- Language, folders and favorites are stored in `~/.local/share/caelestia-app-grid/layout.json`.
- The startup log is in `~/.local/state/caelestia-app-grid/widget.log`.
- IPC files live in `$XDG_RUNTIME_DIR/caelestia-app-grid/`.
- Dependencies include Python, PyGObject, Pycairo, GTK4 with CSS variables,
  gtk4-layer-shell and Hyprland on Wayland.

If the layout is damaged, the launcher opens with defaults. On the first
edit it preserves the original bytes as `layout.invalid-*.json` next to
`layout.json`. Close the launcher before restoring a known good copy and
restart it with `bin/restart-and-check`.

## Packaging

Run `./bin/package` with GNU tar and sha256sum available. The script builds
an archive from an explicit file list and tests the extracted copy with an
empty home directory. Local settings, backups and Git history stay out of the archive.

```sh
cd dist
sha256sum -c Caelestia-Shell-App-Launcher.tar.gz.sha256
```

## Tests

```sh
cd ~/.config/caelestia/Caelestia-Shell-App-Launcher
./bin/check
```

The tests cover CSS parsing, sizing, search focus, text rendering, folders,
favorites, Unicode queries, long names, empty results, 1,500 apps and panel
geometry from 480 × 640 to 3840 × 2160 logical pixels.

Before distributing a build, run the following checks in a live Hyprland session.

1. Check that Super+A and double Super toggle a single centered layer.
2. Type a query, move between results with the arrow keys and launch with Enter.
3. Check pointer highlights, scrolling, long context menus and folder previews.
4. Create a temporary folder by dragging two apps, then ungroup it.
5. Change language, reopen the launcher and confirm the saved selection.
6. Verify the stock launcher with Super+Ctrl+Space and inspect the startup log.

## License

Caelestia App Grid is available under the [MIT License](LICENSE).
Third-party icons, logos and wallpaper shown in the screenshots belong to
their respective owners.
