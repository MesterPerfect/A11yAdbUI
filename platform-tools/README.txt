# Android SDK Platform-Tools (ADB) Directory

Place the Android SDK platform-tools files for the platform you are building on
here if you wish to bundle ADB with A11yAdbUI:

Windows:
- adb.exe
- AdbWinApi.dll
- AdbWinUsbApi.dll
- (and any associated files / NOTICE)

Linux and macOS:
- adb (must be executable: chmod +x platform-tools/adb)
- (and any associated files / NOTICE)

Download the matching package from
https://developer.android.com/tools/releases/platform-tools
(platform-tools-latest-windows.zip, -linux.zip or -darwin.zip).

When building the standalone application via `scripts\build.bat`,
`scripts/build.sh` or `setup.py`, this entire folder will automatically be
packaged into:
  dist/A11yAdbUI/platform-tools/

On Windows it is also included in the Inno Setup installer:
  dist\installer\A11yAdbUI_Windows_Installer_v<version>.exe

If this directory is left empty, A11yAdbUI will automatically fall back to using
ADB from the user's system PATH (for example `sudo apt install adb` on
Debian/Ubuntu or `brew install android-platform-tools` on macOS) or a custom path
specified in Settings.
