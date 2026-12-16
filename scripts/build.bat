@echo off
setlocal EnableDelayedExpansion

set "REPO_ROOT=%~dp0.."
pushd "%REPO_ROOT%"

:: Locate virtual environment (prefer repository-local .venv)
set "VENV_DIR="
if exist "%REPO_ROOT%\.venv\Scripts\python.exe" (
    set "VENV_DIR=%REPO_ROOT%\.venv"
) else if exist "%USERPROFILE%\.venv\Scripts\python.exe" (
    "%USERPROFILE%\.venv\Scripts\python.exe" -c "import a11yadbui" >nul 2>&1
    if not errorlevel 1 (
        set "VENV_DIR=%USERPROFILE%\.venv"
    )
)

if "%VENV_DIR%"=="" (
    echo [ERROR] Virtual environment not found at "%REPO_ROOT%\.venv".
    echo Please run scripts\setup_env.bat first to set up the build environment.
    popd
    exit /b 1
)

:: Verify cx_Freeze is installed
"%VENV_DIR%\Scripts\python.exe" -c "import cx_Freeze" >nul 2>&1
if errorlevel 1 (
    echo [ERROR] cx_Freeze is not installed in virtual environment "%VENV_DIR%".
    echo Please run scripts\setup_env.bat to install development dependencies.
    popd
    exit /b 1
)

:: Ensure a11yadbui is importable / installed in the virtual environment
"%VENV_DIR%\Scripts\python.exe" -c "import a11yadbui" >nul 2>&1
if errorlevel 1 (
    echo [INFO] Installing 'a11yadbui' in editable mode into "%VENV_DIR%" ...
    "%VENV_DIR%\Scripts\python.exe" -m pip install -e "%REPO_ROOT%"
    if errorlevel 1 (
        echo [ERROR] Failed to install 'a11yadbui' in virtual environment.
        popd
        exit /b 1
    )
)

:: Verify source language packages exist
if not exist "%REPO_ROOT%\languages\en\language.json" (
    echo [ERROR] Required language file missing: languages\en\language.json
    popd
    exit /b 1
)
if not exist "%REPO_ROOT%\languages\ar\language.json" (
    echo [ERROR] Required language file missing: languages\ar\language.json
    popd
    exit /b 1
)

:: Check if A11yAdbUI.exe is currently running and locking previous build output
tasklist /FI "IMAGENAME eq A11yAdbUI.exe" 2>nul | find /I "A11yAdbUI.exe" >nul 2>&1
if not errorlevel 1 (
    echo [ERROR] A11yAdbUI.exe is currently running.
    echo Running instances lock build artifacts and cause cx-Freeze to fail with:
    echo   "error: the build_exe directory cannot be cleaned"
    echo Please close A11yAdbUI.exe before building.
    popd
    exit /b 1
)

:: Clean previous build directories before running cx-Freeze
echo Cleaning previous build artifacts ...
set "CLEAN_FAILED=0"
if exist "%REPO_ROOT%\build" (
    echo Removing build\ ...
    rmdir /s /q "%REPO_ROOT%\build" >nul 2>&1
    if exist "%REPO_ROOT%\build" (
        echo [ERROR] Failed to remove directory: "%REPO_ROOT%\build"
        echo Files or folders inside build\ are locked by another process.
        set "CLEAN_FAILED=1"
    )
)
if exist "%REPO_ROOT%\dist" (
    echo Removing dist\ ...
    rmdir /s /q "%REPO_ROOT%\dist" >nul 2>&1
    if exist "%REPO_ROOT%\dist" (
        echo [ERROR] Failed to remove directory: "%REPO_ROOT%\dist"
        echo Files inside dist\ like dist\A11yAdbUI\A11yAdbUI.exe or DLLs are locked.
        echo A previous build of A11yAdbUI may still be running in the background.
        echo Please terminate A11yAdbUI.exe or close any process using files in dist\ and try again.
        set "CLEAN_FAILED=1"
    )
)
if "!CLEAN_FAILED!"=="1" (
    echo [ERROR] Pre-build cleanup failed. Cannot proceed with build while output is locked.
    popd
    exit /b 1
)

echo ========================================================
echo Generating HTML documentation from Markdown ...
echo ========================================================
"%VENV_DIR%\Scripts\python.exe" "%REPO_ROOT%\scripts\build_docs.py"
if errorlevel 1 (
    echo [ERROR] Documentation generation failed.
    popd
    exit /b 1
)

