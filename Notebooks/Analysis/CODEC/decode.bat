@echo off
rem Descomprime um ficheiro produzido pelo encode.
rem   Uso: decode.bat entrada.opw saida.tiff [-v]
setlocal
cd /d "%~dp0"

set "MARCA=.codec_pronto"

rem --- interpretador de Python -------------------------------------------
set "PY="
where python >nul 2>&1
if not errorlevel 1 set "PY=python"
if not defined PY (
    where py >nul 2>&1
    if not errorlevel 1 set "PY=py -3"
)
if not defined PY (
    echo erro: Python nao encontrado no PATH
    exit /b 1
)

rem --- fases 1 e 2: so na primeira execucao -------------------------------
if exist "%MARCA%" goto :fase3

rem fase 1: pasta codec ou codec.zip
if exist "codec\__init__.py" (
    echo pasta "codec" encontrada.
    goto :fase2
)
if not exist "codec.zip" (
    echo erro: nao encontrei a pasta "codec" nem o ficheiro "codec.zip"
    exit /b 1
)
echo a descomprimir codec.zip ...
%PY% -c "import zipfile; zipfile.ZipFile('codec.zip').extractall('.')"
if errorlevel 1 (
    echo erro: falhou a descompressao de codec.zip
    exit /b 1
)
if not exist "codec\__init__.py" (
    echo erro: codec.zip nao continha a pasta "codec"
    exit /b 1
)
echo codec.zip descomprimido.

:fase2
if not exist "requirements.txt" (
    echo aviso: requirements.txt nao encontrado.
    goto :marcar
)
echo.
echo O codec precisa destes pacotes:
%PY% -c "import sys; [print('   -', l.strip()) for l in open('requirements.txt') if l.strip() and not l.lstrip().startswith('#')]"
echo.
set "RESP="
set /p "RESP=Instalar agora? [s/N] "
if /i "%RESP%"=="s" goto :instalar
if /i "%RESP%"=="y" goto :instalar
echo instalacao ignorada; a continuar.
goto :marcar

:instalar
%PY% -m pip install -r requirements.txt
if errorlevel 1 echo aviso: a instalacao falhou; a continuar na mesma.

:marcar
type nul > "%MARCA%"
attrib +h "%MARCA%" >nul 2>&1
echo preparacao concluida (apague %MARCA% para a repetir).
echo.

rem --- fase 3: descomprimir ------------------------------------------------
:fase3
if "%~2"=="" (
    echo uso: %~nx0 entrada.opw saida.tiff [-v]
    exit /b 2
)
%PY% -m codec.main -d %*
exit /b %errorlevel%
