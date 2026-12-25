@echo off
cd /d "%~dp0"
"%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /target:winexe /platform:x64 /r:System.Web.Extensions.dll /r:System.Numerics.dll /r:System.Numerics.Vectors.dll /out:GSSARClips.exe ClipEditor.cs
