"""Install the checked-out launcher for the current user."""
from pathlib import Path
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
NAME = 'Caelestia-Shell-App-Launcher'
HOOK = '''
-- Caelestia-Shell-App-Launcher
do
    local grid = os.getenv("HOME") .. "/.config/caelestia/Caelestia-Shell-App-Launcher/config/bindings.lua"
    local bindings = io.open(grid, "r")
    if bindings then
        bindings:close()
        dofile(grid)
    end
end
'''


def hook_contents(original):
    # Recognize both the original grid_dir hook and the guarded README example.
    active = '\n'.join(line.split('--', 1)[0] for line in original.splitlines())
    for line in active.splitlines():
        if not re.search(r'\bdofile\s*\(', line):
            continue
        if NAME + '/config/bindings.lua' in line:
            return original
        if NAME in active and (re.search(r'dofile\s*\(\s*grid\s*\)', line)
                               or ('grid_dir' in line and 'config/bindings.lua' in line)):
            return original
    return original + HOOK


def replace_file(source, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        staged = Path(tmp) / 'new'
        shutil.copy2(source, staged)
        os.replace(staged, target)


def install():
    config = Path.home() / '.config/caelestia'
    dest = config / NAME
    hook = (config / 'hypr-user.lua').resolve()
    original = hook.read_bytes().decode() if hook.exists() else ''
    updated = hook_contents(original)
    files = (ROOT / 'config/release-files.txt').read_text().splitlines()
    for item in files:
        path = Path(item)
        if path.is_absolute() or '..' in path.parts or not (ROOT / path).is_file():
            sys.exit(f'Invalid or missing release file: {item}')
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp) / NAME
        for item in files:
            source = ROOT / item
            target = dest / item
            if target.resolve() != dest.resolve() / item:
                sys.exit(f'Cannot overwrite a linked file: {target}')
            if item == 'src/styles/variables.css' and target.is_file():
                source = target
            candidate = stage / item
            candidate.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, candidate)
            candidate.chmod(0o755 if item.startswith('bin/') or item == 'install.sh' else 0o644)
        new_hook = Path(tmp) / 'hypr-user.lua'
        new_hook.write_bytes(updated.encode())
        new_hook.chmod(hook.stat().st_mode & 0o777 if hook.exists() else 0o600)
        if shutil.which('luac'):
            for lua in (new_hook, stage / 'config/bindings.lua'):
                subprocess.run(['luac', '-p', lua], check=True)
        subprocess.run([sys.executable, '-B', str(stage / 'main.py'), '--check'], check=True)

        changes = []
        for item in files:
            target = dest / item
            if (not target.exists() or target.read_bytes() != (stage / item).read_bytes()
                    or ((item.startswith('bin/') or item == 'install.sh') and not os.access(target, os.X_OK))):
                changes.append((stage / item, target, Path(NAME) / item))
        if original != updated:
            changes.append((new_hook, hook, Path('hypr-user.lua')))
        enabled = dest / 'state/enabled'
        if not enabled.exists():
            flag = Path(tmp) / 'enabled'
            flag.touch()
            changes.append((flag, enabled, Path(NAME) / 'state/enabled'))

        backups = dest / 'backups'
        backup = None
        applied = []
        try:
            for source, target, relative in changes:
                saved = None
                if target.exists():
                    if backup is None:
                        backups.mkdir(parents=True, exist_ok=True)
                        backup = Path(tempfile.mkdtemp(prefix='install-', dir=backups))
                        print(f'Backup: {backup}')
                    saved = backup / relative
                    saved.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(target, saved)
                replace_file(source, target)
                applied.append((target, saved))
        except OSError:
            for target, saved in reversed(applied):
                if saved is None:
                    target.unlink(missing_ok=True)
                else:
                    replace_file(saved, target)
            raise
    print(f'Installed and enabled: {dest}', flush=True)
    if shutil.which('hyprctl') and os.environ.get('HYPRLAND_INSTANCE_SIGNATURE'):
        subprocess.run([str(dest / 'bin/restart-and-check')], check=True)
    else:
        print(f'In a Hyprland terminal, run {dest}/bin/restart-and-check')


if __name__ == '__main__':
    try:
        install()
    except (OSError, UnicodeError, subprocess.CalledProcessError) as error:
        sys.exit(f'Installation or startup failed: {error}')
