"""cx_Freeze build configuration for A11yAdbUI."""

import re
import sys
from pathlib import Path


def _read_version() -> str:
    """Read the single source of truth: a11yadbui.__version__."""
    init_file = Path(__file__).resolve().parent / "src" / "a11yadbui" / "__init__.py"
    match = re.search(r'^__version__\s*=\s*"([^"]+)"', init_file.read_text(encoding="utf-8"), re.M)
    if not match:
        raise RuntimeError("Could not determine version from src/a11yadbui/__init__.py")
    return match.group(1)


try:
    import PySide6
    from cx_Freeze import Executable, setup

    # "gui" on Windows suppresses the console window for a clean desktop GUI experience.
    base = "gui" if sys.platform == "win32" else None

    pyside_dir = Path(PySide6.__file__).resolve().parent

    # Unused plugin and QML directories to exclude from the distribution
    bin_path_excludes = [
        pyside_dir / "qml",
        pyside_dir / "plugins" / "assetimporters",
        pyside_dir / "plugins" / "canbus",
        pyside_dir / "plugins" / "designer",
        pyside_dir / "plugins" / "geometryloaders",
        pyside_dir / "plugins" / "geoservices",
        pyside_dir / "plugins" / "multimedia",
        pyside_dir / "plugins" / "networkaccess",
        pyside_dir / "plugins" / "networkinformation",
        pyside_dir / "plugins" / "position",
        pyside_dir / "plugins" / "printsupport",
        pyside_dir / "plugins" / "qmllint",
        pyside_dir / "plugins" / "qmltooling",
        pyside_dir / "plugins" / "renderers",
        pyside_dir / "plugins" / "renderplugins",
        pyside_dir / "plugins" / "sceneparsers",
        pyside_dir / "plugins" / "scenegraph",
        pyside_dir / "plugins" / "scxmldatamodel",
        pyside_dir / "plugins" / "sensors",
        pyside_dir / "plugins" / "sqldrivers",
        pyside_dir / "plugins" / "texttospeech",
        pyside_dir / "plugins" / "virtualkeyboard",
        pyside_dir / "plugins" / "webview",
    ]

    build_exe_options = {
        "build_exe": "dist/A11yAdbUI",
        "packages": [
            "a11yadbui",
        ],
        "includes": [
            "PySide6.QtCore",
            "PySide6.QtGui",
            "PySide6.QtWidgets",
        ],
        "excludes": [
            # Development, testing, and linting tooling
            "pytest",
            "pytest_cov",
            "coverage",
            "mypy",
            "mypy_extensions",
            "ruff",
            "pre_commit",
            "cx_Freeze",
            # Unused Python standard library modules
            "tkinter",
            "unittest",
            "test",
            "distutils",
            "setuptools",
            "pip",
            "wheel",
            "pydoc",
            "idlelib",
            "pdb",
            # Unused PySide6 / Qt modules
            "PySide6.QtWebEngineCore",
            "PySide6.QtWebEngineWidgets",
            "PySide6.QtWebEngineQuick",
            "PySide6.QtWebEngine",
            "PySide6.QtWebChannel",
            "PySide6.QtWebView",
            "PySide6.QtQml",
            "PySide6.QtQuick",
            "PySide6.QtQuickWidgets",
            "PySide6.QtQuickControls2",
            "PySide6.QtQuick3D",
            "PySide6.QtDesigner",
            "PySide6.Qt3DCore",
            "PySide6.Qt3DRender",
            "PySide6.Qt3DInput",
            "PySide6.Qt3DAnimation",
            "PySide6.Qt3DLogic",
            "PySide6.Qt3DExtras",
            "PySide6.QtPdf",
            "PySide6.QtPdfWidgets",
            "PySide6.QtNetwork",
            "PySide6.QtNetworkAuth",
            "PySide6.QtHttpServer",
            "PySide6.QtWebSockets",
            "PySide6.QtSql",
            "PySide6.QtTest",
            "PySide6.QtSvg",
            "PySide6.QtSvgWidgets",
            "PySide6.QtUiTools",
            "PySide6.QtHelp",
            "PySide6.QtPositioning",
            "PySide6.QtMultimedia",
            "PySide6.QtMultimediaWidgets",
            "PySide6.QtSensors",
            "PySide6.QtSerialPort",
            "PySide6.QtSerialBus",
            "PySide6.QtBluetooth",
            "PySide6.QtLocation",
            "PySide6.QtPrintSupport",
            "PySide6.QtStateMachine",
            "PySide6.QtTextToSpeech",
            "PySide6.QtVirtualKeyboard",
            "PySide6.QtXml",
            "PySide6.QtOpenGL",
            "PySide6.QtOpenGLWidgets",
            "PySide6.QtRemoteObjects",
            "PySide6.QtScxml",
            "PySide6.QtSpatialAudio",
            "PySide6.QtNfc",
            "PySide6.QtCharts",
            "PySide6.QtDataVisualization",
            "PySide6.QtGraphs",
            "PySide6.QtGraphsWidgets",
            "PySide6.QtShaderTools",
        ],
        "bin_excludes": [
            # Qt WebEngine / WebView components
            "Qt6WebEngineCore.dll",
            "Qt6WebEngineWidgets.dll",
            "Qt6WebEngineQuick*.dll",
            "Qt6WebChannel*.dll",
            "QtWebEngineProcess.exe",
            "Qt6WebView*.dll",
            # Software OpenGL fallback
            "opengl32sw.dll",
            "d3dcompiler_47.dll",
            # FFmpeg multimedia libraries
            "avcodec*.dll",
            "avformat*.dll",
            "avutil*.dll",
            "swscale*.dll",
            "swresample*.dll",
            # Qt Quick / QML components
            "Qt6Quick*.dll",
            "Qt6Qml*.dll",
            "pyside6qml*.dll",
            # Qt Designer components
            "Qt6Designer*.dll",
            # Qt 3D components
            "Qt63D*.dll",
            # Qt PDF components
            "Qt6Pdf*.dll",
            # Qt Network / WebSockets / Server binaries
            "Qt6Network.dll",
            "QtNetwork.pyd",
            "Qt6NetworkAuth*.dll",
            "Qt6HttpServer*.dll",
            "Qt6WebSockets*.dll",
            # Qt SQL binaries
            "Qt6Sql.dll",
            # Visualization & Charts
            "Qt6Graphs*.dll",
            "Qt6Charts*.dll",
            "Qt6DataVisualization*.dll",
            "Qt6ShaderTools*.dll",
            "Qt6CanvasPainter*.dll",
            # Other unused Qt secondary libraries
            "Qt6Multimedia*.dll",
            "Qt6OpenGL*.dll",
            "Qt6DBus.dll",
            "Qt6UiTools.dll",
            "Qt6Help.dll",
            "Qt6Positioning*.dll",
            "Qt6VirtualKeyboard*.dll",
            "Qt6Lottie*.dll",
            "Qt6StateMachine*.dll",
            "Qt6PrintSupport.dll",
            "Qt6Xml.dll",
            "Qt6Concurrent.dll",
            "Qt6Labs*.dll",
            "Qt6Test.dll",
            "Qt6Sensors*.dll",
            "Qt6SerialPort.dll",
            "Qt6SerialBus.dll",
            "Qt6Bluetooth.dll",
            "Qt6Location.dll",
            "Qt6TextToSpeech.dll",
            "Qt6RemoteObjects*.dll",
            "Qt6Scxml*.dll",
            "Qt6SpatialAudio.dll",
            "Qt6Nfc.dll",
        ],
        "bin_path_excludes": bin_path_excludes,
        "include_files": [
            ("languages", "languages"),
            ("docs", "docs"),
            ("resources/android-bridge", "resources/android-bridge"),
            *(
                [("platform-tools", "platform-tools")]
                if (
                    (Path("platform-tools") / "adb.exe").is_file()
                    or (Path("platform-tools") / "adb").is_file()
                )
                else []
            ),
        ],
    }

    executables = [
        Executable(
            script="src/a11yadbui/__main__.py",
            base=base,
            target_name="A11yAdbUI.exe" if sys.platform == "win32" else "A11yAdbUI",
        ),
    ]

    setup(
        name="A11yAdbUI",
        version=_read_version(),
        description="An accessible graphical user interface for Android Debug Bridge (ADB)",
        options={"build_exe": build_exe_options},
        executables=executables,
    )
except ImportError:
    # Fallback when pip/setuptools invokes setup.py during environment setup
    # before development dependencies (like cx_Freeze) are installed in the build environment.
    from setuptools import setup

    setup()
