@echo off
chcp 65001 >nul
setlocal EnableExtensions EnableDelayedExpansion

cd /d "%~dp0"

set "PYTHON_EXE=python"
if exist "%~dp0venv\Scripts\python.exe" set "PYTHON_EXE=%~dp0venv\Scripts\python.exe"

set "BENCHMARK_ROOT=%~dp0data\benchmark_suite_real"
set "CAPTURE_ARGS="
set "REGRESSION_ARGS="
set "PARSE_REGRESSION_ARGS="
set "REGRESSION_ONLY="
set "SKIP_PETCLINIC_IN_CAPTURE="

:parse_args
if "%~1"=="" goto after_parse

if "%~1"=="--" (
    set "PARSE_REGRESSION_ARGS=1"
    shift
    goto parse_args
)

if /I "%~1"=="--regression-only" (
    set "REGRESSION_ONLY=1"
    shift
    goto parse_args
)

if defined PARSE_REGRESSION_ARGS (
    set "REGRESSION_ARGS=!REGRESSION_ARGS! %1"
    shift
    goto parse_args
)

if /I "%~1"=="--output" (
    if "%~2"=="" (
        echo [错误] --output 后缺少目录参数
        exit /b 1
    )
    set "BENCHMARK_ROOT=%~f2"
    set "CAPTURE_ARGS=!CAPTURE_ARGS! --output "%~2""
    shift
    shift
    goto parse_args
)

if /I "%~1"=="--skip-petclinic" set "SKIP_PETCLINIC_IN_CAPTURE=1"

set "CAPTURE_ARGS=!CAPTURE_ARGS! %1"
shift
goto parse_args

:after_parse
"%PYTHON_EXE%" --version >nul 2>&1
if errorlevel 1 (
    echo [错误] 未找到可用的 Python 解释器
    exit /b 1
)

echo ============================================
echo    Petclinic Benchmark + Regression
echo ============================================
echo [配置] Python: %PYTHON_EXE%
echo [配置] Benchmark Root: %BENCHMARK_ROOT%
if defined REGRESSION_ONLY (
    echo [配置] Mode: regression-only
) else (
    echo [配置] Mode: capture-plus-regression
)
echo.

if defined REGRESSION_ONLY goto run_regression

if defined SKIP_PETCLINIC_IN_CAPTURE (
    echo [错误] 联动回归模式不支持直接使用 --skip-petclinic
    echo [提示] 如需复验已有 benchmark 产物，请改用:
    echo        run_benchmark_regression.bat --regression-only --output ^<benchmark_root^> -- [回归参数]
    exit /b 1
)

echo [阶段 1/2] 生成或刷新 benchmark 数据...
call "%~dp0capture_petclinic_benchmark.bat" !CAPTURE_ARGS!
set "CAPTURE_EXIT_CODE=%ERRORLEVEL%"
if not "%CAPTURE_EXIT_CODE%"=="0" (
    echo [错误] benchmark 采集失败，退出码 %CAPTURE_EXIT_CODE%
    exit /b %CAPTURE_EXIT_CODE%
)

echo.
:run_regression
echo [阶段 2/2] 执行正式回归测试...
"%PYTHON_EXE%" scripts\test_dataflow.py --benchmark-root "%BENCHMARK_ROOT%" !REGRESSION_ARGS!
set "REGRESSION_EXIT_CODE=%ERRORLEVEL%"
if not "%REGRESSION_EXIT_CODE%"=="0" (
    echo [错误] 回归测试失败，退出码 %REGRESSION_EXIT_CODE%
    exit /b %REGRESSION_EXIT_CODE%
)

echo.
if defined REGRESSION_ONLY (
    echo [完成] 已完成 benchmark 正式回归
) else (
    echo [完成] benchmark 采集与正式回归均已通过
)
exit /b 0