GSSAR | Release 2 | Modified edition of the original GSSAR

Windows x64 build
Install Visual Studio with Desktop development with C++, CMake, Ninja,
vcpkg and .NET Framework 4.8. Set VCPKG_ROOT if using standalone vcpkg.
Run Build.cmd from this folder. The first build needs internet access for
glad, glfw3 and zlib. Outputs are build/GSSAR.exe and build/GSSAR-Blender.zip.
Run BuildClips.cmd for GSSARClips.exe. Put the original gssar_probe.exe
from the Windows release next to GSSARClips.exe for animation extraction.
This external helper is distributed as a binary in the Windows release.
Keep the Python modules beside GSSAR.exe for Blender integration.

The C++ dependencies are included under deps and track. See their licenses.
Internal gassar_pc identifiers remain compatible with existing Blender data.

Includes Blender add-on 1.49.0. See Whats New.txt and GSSAR Quick Manual.html.
