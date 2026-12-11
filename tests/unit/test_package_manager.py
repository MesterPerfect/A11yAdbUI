"""Unit tests for PackageManager application manager."""

from pathlib import Path

from a11yadbui.application.managers.operation_manager import OperationManager
from a11yadbui.application.managers.package_manager import PackageManager
from a11yadbui.core.events.event_bus import EventBus
from a11yadbui.core.interfaces.adb import AdbResult
from a11yadbui.core.operations.cancellation import CancellationToken
from a11yadbui.core.state.application_state import ApplicationState
from tests.mocks.fake_adb import FakeAdbClient


def test_list_packages_parsing_and_filters() -> None:
    """Verify package listing properly categorizes user, system, and disabled packages."""
    stdout_f = (
        "package:/system/priv-app/Settings/Settings.apk=com.android.settings\n"
        "package:/data/app/com.example.userapp/base.apk=com.example.userapp\n"
        "package:/data/app/com.example.disabled/base.apk=com.example.disabled\n"
    )
    stdout_d = "package:com.example.disabled\n"

    responses = {
        "pm list packages -f -u": AdbResult(exit_code=0, stdout=stdout_f, stderr=""),
        "pm list packages -d": AdbResult(exit_code=0, stdout=stdout_d, stderr=""),
    }
    client = FakeAdbClient(responses=responses)
    bus = EventBus()
    state = ApplicationState()
    op_mgr = OperationManager(bus, state)
    pkg_mgr = PackageManager(client, op_mgr, bus, state)

    # 1. All packages
    all_pkgs = pkg_mgr.list_packages(serial="emulator-5554", filter_type="all")
    assert len(all_pkgs) == 3
    pkg_names = [p.package_name for p in all_pkgs]
    assert pkg_names == ["com.android.settings", "com.example.disabled", "com.example.userapp"]

    settings_pkg = next(p for p in all_pkgs if p.package_name == "com.android.settings")
    assert settings_pkg.is_system_app is True
    assert settings_pkg.is_enabled is True

    disabled_pkg = next(p for p in all_pkgs if p.package_name == "com.example.disabled")
    assert disabled_pkg.is_system_app is False
    assert disabled_pkg.is_enabled is False

    user_pkg = next(p for p in all_pkgs if p.package_name == "com.example.userapp")
    assert user_pkg.is_system_app is False
    assert user_pkg.is_enabled is True

    # 2. Filter user only
    user_pkgs = pkg_mgr.list_packages(serial="emulator-5554", filter_type="user")
    assert len(user_pkgs) == 2
    assert all(not p.is_system_app for p in user_pkgs)

    # 3. Filter system only
    sys_pkgs = pkg_mgr.list_packages(serial="emulator-5554", filter_type="system")
    assert len(sys_pkgs) == 1
    assert sys_pkgs[0].package_name == "com.android.settings"


def test_get_package_details() -> None:
    """Verify parsing dumpsys output for detailed package metadata."""
    dumpsys_output = (
        "Packages:\n"
        "  Package [com.example.app] (4a21e0):\n"
        "    userId=10185\n"
        "    codePath=/data/app/com.example.app\n"
        "    versionCode=42 minSdk=26 targetSdk=34\n"
        "    versionName=2.1.0\n"
        "    installerPackageName=com.android.vending\n"
        "    enabled=1\n"
    )
    responses = {
        "dumpsys package com.example.app": AdbResult(exit_code=0, stdout=dumpsys_output, stderr=""),
    }
    client = FakeAdbClient(responses=responses)
    bus = EventBus()
    state = ApplicationState()
    op_mgr = OperationManager(bus, state)
    pkg_mgr = PackageManager(client, op_mgr, bus, state)

    details = pkg_mgr.get_package_details("emulator-5554", "com.example.app")
    assert details.package_name == "com.example.app"
    assert details.version_name == "2.1.0"
    assert details.version_code == 42
    assert details.installer == "com.android.vending"
    assert details.code_path == "/data/app/com.example.app"
    assert details.is_system_app is False
    assert details.is_enabled is True


