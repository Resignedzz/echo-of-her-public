; Echo of Her — 自定义安装脚本（electron-builder nsis.include）
;
; 升级安装时，旧版本的卸载会清空安装目录，导致 resources\echo.db 被删除。
; 这里在 .onInit 阶段（早于旧版本卸载与文件覆盖）把旧库复制到用户数据目录暂存，
; 仍由新版本首次启动时弹窗询问是否导入，不做自动导入。

!macro customInit
  ${If} ${FileExists} "$INSTDIR\resources\echo.db"
    CreateDirectory "$APPDATA\echo-of-her\legacy"
    Delete "$APPDATA\echo-of-her\legacy\echo.db"
    Delete "$APPDATA\echo-of-her\legacy\echo.db-wal"
    Delete "$APPDATA\echo-of-her\legacy\echo.db-shm"
    CopyFiles /SILENT "$INSTDIR\resources\echo.db" "$APPDATA\echo-of-her\legacy\echo.db"
    ${If} ${FileExists} "$INSTDIR\resources\echo.db-wal"
      CopyFiles /SILENT "$INSTDIR\resources\echo.db-wal" "$APPDATA\echo-of-her\legacy\echo.db-wal"
    ${EndIf}
    ${If} ${FileExists} "$INSTDIR\resources\echo.db-shm"
      CopyFiles /SILENT "$INSTDIR\resources\echo.db-shm" "$APPDATA\echo-of-her\legacy\echo.db-shm"
    ${EndIf}
  ${EndIf}
!macroend
