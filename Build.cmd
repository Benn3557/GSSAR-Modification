@echo off
setlocal
cd /d "%~dp0"
call "%~dp0BuildEnv.cmd" || exit /b 1
set "INSTALL=ON"
if exist "build\vcpkg_installed\x64-windows-static-md\lib\glad.lib" if exist "build\vcpkg_installed\x64-windows-static-md\lib\glfw3.lib" if exist "build\vcpkg_installed\x64-windows-static-md\lib\zs.lib" set "INSTALL=OFF"
if "%INSTALL%"=="ON" if /i not "%~1"=="refresh" if exist "OfflinePackages\x64-windows-static-md\lib\glad.lib" (
  xcopy "OfflinePackages" "build\vcpkg_installed\" /E /I /Y /Q >nul || exit /b 1
  set "INSTALL=OFF"
)
if /i "%~1"=="refresh" set "INSTALL=ON"
cmake -S . -DVCPKG_MANIFEST_INSTALL=%INSTALL% -DVCPKG_APPLOCAL_DEPS=OFF "-DCMAKE_MAKE_PROGRAM=%VSROOT%/Common7/IDE/CommonExtensions/Microsoft/CMake/Ninja/ninja.exe" -B build -G Ninja -DCMAKE_BUILD_TYPE=Release "-DCMAKE_TOOLCHAIN_FILE=%VCPKG_ROOT%\scripts\buildsystems\vcpkg.cmake" -DVCPKG_TARGET_TRIPLET=x64-windows-static-md || exit /b 1
cmake --build build --parallel 4


