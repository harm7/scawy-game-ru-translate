# scawy-game-ru-translate

Unofficial Russian localization for Scawy Game on Steam, app **4992660**, build **27675280**. The installer adds **Русский** to the game's language picker using 1,170 main game strings and 1,361 Christmas DLC strings when the DLC is installed. It builds the Unity bundles from the player's Steam files and keeps Ukrainian and the other original languages available.

## Install the translation

1. Close Scawy Game and wait for Steam to finish any update or verification.
2. Download the matching GUI installer from **Releases**.
3. Launch it. It checks Steam's default and additional libraries. If it misses your installation, select **Browse** and choose the folder containing `The_Scariest_Game_Ever.exe`. In Steam, **Manage > Browse local files** opens that folder.
4. Select **Install Russian**, then launch the game and choose **Русский** in **Settings > Game > Language**.

| Installer suffix | Target |
| --- | --- |
| `windows-x86_64.exe` | Windows Steam installation |
| `linux-x86_64` | Linux Steam using the Windows depot through Proton. Run `chmod +x` on the downloaded file before launching it. |
| `macos-x86_64.zip` | Intel Mac. Use a Windows Steam installation inside a CrossOver, Whisky, or Wine bottle. The game's [Steam listing](https://store.steampowered.com/app/4992660/Scawy_Game/#app_sys_req) lists Windows as the game platform. |
| Apple Silicon (macOS ARM64) | Temporarily unavailable. |

The installers are portable and use the current user's file permissions. The Windows executable has no publisher certificate, and the Mac app is ad-hoc signed without notarization. System policy can require approval or block these binaries. You can also run the source with an installed Python and Tk runtime.

**Remove Russian** restores the stock catalog and removes installer-managed Russian bundles. If **Русский** is the saved game language, removal resets it to English. Other language choices and saves are preserved. When running Windows Steam in a Wine bottle, close the bottle before removing Russian so the installer can update its registry. **Install Russian** leaves an existing matching installation in place. Steam Verify or an update can replace the catalog. If Steam stays on the supported build, install again to reapply the locale.

## Translation and source

Edit the `russian` column in `scawy-game-english-to-russian.csv` and `scawy-game-christmas-english-to-russian.csv`. Import `id` as text in spreadsheet editors to preserve every digit. Keep the table names, IDs, English strings, placeholders, rich-text tags, and line breaks. A rebuild includes both current CSVs without newline conversion.

The GUI and CLI share the same backend. The installer checks the stock catalog fingerprint, then maps the translation by table, exact ID, and English text. It builds four base bundles and one additional bundle when Christmas is installed, then switches the catalog atomically after the bundles are ready. If you install Christmas later, run the installer again. The catalog backup and generation records live in `StreamingAssets/aa/.scawy-russian`. Installation targets the verified Steam build and preserves saves and Steam preferences.

    uv sync --locked --python 3.12
    uv run --locked python -m scawy_installer
    uv run --locked python -m unittest discover -s tests
    uv run --locked python scripts/build.py

Pass `detect`, `status`, `install`, `uninstall`, or `validate-translation` to the module for command-line operation. Add `--game-dir "/path/to/Scawy Game"` to select an installation explicitly. Builds run on their target OS and write to `dist/release/`.

## GitHub Releases

The [workflow](.github/workflows/installers.yml) tests and builds Windows x64, Linux x64, and Intel macOS. A matching version tag such as `v1.0.0` attaches those three installers and their SHA-256 checksums to a GitHub Release. Compiled files stay outside Git history.

To connect this local repo, create an empty private repository on GitHub, then sign in to GitHub CLI on the build machine using the browser flow. Include the `workflow` scope so Git can push the Actions file.

    gh auth login --hostname github.com --web --git-protocol https --scopes workflow
    gh auth setup-git

Share the GitHub repository URL after you finish browser authorization. The account needs write access to the repository and permission to run Actions. The workflow uses GitHub's repository token to create the release. See the [GitHub CLI login guide](https://cli.github.com/manual/gh_auth_login) and [GitHub Releases documentation](https://docs.github.com/en/repositories/releasing-projects-on-github/managing-releases-in-a-repository).
