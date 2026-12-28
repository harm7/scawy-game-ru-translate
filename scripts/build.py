"""Build a portable native release asset on the current platform."""

from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tomllib
import _tkinter

ROOT = Path(__file__).resolve().parent.parent
NAME = 'Scawy-Russian-Installer'


def main():
    config = tomllib.loads((ROOT / 'pyproject.toml').read_text())
    version = config['project']['version']
    operating_system = {'win32': 'windows', 'darwin': 'macos', 'linux': 'linux'}[sys.platform]
    machine = platform.machine().lower()
    arch = {'amd64': 'x86_64', 'aarch64': 'arm64'}.get(machine, machine)
    target = f'{NAME}-{version}-{operating_system}-{arch}'
    work = ROOT / 'build'
    dist = ROOT / 'dist'
    release = dist / 'release'
    release.mkdir(parents=True, exist_ok=True)
    arguments = [
        sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean', '--name', NAME,
        '--workpath', str(work / 'pyinstaller'), '--specpath', str(work),
        '--distpath', str(dist / 'native'), '--paths', str(ROOT),
        '--collect-data', 'UnityPy',
        '--add-data', f'{ROOT / "scawy-game-english-to-russian.csv"}:.',
        '--add-data', f'{ROOT / "scawy-game-christmas-english-to-russian.csv"}:.',
    ]
    if sys.platform == 'darwin':
        arguments += ['--windowed', '--onedir', '--osx-bundle-identifier', 'io.scawy.russian-installer']
    else:
        arguments.append('--onefile')
        if sys.platform == 'win32':
            arguments.append('--windowed')
        if sys.platform == 'linux':
            # Standalone Python distributions can keep Tcl/Tk outside the
            # linker search path that PyInstaller uses for dependency analysis.
            library_dir = Path(sys.base_prefix) / 'lib'
            for pattern in (
                f'libtcl{_tkinter.TCL_VERSION}.so*',
                f'libtk{_tkinter.TK_VERSION}.so*',
                f'libtcl{_tkinter.TCL_VERSION.split(".")[0]}tk{_tkinter.TK_VERSION}.so*',
            ):
                for library in sorted(library_dir.glob(pattern)):
                    arguments.extend(('--add-binary', f'{library}:.'))
    subprocess.run([*arguments, str(ROOT / 'scawy_installer/__main__.py')], cwd=ROOT, check=True)
    native = dist / 'native'
    if sys.platform == 'darwin':
        app = native / f'{NAME}.app'
        executable = app / 'Contents/MacOS' / NAME
        artifact = release / f'{target}.zip'
        artifact.unlink(missing_ok=True)
        subprocess.run(['ditto', '-c', '-k', '--sequesterRsrc', '--keepParent', str(app), str(artifact)], check=True)
    else:
        executable = native / (NAME + ('.exe' if sys.platform == 'win32' else ''))
        artifact = release / (target + executable.suffix)
        shutil.copy2(executable, artifact)
    subprocess.run([str(executable), 'validate-translation'], check=True)
    subprocess.run([str(executable), 'check-gui'], check=True)
    print(artifact)


if __name__ == '__main__':
    main()
