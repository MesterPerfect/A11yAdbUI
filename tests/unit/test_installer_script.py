"""Unit tests validating Inno Setup script structure, shortcuts, and uninstall behavior."""

from pathlib import Path


def test_inno_setup_script_structure() -> None:
    """Verify installer/A11yAdbUI.iss exists and contains all required configuration sections."""
    repo_root = Path(__file__).resolve().parents[2]
    iss_file = repo_root / "installer" / "A11yAdbUI.iss"
    assert iss_file.is_file(), "installer/A11yAdbUI.iss must exist"

    content = iss_file.read_text(encoding="utf-8")

    # 1. App metadata
    assert '#define MyAppName "A11yAdbUI"' in content
    assert '#define MyAppVersion "1.0.0"' in content
    assert '#define MyAppURL "https://github.com/MesterPerfect/A11yAdbUI"' in content
    assert '#define MyPublisherURL "https://tecwindow.net"' in content
    assert "AppPublisherURL={#MyPublisherURL}" in content
    assert "AppSupportURL={#MyAppURL}/issues" in content
    assert "AppUpdatesURL={#MyAppURL}/releases" in content
    assert "DefaultDirName={autopf}\\tecwindow\\{#MyAppName}" in content
    assert "DefaultGroupName=tecwindow\\{#MyAppName}" in content
    assert "OutputDir=..\\dist\\installer" in content
    assert "OutputBaseFilename=A11yAdbUI_Windows_Installer_v{#MyAppVersion}" in content

    # 2. Multilingual support (en and ar)
    assert "[Languages]" in content
    assert 'Name: "en"; MessagesFile: "compiler:Default.isl"' in content
    assert 'Name: "ar"; MessagesFile: "compiler:Languages\\Arabic.isl"' in content
    assert "en.CreateDesktopShortcut=" in content
    assert "ar.CreateDesktopShortcut=" in content
    assert "en.CreateStartMenuFolder=" in content
    assert "ar.CreateStartMenuFolder=" in content
    assert "en.UserGuide=" in content
    assert "ar.UserGuide=" in content

    # 3. Tasks configuration
    assert "[Tasks]" in content
    assert 'Name: "desktopicon"; Description: "{cm:CreateDesktopShortcut}"' in content
    assert 'Name: "startmenufolder"; Description: "{cm:CreateStartMenuFolder}"' in content

    # 4. Desktop and Start Menu Shortcuts
    assert "[Icons]" in content
    app_icon = (
        'Name: "{group}\\{#MyAppName}"; Filename: "{app}\\{#MyAppExeName}"; Tasks: startmenufolder'
    )
    assert app_icon in content
    user_guide_en_icon = (
        'Name: "{group}\\{cm:UserGuide}"; '
        'Filename: "{app}\\docs\\user_guide_en.html"; Tasks: startmenufolder; Languages: en'
    )
    assert user_guide_en_icon in content
    user_guide_ar_icon = (
        'Name: "{group}\\{cm:UserGuide}"; '
        'Filename: "{app}\\docs\\user_guide_ar.html"; Tasks: startmenufolder; Languages: ar'
    )
    assert user_guide_ar_icon in content
    assert "OpenAppDir" not in content
    uninstall_icon = (
        'Name: "{group}\\{cm:UninstallProgram,{#MyAppName}}"; '
        'Filename: "{uninstallexe}"; Tasks: startmenufolder'
    )
    assert uninstall_icon in content
    desktop_icon = (
        'Name: "{autodesktop}\\{#MyAppName}"; '
        'Filename: "{app}\\{#MyAppExeName}"; Tasks: desktopicon'
    )
    assert desktop_icon in content

    # 5. Post-install actions
    assert "[Run]" in content
    launch_run = (
        'Filename: "{app}\\{#MyAppExeName}"; Description: "{cm:LaunchProgram}"; '
        "Flags: postinstall nowait skipifsilent"
    )
    assert f"{launch_run}\n" in content
    website_run = (
        'Filename: "{#MyPublisherURL}"; Description: "{cm:VisitWebsite}"; '
        "Flags: postinstall shellexec skipifsilent unchecked"
    )
    assert website_run in content

    # 6. Language persistence to user settings
    assert "procedure PersistSelectedLanguage" in content
    assert "tecwindow\\a11yAdbUI\\config" in content
    assert "settings.json" in content
    assert "ActiveLanguage" in content

    # 7. Uninstaller settings checkbox and targeted removal
    assert "CreateCustomForm" in content
    assert "function InitializeUninstall(): Boolean;" in content
    assert "RemoveSettings" in content
    assert "ShouldRemoveSettings" in content
    assert "DelTree(AppDataDir, True, True, True);" in content
    assert "ExpandConstant('{userappdata}\\tecwindow\\a11yAdbUI')" in content
    assert "ExpandConstant('{userappdata}\\tecwindow')" in content


