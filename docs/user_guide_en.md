# A11yAdbUI User Guide {#a11yadbui-user-guide}

This guide provides a comprehensive overview of A11yAdbUI and its features, including downloading, installing, day-to-day usage, customization, and troubleshooting.

The table of contents at the beginning helps you quickly navigate to any specific topic or feature.

---

## Table of Contents {#table-of-contents}

- [What is A11yAdbUI?](#what-is-a11yadbui)
- [Main Features](#main-features)
- [Download and Installation](#download-and-install)
  - [Download](#download)
  - [Installer and Portable Version](#install-and-portable)
  - [System Requirements and ADB](#system-requirements-adb)
- [Keyboard Shortcuts](#keyboard-shortcuts)
- [Main Interface and Navigation](#main-interface)
- [Devices Tab](#devices-tab)
  - [Device Discovery and Connection States](#device-states)
  - [Wireless Wi-Fi Connection and Pairing](#wifi-connection)
  - [Device Diagnostics and Battery Info](#device-info)
  - [Reboot Options](#reboot-options)
- [Applications Tab (Apps)](#apps-tab)
  - [Browsing and Filtering Installed Apps](#browsing-apps)
  - [Real Application Names and Icons (Companion App)](#companion-app)
  - [Installing APK Packages](#installing-apks)
  - [Extracting APK Packages to PC](#extracting-apks)
  - [App Lifecycle and Uninstallation](#managing-apps)
- [Shell and Terminal Tab](#shell-tab)
  - [Safe Command Mode](#normal-command-mode)
  - [Interactive Terminal Mode](#interactive-terminal-mode)
- [Logcat Tab (System Logs)](#logcat-tab)
  - [Live Stream and Performance](#streaming-logs)
  - [Priority Levels and Real-Time Search](#filtering-and-searching)
  - [Exporting and Saving Logs](#exporting-logs)
- [Screen and Media Tab](#screen-tab)
  - [Taking Screenshots and Previewing](#taking-screenshots)
  - [Recording Screen Video](#recording-screen)
- [Settings Tab](#settings-tab)
  - [Language, Themes, and High Contrast](#language-and-themes)
  - [ADB Provider and Path Configuration](#adb-path-configuration)
  - [Startup Updater Settings](#updater-settings)
- [About and In-App Updates](#about-and-updates)
- [Frequently Asked Questions & Troubleshooting](#faq-troubleshooting)
- [License and Support](#license-and-support)

---

## What is A11yAdbUI? {#what-is-a11yadbui}

**A11yAdbUI** is a free, open-source, cross-platform desktop application supporting **Windows**, **Linux**, and **macOS** that provides an accessible, clean graphical user interface for the Android Debug Bridge (ADB).

The application is built with **Accessibility** as an uncompromised first-class requirement from day one, offering seamless compatibility with major desktop screen readers across operating systems, including:
- **Windows**: NVDA, JAWS, and Windows Narrator
- **Linux**: Orca (via AT-SPI)
- **macOS**: VoiceOver (via NSAccessibility)

A11yAdbUI is designed for everyone: beginners can manage Android devices with clear, intuitive visual controls without wrestling with complex terminal flags, while developers and advanced users retain full power, flexibility, and diagnostic insight.

The project is licensed under the **GNU General Public License v3.0 (GPLv3)**, ensuring freedom, transparency, and collaborative open-source community development.

---

## Main Features {#main-features}

A11yAdbUI offers a comprehensive toolkit to manage, inspect, and troubleshoot Android devices:

- [Automatic device discovery](#devices-tab) for USB connections and emulators in real time.
- [Wireless Wi-Fi connection and pairing](#wifi-connection) with numeric pairing codes for modern Android devices.
- [Detailed hardware and OS diagnostics](#device-info), including manufacturer, model, Android version, API level, and battery metrics.
- [Multiple safe reboot modes](#reboot-options), including standard reboot, Recovery, Bootloader, and Fastboot.
- [Installed applications manager](#browsing-apps) with instant filtering (User apps, System apps, All) and live search.
- [APK installation](#installing-apks) with advanced flags: allow downgrade, reinstall with existing data, and grant runtime permissions automatically.
- [Extract APK packages](#extracting-apks) from connected devices and save them directly to your computer.
- [Full app lifecycle control](#managing-apps): launch apps, force stop unresponsive processes, clear application data, and clean uninstallation.
- [Safe ADB shell console](#shell-tab) with command history recall and accessible output copying.
- [Live Logcat viewer](#logcat-tab) with circular buffer streaming, level filtering (Verbose to Fatal), search, and text export.
- [Full-resolution screenshot capture](#taking-screenshots) with visual preview, clipboard copying, and instant folder access.
- [Screen video recording in MP4 format](#recording-screen) with live elapsed timer, clean stop, and automatic file download.
- [Smart ADB detection](#adb-path-configuration) supporting bundled platform-tools, system PATH, or custom user-defined executable paths.
- [Accessible UI design](#main-interface) with native Qt controls, clear screen reader labels, and logical focus management.
- [Complete keyboard navigation](#keyboard-shortcuts) throughout every tab and dialog without mouse reliance.
- [Bilingual support](#language-and-themes) for English and Arabic with native RTL and LTR layouts.
- [Multiple visual themes](#language-and-themes): Light, Dark, and High Contrast for low-vision users.
- [Built-in updater](#about-and-updates) supporting startup checks, manual checks, rich release notes dialogs, and SHA-256 verification.

---

## Download and Installation {#download-and-install}

### Download {#download}

You can always download the latest release of A11yAdbUI for your operating system from the official GitHub Releases page:
- [A11yAdbUI GitHub Releases](https://github.com/MesterPerfect/A11yAdbUI/releases)

### Installer and Portable Versions {#install-and-portable}

A11yAdbUI is available in both installable and portable packages across supported desktop operating systems:

#### 🪟 Windows Packages
1. **Setup Installer (`A11yAdbUI_Windows_Installer_v1.0.0.exe`)**:
   - Run the setup wizard to install A11yAdbUI on your computer.
   - Supports language selection, desktop shortcut creation, and Start Menu integration.
2. **Windows Package Manager (WinGet)**:
   ```bash
   winget install --id=tecwindow.A11yAdbUI -e
   ```
3. **Portable ZIP Archive (`A11yAdbUI_Windows_Portable_v1.0.0.zip`)**:
   - Extract the ZIP archive into any folder on your PC (or a USB flash drive).
   - Run `A11yAdbUI.exe` directly without installation or system modifications.

#### 🐧 Linux Packages
1. **Debian / Ubuntu Package (`A11yAdbUI_Linux_Installer_v1.0.0.deb`)**:
   - Install using your graphical software installer or via terminal:
     ```bash
     sudo dpkg -i A11yAdbUI_Linux_Installer_v1.0.0.deb
     ```
2. **Portable Tarball Archive (`A11yAdbUI_Linux_Portable_v1.0.0.tar.gz`)**:
   - Extract the archive to any directory and execute the `A11yAdbUI` binary:
     ```bash
     tar -xzf A11yAdbUI_Linux_Portable_v1.0.0.tar.gz
     cd A11yAdbUI && ./A11yAdbUI
     ```

#### 🍏 macOS Packages
1. **Apple Disk Image (`A11yAdbUI_macOS_Installer_v1.0.0.dmg`)**:
   - Open the `.dmg` image and drag A11yAdbUI to your Applications folder.
2. **Portable ZIP Archive (`A11yAdbUI_macOS_Portable_v1.0.0.zip`)**:
   - Unzip anywhere and launch the application directly.

### System Requirements and ADB {#system-requirements-adb}

- **Operating System**:
  - **Windows**: Windows 10 or Windows 11 (64-bit).
  - **Linux**: Any modern 64-bit distribution (Ubuntu 22.04+, Debian 12+, Fedora 38+, Arch Linux, openSUSE).
  - **macOS**: macOS 12 (Monterey) or later (Apple Silicon and Intel architectures).
- **Android Device Setup**:
  - Enable **Developer Options** on your Android device (tap Build Number 7 times in Settings > About Phone).
  - Enable **USB Debugging** in Developer Options.
- **ADB Executable Setup**:
  - **Windows**: A11yAdbUI detects ADB automatically if available in system `PATH`, or from the bundled `platform-tools` folder next to `A11yAdbUI.exe`, or via a custom path in Settings.
  - **Linux**: Install ADB via your distribution's package manager (`sudo apt install adb` on Debian/Ubuntu, `sudo dnf install android-tools` on Fedora, `sudo pacman -S android-tools` on Arch), or specify a custom `adb` path in Settings.
  - **macOS**: Install ADB via Homebrew (`brew install android-platform-tools`) or place Google's Platform-Tools in your path or point to it in Settings.
- **Linux USB Permissions Note**:
  - On Linux, if your device is detected as `unauthorized` or `no permissions`, install Android udev rules (e.g. `sudo apt install android-sdk-platform-tools-common` or package `android-udev-rules`) and ensure your user belongs to the `plugdev` group.

---

## Keyboard Shortcuts {#keyboard-shortcuts}

A11yAdbUI provides standard, accessible keyboard shortcuts to help you navigate and perform actions quickly.

### General & Help Shortcuts

| Shortcut | Description |
| :--- | :--- |
| `F1` | Open the comprehensive User Guide in interactive HTML format. |
| `F2` | Open the What's New changelog dialog. |
| `F3` | Check for application updates immediately. |
| `Ctrl+Tab` | Navigate to the next tab. |
| `Ctrl+Shift+Tab` | Navigate to the previous tab. |
| `Alt+F4` | Exit the application. |

### Tab Quick Navigation

| Shortcut | Target Tab |
| :--- | :--- |
| `Alt+D` | Go to **Devices** tab. |
| `Alt+A` | Go to **Apps** tab. |
| `Alt+S` | Go to **Shell** tab. |
| `Alt+L` | Go to **Logcat** tab. |
| `Alt+C` | Go to **Screen** tab. |
| `Alt+E` | Go to **Settings** tab. |
| `Alt+B` | Go to **About** tab. |

### Common Action Shortcuts

| Shortcut | Description |
| :--- | :--- |
| `Ctrl+R` | Refresh devices or applications list in the active tab. |
| `Ctrl+I` | Open the APK installation file picker dialog. |
| `Ctrl+Shift+S` | Capture a screenshot from the connected device. |
| `Ctrl+K` | Clear shell console output or Logcat messages. |
| `Ctrl+F` | Focus the search input field (in Apps or Logcat tabs). |
| `Ctrl+C` | Copy selected text or screenshot to clipboard. |

---

## Main Interface and Navigation {#main-interface}

The A11yAdbUI user interface is organized into a clean, predictable layout:

1. **Device Selection Bar**: Located at the top of the window, featuring a dropdown combo box displaying all connected devices with their serial numbers and states, alongside a quick refresh button.
2. **Main Tab Bar**: Allows seamless switching between core functional modules using arrow keys or the direct `Alt` key shortcuts.
3. **Tab Content Area**: Displays dedicated tools for the active view, structured with logical `Tab` focus ordering and descriptive screen reader announcements.
4. **Status Bar**: Located at the bottom of the window, reporting the active ADB backend status, current device name, and real-time operation messages.

---

## Devices Tab {#devices-tab}

The Devices tab is the central hub for managing connected smartphones, tablets, and emulators.

### Device Discovery and Connection States {#device-states}

When an Android device is connected via USB with USB debugging enabled, A11yAdbUI automatically detects it:
- **Device / Authorized**: The device is fully authorized and ready for commands.
- **Unauthorized**: The device is connected, but waiting for you to accept the RSA computer key prompt on the phone screen. Look at your phone and tap "Allow".
- **Offline / Recovery / Bootloader**: The device is connected in a special mode or rebooting.

### Wireless Wi-Fi Connection and Pairing {#wifi-connection}

Manage your device without cables:
1. **Direct Connection**: Enter the device IP address and port (e.g. `192.168.1.50:5555`) and click **Connect**.
2. **Wireless Pairing (Android 11+)**: Go to Developer Options > Wireless Debugging > Pair device with pairing code on your device. Enter the displayed IP, port, and 6-digit pairing code in A11yAdbUI, then click **Pair**. Once paired, connect immediately.

### Device Diagnostics and Battery Info {#device-info}

View real-time device health and specifications:
- Device brand, marketing model name, and manufacturer.
- Android OS version, build fingerprint, and API level.
- CPU architecture and unique hardware serial number.
- Battery percentage, charging status, and temperature.

### Reboot Options {#reboot-options}

Execute safe device reboot procedures:
- **Reboot System**: Standard restart back to Android.
- **Reboot to Recovery**: Boots into recovery mode for updates and system maintenance.
- **Reboot to Bootloader**: Boots into the bootloader / Fastboot mode.

---

## Applications Tab (Apps) {#apps-tab}

Manage installed applications and packages safely and efficiently.

### Browsing and Filtering Installed Apps {#browsing-apps}

- View installed apps with package names and types.
- Filter packages with dedicated radio buttons:
  - **User Apps**: Only applications installed by the user.
  - **System Apps**: Pre-installed Android system packages.
  - **All Apps**: Complete package list.
- Use the instant search box (`Ctrl+F`) to find any app by typing part of its name or identifier.

### Real Application Names and Icons (Companion App) {#companion-app}

ADB alone only knows package names such as `com.whatsapp`. To show real names and icons, A11yAdbUI uses a small companion app on the device, **A11yAdbUI Android Bridge**. It needs Android 10 or later.

1. Connect your device by USB or Wi-Fi. If the companion app is missing or out of date, A11yAdbUI offers to install it.
2. Choose **Install**. The app opens on your device when it is ready.
3. If your device asks to allow notifications, accept the request. The notification shows that the companion app is running.

A11yAdbUI then reloads the applications list. On later connections it starts the companion app by itself.

Check **Don't ask again** to stop the message. To turn it back on, go to the Settings tab.

### Installing APK Packages {#installing-apks}

1. Click **Install APK** or press `Ctrl+I`.
2. Select one or more `.apk` files using the file picker (or drag and drop them directly onto the tab).
3. Configurable installation options:
   - **Allow Downgrade**: Install an older version over an existing newer version.
   - **Reinstall / Keep Data**: Update the app while retaining user data and cache.
   - **Grant All Permissions**: Automatically grant all requested runtime permissions during installation.

### Extracting APK Packages to PC {#extracting-apks}

To create a backup copy of any installed application:
- Select the target application from the list.
- Click **Extract APK**.
- A11yAdbUI pulls the original APK package to your configured downloads folder and notifies you upon completion.

### App Lifecycle and Uninstallation {#managing-apps}

- **Launch**: Opens the application's main activity on the phone.
- **Force Stop**: Terminates all background processes belonging to the app.
- **Clear Data**: Resets the app to its clean first-install state (with confirmation dialog).
- **Uninstall**: Removes the package from the device cleanly.

---

## Shell and Terminal Tab {#shell-tab}

Provides a powerful environment to execute ADB shell commands with accessible output viewing.

### Safe Command Mode {#normal-command-mode}

- The default, safe mode for everyday command execution.
- Enter your command in the input box and press `Enter`.
- Commands are parsed into safe arguments without invoking hidden command shells.
- Use Up and Down arrow keys to cycle through past command history.
- Read results in a fully accessible text viewer, select and copy text with `Ctrl+C`, or use **Copy All**.

### Interactive Terminal Mode {#interactive-terminal-mode}

- For advanced workflows requiring persistent interactive sessions.
- Explicitly enabled via a distinct checkbox to ensure transparent execution mode.

---

## Logcat Tab (System Logs) {#logcat-tab}

Monitor real-time Android system logs, app debug statements, and crash traces.

### Live Stream and Performance {#streaming-logs}

- High-performance circular buffer architecture prevents UI freezes, even when receiving thousands of log lines per second.
- Pause and resume the log stream at any time to inspect specific events.
- **Auto-scroll** keeps you anchored to the newest log entries as they arrive.

### Priority Levels and Real-Time Search {#filtering-and-searching}

- Filter logs by priority level: Verbose, Debug, Info, Warning, Error, and Fatal.
- Real-time text search lets you isolate logs by package name, PID, or message keywords.

### Exporting and Saving Logs {#exporting-logs}

- Clear current logs on screen with `Ctrl+K`.
- Export the entire buffer to a `.txt` file with one click to share with developers or save for diagnostics.

---

## Screen and Media Tab {#screen-tab}

Tools to visually inspect and record your device display.

### Taking Screenshots and Previewing {#taking-screenshots}

- Click **Capture Screenshot** or press `Ctrl+Shift+S`.
- Captures full-resolution PNG images with accessible image metadata.
- **Copy to Clipboard** lets you paste the image into chat or graphics applications immediately.
- **Open Folder** opens Windows File Explorer directly to your saved captures.

### Recording Screen Video {#recording-screen}

- Click **Start Recording** to capture device screen activity in high-definition MP4.
- A live elapsed timer displays the recording duration.
- Click **Stop & Save** to cleanly stop recording and pull the video file to your computer.

---

## Settings Tab {#settings-tab}

Customize A11yAdbUI to match your preferences and workflow.

### Language, Themes, and High Contrast {#language-and-themes}

- **Language**: Switch between English (LTR) and Arabic (RTL) with immediate layout adjustment.
- **Theme**: Choose between Dark, Light, and High Contrast (optimized for low-vision users).

### ADB Provider and Path Configuration {#adb-path-configuration}

- **Automatic**: Searches for bundled ADB first, then system `PATH` (`adb.exe` on Windows or `adb` on Linux/macOS).
- **Custom Path**: Browse and select a specific `adb` binary from your local disk.
- **Cross-Platform Storage**: Configuration and logs are saved in standard user directories:
  - **Windows**: `%APPDATA%\tecwindow\a11yAdbUI\config\settings.json` (logs under `logs\`)
  - **Linux / macOS**: `~/.config/a11yadbui/settings.json` (logs under `~/.config/a11yadbui/logs/`)

### Startup Updater Settings {#updater-settings}

- **Check for updates on startup**: Enable or disable the single non-intrusive update check when launching the app.
- **Check Now**: Perform an on-demand update check anytime.
- **Default Storage Directories**: Set custom save locations for screenshots, recordings, and extracted APKs.

---

## About and In-App Updates {#about-and-updates}

The About tab provides application metadata, copyright information, and links to the official repository.

### Integrated In-App Updater

A11yAdbUI includes a secure update system:
- Press `F3` or click **Check for Updates** in Settings or About.
- When an update is available, a fully accessible dialog displays:
  - New version number and release date.
  - Formatted release notes and highlights.
  - Download progress bar with percentage.
- The updater verifies cryptographic integrity via **SHA-256** checksum verification before launching the silent installer or archive.

---

## Frequently Asked Questions & Troubleshooting {#faq-troubleshooting}

### 1. Device appears as "Unauthorized"?
- **Cause**: The device has not yet authorized this PC's USB debugging key.
- **Solution**: Check your phone screen for the "Allow USB debugging?" dialog. Check "Always allow from this computer" and tap **Allow**, then refresh the devices list in A11yAdbUI.

### 2. Device list is empty or shows permission errors?
- Ensure USB Debugging is turned on in Developer Options on your device.
- Try a different USB cable or a different USB port on your computer.
- **Windows**: Verify that your Android device OEM USB drivers are installed.
- **Linux**: Verify USB udev rules. Many distributions require installing `android-sdk-platform-tools-common` or `android-udev-rules`, and adding your user account to the `plugdev` group (`sudo usermod -aG plugdev $USER`).
- **macOS**: Ensure you have granted any necessary USB accessory connection permissions in macOS System Settings.

### 3. ADB executable not found?
- Open the [Settings Tab](#settings-tab) and verify your ADB path settings.
- **Windows**: Download Google's official Android SDK Platform-Tools and place the folder next to `A11yAdbUI.exe`.
- **Linux**: Install ADB via your package manager:
  ```bash
  sudo apt install adb          # Debian / Ubuntu / Mint
  sudo dnf install android-tools # Fedora / RHEL
  sudo pacman -S android-tools  # Arch Linux / Manjaro
  ```
- **macOS**: Install ADB via Homebrew:
  ```bash
  brew install android-platform-tools
  ```

### 4. Wireless connection fails?
- Ensure your phone and PC are connected to the exact same Wi-Fi network.
- Verify the active IP address and port shown in your phone's Wireless Debugging settings (ports can change on reboot on Android 11+).

---

## License and Support {#license-and-support}

**A11yAdbUI** is free software licensed under the **GNU General Public License v3.0 (GPLv3)**.

If you encounter issues or have suggestions to improve accessibility or features, please open an issue on GitHub:
- [GitHub Issues Tracker](https://github.com/MesterPerfect/A11yAdbUI/issues)
- Official Repository: [https://github.com/MesterPerfect/A11yAdbUI](https://github.com/MesterPerfect/A11yAdbUI)
