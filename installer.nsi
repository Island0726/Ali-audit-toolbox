; 审计九部小工具 NSIS 安装脚本
;
; 用法:
;   1. 先运行: python -m PyInstaller xindongtool.spec --noconfirm
;   2. 再运行: makensis /DAPP_VERSION=1.0.0 installer.nsi
; 产物: dist\XindongTool-Setup-<版本>.exe
;
; 注意: 本文件必须以 UTF-8 (带 BOM) 保存，否则中文会乱码。

Unicode True

!ifndef APP_VERSION
  !define APP_VERSION "1.0.4"
!endif

!define APP_NAME "审计九部小工具"
!define APP_DIR_NAME "XindongTool"
!define APP_EXE "XindongTool.exe"
!define PRODUCT_PUBLISHER "Audit Toolbox"

Name "${APP_NAME} ${APP_VERSION}"
OutFile "dist\XindongTool-Setup-${APP_VERSION}.exe"
InstallDir "$PROGRAMFILES64\${APP_DIR_NAME}"
InstallDirRegKey HKLM "Software\${APP_NAME}" "InstallDir"
RequestExecutionLevel admin

; ---------- 页面 ----------
Page directory
Page instfiles
UninstPage uninstConfirm
UninstPage instfiles

; ---------- 安装段 ----------
Section "Install"
    SetOutPath "$INSTDIR"

    ; 复制整个 onedir 目录（exe + 所有依赖库）
    File /r "dist\${APP_DIR_NAME}\*.*"

    ; 注册表：卸载信息（控制面板可见）
    WriteRegStr HKLM "Software\${APP_NAME}" "InstallDir" "$INSTDIR"
    WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APP_NAME}" "DisplayName" "${APP_NAME}"
    WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APP_NAME}" "DisplayVersion" "${APP_VERSION}"
    WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APP_NAME}" "Publisher" "${PRODUCT_PUBLISHER}"
    WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APP_NAME}" "InstallLocation" "$INSTDIR"
    WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APP_NAME}" "UninstallString" "$INSTDIR\uninstall.exe"
    WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APP_NAME}" "DisplayIcon" "$INSTDIR\${APP_EXE}"
    WriteRegDWORD HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APP_NAME}" "NoModify" 1
    WriteRegDWORD HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APP_NAME}" "NoRepair" 1

    ; 快捷方式：开始菜单 + 桌面
    CreateDirectory "$SMPROGRAMS\${APP_NAME}"
    CreateShortcut "$SMPROGRAMS\${APP_NAME}\${APP_NAME}.lnk" "$INSTDIR\${APP_EXE}"
    CreateShortcut "$DESKTOP\${APP_NAME}.lnk" "$INSTDIR\${APP_EXE}"

    ; 卸载器
    WriteUninstaller "$INSTDIR\uninstall.exe"
SectionEnd

; ---------- 卸载段 ----------
Section "Uninstall"
    ; 结束运行中的进程（失败则提示用户手动关闭）
    nsExec::ExecToLog 'taskkill /f /im "${APP_EXE}"'
    Sleep 500

    Delete "$INSTDIR\uninstall.exe"
    RMDir /r "$INSTDIR"

    Delete "$DESKTOP\${APP_NAME}.lnk"
    RMDir /r "$SMPROGRAMS\${APP_NAME}"

    DeleteRegKey HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APP_NAME}"
    DeleteRegKey HKLM "Software\${APP_NAME}"
SectionEnd