def test_distribution_contains_required_languages() -> None:
    """Verify source languages and built distribution contain ar and en packages."""
    repo_root = Path(__file__).resolve().parents[2]
    source_langs = repo_root / "languages"

    assert (source_langs / "en" / "language.json").is_file()
    assert (source_langs / "ar" / "language.json").is_file()
    assert (source_langs / "en" / "a11yadbui.po").is_file()
    assert (source_langs / "ar" / "a11yadbui.po").is_file()
    assert (source_langs / "a11yadbui.pot").is_file()

    dist_langs = repo_root / "dist" / "A11yAdbUI" / "languages"
    if dist_langs.is_dir():
        assert (dist_langs / "en" / "language.json").is_file()
        assert (dist_langs / "ar" / "language.json").is_file()
        assert (dist_langs / "en" / "a11yadbui.po").is_file()
        assert (dist_langs / "ar" / "a11yadbui.po").is_file()


def test_compiled_installer_produced() -> None:
    """Verify Inno Setup installer executable is created in dist/installer."""
    from a11yadbui import __version__

    repo_root = Path(__file__).resolve().parents[2]
    installer_exe = (
        repo_root / "dist" / "installer" / f"A11yAdbUI_Windows_Installer_v{__version__}.exe"
    )
    if installer_exe.is_file():
        assert installer_exe.stat().st_size > 1_000_000


def test_version_has_single_source_of_truth() -> None:
    """Installer, setup.py and pyproject must derive the version from __version__."""
    import re

    from a11yadbui import __version__

    repo_root = Path(__file__).resolve().parents[2]
    iss = (repo_root / "installer" / "A11yAdbUI.iss").read_text(encoding="utf-8")
    # The installer default must match, and CI must be able to override it.
    assert "#ifndef MyAppVersion" in iss
    assert f'#define MyAppVersion "{__version__}"' in iss

    pyproject = (repo_root / "pyproject.toml").read_text(encoding="utf-8")
    assert 'dynamic = ["version"]' in pyproject
    assert not re.search(r'^version\s*=\s*"', pyproject, re.M)

    setup_py = (repo_root / "setup.py").read_text(encoding="utf-8")
    assert "version=_read_version()" in setup_py


def test_installer_persists_selected_language_safely() -> None:
    """Installer must set the selected wizard language in settings.json without corrupting it."""
    repo_root = Path(__file__).resolve().parents[2]
    iss = (repo_root / "installer" / "A11yAdbUI.iss").read_text(encoding="utf-8")
    body = iss[iss.index("procedure PersistSelectedLanguage") :]
    body = body[: body.index("end;\n\nprocedure") if "end;\n\nprocedure" in body else len(body)]
    assert "LoadStringFromFile(ConfigFile, RawJson)" in body
    assert "SaveStringToFile(ConfigFile," in body
    assert "SaveStringsToFile" not in body
    assert "PersistSelectedLanguage(ActiveLanguage);" in iss
