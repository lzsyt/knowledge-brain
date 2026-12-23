@echo off
setlocal
rem Pass the 4.2.0 Ubuntu source tarball generated from this exact checkout.
if "%~1"=="" exit /b 64
set "ENGINE=%~f1"
if not exist "%ENGINE%" exit /b 66
set "FX=%SystemRoot%\Microsoft.NET\Framework64\v4.0.30319"
pushd "%~dp0" || exit /b 1
"%FX%\csc.exe" /nologo /target:winexe /platform:x64 /codepage:65001 /optimize+ ^
  /out:KnowledgeBrain.exe /resource:Desktop.xaml,Desktop.xaml /resource:bridge.sh,bridge.sh ^
  /resource:"%ENGINE%",engine.tar.gz /reference:System.Web.Extensions.dll /reference:System.Xaml.dll ^
  /reference:"%FX%\WPF\PresentationCore.dll" /reference:"%FX%\WPF\PresentationFramework.dll" ^
  /reference:"%FX%\WPF\WindowsBase.dll" Program.cs Bridge.cs Desktop.cs
set "RC=%ERRORLEVEL%"
popd
exit /b %RC%
