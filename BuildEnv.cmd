@echo off
for /f "usebackq delims=" %%i in (`"%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "VSROOT=%%i"
if not defined VSROOT exit /b 1
call "%VSROOT%\VC\Auxiliary\Build\vcvars64.bat" || exit /b 1
if not defined VCPKG_ROOT set "VCPKG_ROOT=%VSROOT%\VC\vcpkg"
set "PATH=%VSROOT%\Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin;%VSROOT%\Common7\IDE\CommonExtensions\Microsoft\CMake\Ninja;%PATH%"
set "VCPKG_DOWNLOADS=%CD%\build\downloads"
set "X_VCPKG_REGISTRIES_CACHE=%CD%\build\registry"
if not exist "%X_VCPKG_REGISTRIES_CACHE%" mkdir "%X_VCPKG_REGISTRIES_CACHE%"
set "VCPKG_DISABLE_METRICS=1"
if not exist "%VCPKG_ROOT%\vcpkg.exe" (
  echo Could not find vcpkg.exe under "%VCPKG_ROOT%".
  exit /b 1
)
set "VCPKG_DEFAULT_TRIPLET=x64-windows-static-md"
set "VCPKG_DEFAULT_BINARY_CACHE=%CD%\build\binary-cache"
if not exist "%VCPKG_DEFAULT_BINARY_CACHE%" mkdir "%VCPKG_DEFAULT_BINARY_CACHE%"
exit /b 0
