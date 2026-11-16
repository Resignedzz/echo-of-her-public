@echo off
chcp 65001 >nul
echo ============================================
echo   Echo of Her - 下载语音识别模型
echo ============================================
echo.
echo 从 hf-mirror.com 下载 faster-whisper small 模型 (~500MB)
echo 下载完成后会自动验证
echo.

cd /d "F:\echo-of-her"

REM 清理之前下载坏了的缓存
if exist "%USERPROFILE%\.cache\huggingface\hub\models--Systran--faster-whisper-small" (
    echo 清理旧缓存...
    rmdir /s /q "%USERPROFILE%\.cache\huggingface\hub\models--Systran--faster-whisper-small"
)

echo 开始下载...
E:\python\python.exe -c "import os; os.environ['HF_ENDPOINT']='https://hf-mirror.com'; from faster_whisper import WhisperModel; print('Loading small model (this may take 5-15 min)...'); m=WhisperModel('small', device='cpu', compute_type='int8', num_workers=2); print('DONE! Model loaded successfully')"

if %ERRORLEVEL% EQU 0 (
    echo.
    echo ============================================
    echo   ✅ 模型下载完成！可以启动 Echo of Her 了
    echo ============================================
) else (
    echo.
    echo ============================================
    echo   ❌ 下载失败，请重试
    echo ============================================
)

pause