echo ========================================================
echo Building A11yAdbUI standalone distribution with cx-Freeze
echo ========================================================

"%VENV_DIR%\Scripts\python.exe" setup.py build_exe
if errorlevel 1 (
    echo [ERROR] cx-Freeze build failed.
    popd
    exit /b 1
)

:: Verify executable was produced
if not exist "%REPO_ROOT%\dist\A11yAdbUI\A11yAdbUI.exe" (
    echo [ERROR] Build completed but executable was not found at: dist\A11yAdbUI\A11yAdbUI.exe
    popd
    exit /b 1
)

:: Ensure languages directory is prepared in the distribution folder
if not exist "%REPO_ROOT%\dist\A11yAdbUI\languages\en\language.json" (
    echo [INFO] Copying languages directory to distribution output ...
    xcopy /E /I /Y "%REPO_ROOT%\languages" "%REPO_ROOT%\dist\A11yAdbUI\languages" >nul
)

if not exist "%REPO_ROOT%\dist\A11yAdbUI\languages\en\language.json" (
    echo [ERROR] Distribution missing required language files: dist\A11yAdbUI\languages\en\language.json
    popd
    exit /b 1
)
if not exist "%REPO_ROOT%\dist\A11yAdbUI\languages\ar\language.json" (
    echo [ERROR] Distribution missing required language files: dist\A11yAdbUI\languages\ar\language.json
    popd
    exit /b 1
)

:: Copy platform-tools if present in repository root
if exist "%REPO_ROOT%\platform-tools\adb.exe" (
    echo [INFO] Bundling platform-tools into distribution output ...
    if not exist "%REPO_ROOT%\dist\A11yAdbUI\platform-tools" mkdir "%REPO_ROOT%\dist\A11yAdbUI\platform-tools"
    xcopy /E /I /Y "%REPO_ROOT%\platform-tools" "%REPO_ROOT%\dist\A11yAdbUI\platform-tools" >nul
)

echo ========================================================
echo Standalone distribution prepared successfully.
echo Output directory: dist\A11yAdbUI
echo ========================================================
:: Locate Inno Setup compiler (ISCC.exe)
set "ISCC_EXE="
if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC_EXE=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not defined ISCC_EXE if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set "ISCC_EXE=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if not defined ISCC_EXE if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC_EXE=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not defined ISCC_EXE (
    for /f "delims=" %%i in ('where iscc.exe 2^>nul') do set "ISCC_EXE=%%i"
)

if not defined ISCC_EXE (
    echo [ERROR] Inno Setup compiler ISCC.exe not found.
    echo Please install Inno Setup 6 or add ISCC.exe to system PATH.
    popd
    exit /b 1
)

echo ========================================================
echo Compiling Inno Setup installer with:
echo "%ISCC_EXE%"
echo ========================================================

if not exist "%REPO_ROOT%\installer\A11yAdbUI.iss" (
    echo [ERROR] Inno Setup script not found at: installer\A11yAdbUI.iss
    popd
    exit /b 1
)

for /f "usebackq delims=" %%v in (`call "%VENV_DIR%\Scripts\python.exe" -c "import sys; sys.path.insert(0, 'src'); import a11yadbui; print(a11yadbui.__version__.strip())"`) do set "APP_VERSION=%%v"
if "%APP_VERSION%"=="" (
    echo [ERROR] Could not determine application version from a11yadbui.__version__.
    popd
    exit /b 1
)
set "INSTALLER_NAME=A11yAdbUI_Windows_Installer_v%APP_VERSION%.exe"

"%ISCC_EXE%" "/DMyAppVersion=%APP_VERSION%" "%REPO_ROOT%\installer\A11yAdbUI.iss"
if errorlevel 1 (
    echo [ERROR] Inno Setup installer compilation failed.
    popd
    exit /b 1
)

if not exist "%REPO_ROOT%\dist\installer\%INSTALLER_NAME%" (
    echo [ERROR] Installer compilation completed but output not found at: dist\installer\%INSTALLER_NAME%
    popd
    exit /b 1
)

echo ========================================================
echo Build and Installer compilation succeeded!
echo Standalone App: dist\A11yAdbUI\A11yAdbUI.exe
echo Installer Setup: dist\installer\%INSTALLER_NAME%
echo ========================================================

popd
exit /b 0
