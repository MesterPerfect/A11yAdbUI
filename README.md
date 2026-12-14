# A11yAdbUI: Accessible Desktop GUI for Android Debug Bridge (ADB)

🌐 **Language / اللغة:** **English** | [العربية](README-ar.md)

![A11yAdbUI Main Window](docs/screenshots/01_devices_tab.png)

[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![Version 1.0.0](https://img.shields.io/badge/version-1.0.0-green.svg)](https://github.com/MesterPerfect/A11yAdbUI/releases)

---

## What is A11yAdbUI?

**A11yAdbUI** is a free, open-source, cross-platform desktop application for **Windows**, **Linux**, and **macOS** that provides a clean, beginner-friendly, and highly accessible graphical interface for Android Debug Bridge (ADB).

**Accessibility** and screen reader compatibility are first-class priorities from the ground up. It works natively with desktop screen readers—including NVDA, JAWS, and Windows Narrator on Windows, Orca on Linux, and VoiceOver on macOS—delivering an approachable experience for newcomers while retaining the power and control developers and advanced users expect.

The project is licensed under the **GNU General Public License v3.0 (GNU GPLv3)** to ensure transparency and freedom to use, inspect, and contribute.

---

## Key Features

A11yAdbUI provides a complete toolkit for managing and interacting with Android devices:

- **Automatic Device Discovery & Connection Sub-Tabs**: Real-time detection of USB-connected devices and emulators, with connection methods organized into clear sub-tabs (`USB`, `Wireless (TCP/IP)`, and `Wireless Pairing (Android 11+)`).
- **Wireless ADB & QR Code Pairing (Android 11+)**: Pair over Wi-Fi using **QR Code Pairing** with automatic mDNS discovery, enter a 6-digit pairing code manually, or connect via classic TCP/IP.
- **Device Diagnostics & Safe Reboot**: Inspect device model, Android version, API level, and battery status, and safely reboot to Normal System, Recovery, Bootloader, or Fastboot mode.
- **Application Management**: Browse and filter installed packages (`All`, `User`, `System`), and display **real localized application names and icons** when the optional companion app is installed.
- **APK Installation & Extraction**: Install APKs with drag-and-drop, advanced flags (allow downgrade, reinstall keeping data, grant runtime permissions), **cancellable installation (`Cancel Installation`)**, and one-click APK extraction to your computer.
- **Full App Lifecycle Control**: Launch, force stop, view details, clear data, enable/disable, and uninstall apps—including a **stronger non-root removal fallback (`--user 0` / `pm disable-user`)** for protected system apps inside the uninstall confirmation dialog, plus clear result dialogs with technical details.
- **ADB Command Console & Interactive Shell**: Run ADB commands safely with persistent command history navigation (Up/Down arrows), an optional advanced/interactive shell mode, and screen-reader-friendly output copying.
- **Live Logcat Viewer**: High-performance circular buffer preventing UI freezes during heavy log streams, with priority level filtering, tag/PID/text search, pause/resume, and `.txt` export.
- **Screen & Media Tools**: Capture full-resolution screenshots with preview and clipboard copy, and record device screens as MP4 videos with a live timer (defaulting to the `Movies` folder on macOS and `Videos` on Windows/Linux).
- **Smart ADB Resolution & Shutdown Policy**: Automatically detects bundled ADB, system `PATH`, or a custom executable path, with a **configurable ADB server exit policy** (`Automatic (only if started by A11yAdbUI)`, `Always`, or `Never`).
- **Keyboard-First & Screen-Reader Ready**: Logical focus order, descriptive accessible labels, and full `Alt+letter` mnemonic support across platforms (including macOS).
- **Bilingual & Themeable**: Full native English and Arabic UI with automatic LTR/RTL layout switching, plus Dark, Light, and High Contrast themes.
- **Built-In Updater**: Non-intrusive update checks with SHA-256 verification and native package support (`.exe` on Windows, `.deb` on Linux, `.dmg` on macOS, plus portable archives).

---

## Companion Android App (A11yAdbUI Android Bridge) — Optional

A11yAdbUI includes an optional, lightweight, open-source companion app—**A11yAdbUI Android Bridge**—which you can install on your Android device in one click from the Devices tab or via the automatic prompt when connecting a device.

> **Important: Installing the companion app is completely optional.**
> All core A11yAdbUI functionality works directly over standard ADB without installing anything on your phone. If you choose not to install it, device management, APK install/uninstall/extract, Shell, Logcat, and Screen tools continue to work normally, with packages shown by their package ID (such as `com.whatsapp`).

### Benefits of Installing the Companion App
- **Real Human-Readable App Names**: Displays actual app labels in your device's active language (e.g. **WhatsApp** instead of `com.whatsapp`), making searching and sorting much faster and dramatically improving the experience for **screen reader users**.
- **Original App Icons**: Fetches application icons directly into the Apps table and caches them locally on your computer for faster subsequent loads.
- **Richer Version Metadata**: Supplies accurate `Version Name` and `Version Code` details alongside installed package records.
- **Local-Only Security & Privacy**: Communicates strictly over ADB socket forwarding (`adb forward` to `localabstract:a11yadbui_bridge`). It requests **no `INTERNET` permission** and opens no external network ports.
- **Full User Control**: Install or update it anytime using the **Install Companion App** button in the Devices tab, or disable the connection prompt in Settings.

---

## Download

Download the latest release for your operating system from GitHub Releases:

[![Download A11yAdbUI](https://img.shields.io/badge/Download-A11yAdbUI_v1.0.0-0969da?style=for-the-badge&logo=github)](https://github.com/MesterPerfect/A11yAdbUI/releases)

### Packages by Operating System

#### 🪟 Windows
- **Installer Setup**: Download and run `A11yAdbUI_Windows_Installer_v1.0.0.exe` to install A11yAdbUI with Start Menu and optional Desktop shortcuts.
- **Windows Package Manager (WinGet)**:
  ```bash
  winget install --id=tecwindow.A11yAdbUI -e
  ```
- **Portable Archive**: Download `A11yAdbUI_Windows_Portable_v1.0.0.zip`, extract it, and run `A11yAdbUI.exe` directly.

#### 🐧 Linux
- **Debian / Ubuntu Package**: Download `A11yAdbUI_Linux_Installer_v1.0.0.deb` and install via:
  ```bash
  sudo dpkg -i A11yAdbUI_Linux_Installer_v1.0.0.deb
  ```
- **Portable Archive**: Download `A11yAdbUI_Linux_Portable_v1.0.0.tar.gz`, extract it, and run the `A11yAdbUI` binary.

#### 🍏 macOS
- **Apple Disk Image**: Download `A11yAdbUI_macOS_Installer_v1.0.0.dmg`, open it, and drag A11yAdbUI into your `Applications` folder.
- **Portable Archive**: Download `A11yAdbUI_macOS_Portable_v1.0.0.zip`, extract it, and launch the application directly.

---

## Screenshots

### Main Tabs

| Devices Tab | Apps Tab |
| :---: | :---: |
| ![Devices Tab](docs/screenshots/01_devices_tab.png) | ![Apps Tab](docs/screenshots/02_apps_tab.png) |

| Shell Tab | Logcat Tab |
| :---: | :---: |
| ![Shell Tab](docs/screenshots/03_shell_tab.png) | ![Logcat Tab](docs/screenshots/04_logcat_tab.png) |

| Screen Tab | About & Updates Tab |
| :---: | :---: |
| ![Screen Tab](docs/screenshots/05_screen_tab.png) | ![About Tab](docs/screenshots/07_about_tab.png) |

### Settings & Preferences

![Settings Tab](docs/screenshots/06_settings_tab.png)

---

## Building and Running from Source

### Prerequisites
- **Operating System**: Windows 10/11 (64-bit), a modern Linux distribution (Ubuntu, Debian, Fedora, Arch Linux, etc.), or macOS 12+.
- **Python**: [Python 3.11](https://www.python.org/downloads/) or newer.
- **Git**: For cloning the repository.
- **ADB**: Android Debug Bridge (bundled in release builds, or install via your package manager such as `sudo apt install adb` or `brew install android-platform-tools`).

### Setup & Commands

1. Clone the repository:
   ```bash
   git clone https://github.com/MesterPerfect/A11yAdbUI.git
   cd A11yAdbUI
   ```

2. Set up the virtual environment and install dependencies:
   - **Windows**:
     ```cmd
     scripts\setup_env.bat
     ```
   - **Linux & macOS**:
     ```bash
     chmod +x scripts/*.sh
     ./scripts/setup_env.sh
     ```

3. Run the application:
   - **Windows**:
     ```cmd
     scripts\run.bat
     ```
   - **Linux & macOS**:
     ```bash
     ./scripts/run.sh
     ```

4. Run tests and code quality checks:
   - **Windows**:
     ```cmd
     scripts\test.bat
     scripts\check.bat
     ```
   - **Linux & macOS**:
     ```bash
     ./scripts/test.sh
     ./scripts/check.sh
     ```

5. Build the standalone distribution:
   - **Windows**:
     ```cmd
     scripts\build.bat
     ```
   - **Linux & macOS**:
     ```bash
     ./scripts/build.sh
     ```

---

## Documentation & User Guides

For detailed instructions on every feature, keyboard shortcut, and screen reader workflow:

- 📖 **[Comprehensive User Guide (English)](docs/user_guide_en.md)** | [View HTML Page](docs/user_guide_en.html)
- 📖 **[دليل الاستخدام الشامل (العربية)](docs/user_guide_ar.md)** | [تصفح كصفحة ويب HTML](docs/user_guide_ar.html)
- 📋 **[What's New](docs/whats_new_en.md)** | [View HTML Page](docs/whats_new_en.html) | **[ما الجديد (العربية)](docs/whats_new_ar.md)**

---

## License & Contributing

**A11yAdbUI** is free and open-source software licensed under the **GNU General Public License v3.0 (GPLv3)**.

Contributions, bug reports, and feature suggestions are welcome via [GitHub Issues](https://github.com/MesterPerfect/A11yAdbUI/issues) and Pull Requests.