def test_install_apk_success_and_failure(tmp_path: Path) -> None:
    """Verify install_apk handles validation, success, failure explanations, and cancellation."""
    apk_file = tmp_path / "valid.apk"
    apk_file.write_text("dummy apk content")

    # 1. Nonexistent file
    client = FakeAdbClient()
    bus = EventBus()
    state = ApplicationState()
    op_mgr = OperationManager(bus, state)
    pkg_mgr = PackageManager(client, op_mgr, bus, state)

    res_missing = pkg_mgr.install_apk("emulator-5554", tmp_path / "missing.apk")
    assert res_missing.success is False
    assert "could not be found" in res_missing.error_message

    # 2. Success install
    client_success = FakeAdbClient(
        responses={"install": AdbResult(exit_code=0, stdout="Success\n", stderr="")}
    )
    pkg_mgr_success = PackageManager(client_success, op_mgr, bus, state)
    res_ok = pkg_mgr_success.install_apk("emulator-5554", apk_file)
    assert res_ok.success is True
    assert "installed successfully" in str(res_ok.data)

    # 3. Failure with explanation
    client_fail = FakeAdbClient(
        responses={
            "install": AdbResult(
                exit_code=1,
                stdout="Failure [INSTALL_FAILED_INSUFFICIENT_STORAGE]\n",
                stderr="",
            )
        }
    )
    pkg_mgr_fail = PackageManager(client_fail, op_mgr, bus, state)
    res_fail = pkg_mgr_fail.install_apk("emulator-5554", apk_file)
    assert res_fail.success is False
    assert "storage space" in res_fail.error_message

    # 4. Cancellation
    token = CancellationToken()
    token.cancel()
    res_cancel = pkg_mgr_fail.install_apk("emulator-5554", apk_file, cancellation_token=token)
    assert res_cancel.success is False
    assert "cancelled" in res_cancel.error_message.lower()


def test_package_lifecycle_operations() -> None:
    """Verify uninstall, clear_data, force_stop, enable, disable, and launch commands."""
    responses = {
        "uninstall": AdbResult(exit_code=0, stdout="Success\n", stderr=""),
        "pm clear": AdbResult(exit_code=0, stdout="Success\n", stderr=""),
        "am force-stop": AdbResult(exit_code=0, stdout="", stderr=""),
        "pm enable": AdbResult(
            exit_code=0,
            stdout="Package com.test.app new state: enabled\n",
            stderr="",
        ),
        "pm disable-user": AdbResult(
            exit_code=0,
            stdout="Package com.test.app new state: disabled-user\n",
            stderr="",
        ),
        "monkey": AdbResult(exit_code=0, stdout="Events injected: 1\n", stderr=""),
    }
    client = FakeAdbClient(responses=responses)
    bus = EventBus()
    state = ApplicationState()
    op_mgr = OperationManager(bus, state)
    pkg_mgr = PackageManager(client, op_mgr, bus, state)

    # Uninstall
    res_un = pkg_mgr.uninstall_package("emulator-5554", "com.test.app")
    assert res_un.success is True

    # Clear data
    res_cd = pkg_mgr.clear_data("emulator-5554", "com.test.app")
    assert res_cd.success is True

    # Force stop
    res_fs = pkg_mgr.force_stop("emulator-5554", "com.test.app")
    assert res_fs.success is True

    # Enable
    res_en = pkg_mgr.enable_package("emulator-5554", "com.test.app")
    assert res_en.success is True

    # Disable
    res_dis = pkg_mgr.disable_package("emulator-5554", "com.test.app")
    assert res_dis.success is True

    # Launch
    res_ln = pkg_mgr.launch_package("emulator-5554", "com.test.app")
    assert res_ln.success is True


def test_launch_package_no_launcher_activity() -> None:
    """Verify launch_package provides friendly explanation when app has no launcher activity."""
    responses = {
        "monkey": AdbResult(
            exit_code=255,
            stdout="** No activities found to run, queryIntentActivities returned 0\n",
            stderr="",
        )
    }
    client = FakeAdbClient(responses=responses)
    bus = EventBus()
    state = ApplicationState()
    op_mgr = OperationManager(bus, state)
    pkg_mgr = PackageManager(client, op_mgr, bus, state)

    res = pkg_mgr.launch_package("emulator-5554", "com.test.service")
    assert res.success is False
    assert "launchable home-screen activity" in res.error_message


def test_uninstall_force_system_disabled_does_not_try_fallbacks() -> None:
    """When force_system=False, uninstall stops if standard 'adb uninstall' fails."""
    pkg = "com.miui.videoplayer"
    client = FakeAdbClient(
        responses={
            f"uninstall {pkg}": AdbResult(
                exit_code=1, stdout="Failure [DELETE_FAILED_INTERNAL_ERROR]\n", stderr=""
            )
        }
    )
    bus = EventBus()
    state = ApplicationState()
    pkg_mgr = PackageManager(client, OperationManager(bus, state), bus, state)

    res = pkg_mgr.uninstall_package("emulator-5554", pkg, force_system=False)
    assert res.success is False
    assert len(client.executed_commands) == 1
    assert client.executed_commands[0].command == "uninstall"


def test_uninstall_force_system_pm_and_cmd_user0_fallbacks() -> None:
    """When force_system=True, fallback tries pm uninstall then cmd package uninstall for user 0."""
    pkg = "com.miui.videoplayer"
    fail = AdbResult(exit_code=1, stdout="Failure [DELETE_FAILED_INTERNAL_ERROR]\n", stderr="")
    ok = AdbResult(exit_code=0, stdout="Success\n", stderr="")

    # 1. pm uninstall --user 0 succeeds
    client_pm = FakeAdbClient(
        responses={
            f"uninstall {pkg}": fail,
            f"pm uninstall --user 0 {pkg}": ok,
        }
    )
    bus = EventBus()
    state = ApplicationState()
    pkg_mgr_pm = PackageManager(client_pm, OperationManager(bus, state), bus, state)
    res_pm = pkg_mgr_pm.uninstall_package("emulator-5554", pkg, force_system=True)
    assert res_pm.success is True
    assert "user 0" in str(res_pm.data)
    assert [c.command for c in client_pm.executed_commands] == ["uninstall", "shell"]
    assert client_pm.executed_commands[1].arguments == ["pm", "uninstall", "--user", "0", pkg]

    # 2. pm uninstall fails -> cmd package uninstall --user 0 succeeds
    client_cmd = FakeAdbClient(
        responses={
            f"uninstall {pkg}": fail,
            f"pm uninstall --user 0 {pkg}": fail,
            f"cmd package uninstall --user 0 {pkg}": ok,
        }
    )
    pkg_mgr_cmd = PackageManager(client_cmd, OperationManager(bus, state), bus, state)
    res_cmd = pkg_mgr_cmd.uninstall_package("emulator-5554", pkg, force_system=True)
    assert res_cmd.success is True
    assert "user 0" in str(res_cmd.data)
    assert client_cmd.executed_commands[2].arguments == [
        "cmd",
        "package",
        "uninstall",
        "--user",
        "0",
        pkg,
    ]


def test_uninstall_force_system_disable_hide_and_all_fail() -> None:
    """When user-0 uninstalls are rejected, fall back to disable-user, hide, or clear failure."""
    pkg = "com.miui.videoplayer"
    fail = AdbResult(exit_code=1, stdout="Failure [-1000]\n", stderr="")
    bus = EventBus()
    state = ApplicationState()

    # 1. disable-user succeeds
    client_dis = FakeAdbClient(
        responses={
            f"uninstall {pkg}": fail,
            f"pm uninstall --user 0 {pkg}": fail,
            f"cmd package uninstall --user 0 {pkg}": fail,
            f"pm disable-user --user 0 {pkg}": AdbResult(
                exit_code=0, stdout=f"Package {pkg} new state: disabled-user\n", stderr=""
            ),
        }
    )
    res_dis = PackageManager(
        client_dis, OperationManager(bus, state), bus, state
    ).uninstall_package("emulator-5554", pkg, force_system=True)
    assert res_dis.success is True
    assert "disabled" in str(res_dis.data).lower()

    # 2. disable-user fails -> pm hide succeeds
    client_hide = FakeAdbClient(
        responses={
            f"uninstall {pkg}": fail,
            f"pm uninstall --user 0 {pkg}": fail,
            f"cmd package uninstall --user 0 {pkg}": fail,
            f"pm disable-user --user 0 {pkg}": fail,
            f"pm hide --user 0 {pkg}": AdbResult(
                exit_code=0, stdout=f"Package {pkg} new hidden state: true\n", stderr=""
            ),
        }
    )
    res_hide = PackageManager(
        client_hide, OperationManager(bus, state), bus, state
    ).uninstall_package("emulator-5554", pkg, force_system=True)
    assert res_hide.success is True
    assert "hidden" in str(res_hide.data).lower()

    # 3. All attempts fail -> returns informative error with technical details
    client_all_fail = FakeAdbClient(
        responses={
            f"uninstall {pkg}": fail,
            f"pm uninstall --user 0 {pkg}": fail,
            f"cmd package uninstall --user 0 {pkg}": fail,
            f"pm disable-user --user 0 {pkg}": fail,
            f"pm hide --user 0 {pkg}": fail,
        }
    )
    res_fail = PackageManager(
        client_all_fail, OperationManager(bus, state), bus, state
    ).uninstall_package("emulator-5554", pkg, force_system=True)
    assert res_fail.success is False
    assert "protected" in res_fail.error_message.lower()
    assert res_fail.error is not None
    assert res_fail.error.technical_details is not None
    assert "pm uninstall --user 0" in res_fail.error.technical_details
    assert "pm disable-user --user 0" in res_fail.error.technical_details
    assert "pm hide --user 0" in res_fail.error.technical_details
