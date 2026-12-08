@echo off
setlocal EnableExtensions EnableDelayedExpansion
title NEXUS AI Assistant
cd /d "%~dp0"

echo [NEXUS] Initializing NEXUS Desktop-Local HTTPS Application...

:: 1. Detect Python 3.10+ Interpreter with Flask and cryptography
set "PYTHON_EXE="

if exist "%~dp0.venv\Scripts\python.exe" (
    "%~dp0.venv\Scripts\python.exe" -c "import sys, flask, cryptography; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
    if not errorlevel 1 (
        set "PYTHON_EXE=%~dp0.venv\Scripts\python.exe"
        goto :python_ready
    )
)

if exist "%~dp0venv\Scripts\python.exe" (
    "%~dp0venv\Scripts\python.exe" -c "import sys, flask, cryptography; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
    if not errorlevel 1 (
        set "PYTHON_EXE=%~dp0venv\Scripts\python.exe"
        goto :python_ready
    )
)

py -3 -c "import sys, flask, cryptography; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if not errorlevel 1 (
    for /f "delims=" %%I in ('py -3 -c "import sys; print(sys.executable)" 2^>nul') do (
        set "PYTHON_EXE=%%I"
        goto :python_ready
    )
)

python -c "import sys, flask, cryptography; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if not errorlevel 1 (
    for /f "delims=" %%I in ('python -c "import sys; print(sys.executable)" 2^>nul') do (
        set "PYTHON_EXE=%%I"
        goto :python_ready
    )
)

echo [NEXUS ERROR] Python 3.10+ with Flask and cryptography was not detected.
echo [NEXUS ERROR] Install dependencies into .venv: pip install -r requirements.txt
exit /b 1

:python_ready
:: 2. Step 1 - Certificate Provisioning and Identity Validation
if not defined NEXUS_TLS_CERT set "NEXUS_TLS_CERT=%~dp0data\tls\nexus-server.crt"
if not defined NEXUS_TLS_KEY set "NEXUS_TLS_KEY=%~dp0data\tls\nexus-server.key"
if not defined NEXUS_TLS_CA_CERT set "NEXUS_TLS_CA_CERT=%~dp0data\tls\nexus-ca.crt"
set "NEXUS_TLS_ENABLED=1"

set "NEXUS_CA_SHA256="
set "NEXUS_LEAF_SHA256="
for /f "tokens=1,2 delims==" %%A in ('call "%PYTHON_EXE%" -c "import hashlib, ipaddress, os, sys; from datetime import datetime, timezone; from cryptography import x509; from cryptography.hazmat.primitives import serialization; ca_p=os.environ['NEXUS_TLS_CA_CERT']; cert_p=os.environ['NEXUS_TLS_CERT']; key_p=os.environ['NEXUS_TLS_KEY']; [sys.exit(2) for p in (ca_p, cert_p, key_p) if not os.path.isfile(p)]; ca=x509.load_pem_x509_certificate(open(ca_p,'rb').read()); leaf=x509.load_pem_x509_certificate(open(cert_p,'rb').read()); now=datetime.now(timezone.utc); bc=ca.extensions.get_extension_for_class(x509.BasicConstraints).value; ku=ca.extensions.get_extension_for_class(x509.KeyUsage).value; san=leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value; assert bc.ca and ku.key_cert_sign; assert (not ca.not_valid_before_utc.__gt__(now)) and (not now.__gt__(ca.not_valid_after_utc)); assert (not leaf.not_valid_before_utc.__gt__(now)) and (not now.__gt__(leaf.not_valid_after_utc)); assert leaf.issuer == ca.subject; dns=[n.lower() for n in san.get_values_for_type(x509.DNSName)]; ips=[str(i) for i in san.get_values_for_type(x509.IPAddress)]; assert 'localhost' in dns and '127.0.0.1' in ips; print('CA_SHA256=' + hashlib.sha256(ca.public_bytes(serialization.Encoding.DER)).hexdigest().upper()); print('LEAF_SHA256=' + hashlib.sha256(leaf.public_bytes(serialization.Encoding.DER)).hexdigest().lower())"') do (
    if "%%A"=="CA_SHA256" set "NEXUS_CA_SHA256=%%B"
    if "%%A"=="LEAF_SHA256" set "NEXUS_LEAF_SHA256=%%B"
)

if not defined NEXUS_CA_SHA256 (
    echo [NEXUS ERROR] Local TLS certificates are missing, expired, or invalid.
    echo [NEXUS ERROR] Run: "%PYTHON_EXE%" scripts\provision_local_tls.py
    exit /b 1
)
if not defined NEXUS_LEAF_SHA256 (
    echo [NEXUS ERROR] Failed to compute expected server leaf certificate DER SHA-256.
    exit /b 1
)

:: 3. Step 2 - Windows CurrentUser\Root CA Trust Inspection and Explicit Consent
set "CA_TRUST_STATE="
set "CONFLICT_THUMB="
for /f "tokens=1,2 delims==" %%A in ('powershell -NoProfile -NonInteractive -Command "$exp='%NEXUS_CA_SHA256%'; $sha=[System.Security.Cryptography.SHA256]::Create(); $certs=@(foreach($c in (Get-ChildItem -Path Cert:\CurrentUser\Root -ErrorAction Stop)){ if($c.Subject -like '*CN=NEXUS Local Root CA*'){$c} }); if($certs.Count -eq 0){'STATE=ABSENT'} else { $matched=$false; $first=''; foreach($c in $certs){ $h=[System.BitConverter]::ToString($sha.ComputeHash($c.RawData)).Replace('-','').ToUpper(); if(-not $first){$first=$h}; if($h -ieq $exp){$matched=$true} }; if($matched){'STATE=TRUSTED'} else {'STATE=CONFLICT'; 'CONFLICT='+$first} }" 2^>nul') do (
    if "%%A"=="STATE" set "CA_TRUST_STATE=%%B"
    if "%%A"=="CONFLICT" set "CONFLICT_THUMB=%%B"
)

if "%CA_TRUST_STATE%"=="TRUSTED" (
    echo [NEXUS] Local CA certificate is already trusted in CurrentUser\Root.
    goto :ca_ready
)

if "%CA_TRUST_STATE%"=="CONFLICT" (
    echo [NEXUS ERROR] Conflicting NEXUS Local Root CA already exists in CurrentUser\Root.
    echo [NEXUS ERROR] Existing thumbprint: %CONFLICT_THUMB%
    echo [NEXUS ERROR] Expected thumbprint: %NEXUS_CA_SHA256%
    echo [NEXUS ERROR] Remove the old CA manually before continuing:
    echo [NEXUS ERROR]   certutil -user -delstore Root %CONFLICT_THUMB%
    exit /b 1
)

if not "%CA_TRUST_STATE%"=="ABSENT" (
    echo [NEXUS ERROR] Unable to inspect Windows CurrentUser\Root certificate store.
    exit /b 1
)

echo.
echo [NEXUS] First-Run Local HTTPS CA Trust Consent
echo [NEXUS] NEXUS runs strictly over HTTPS ^(https://localhost:3000^) using a local Root CA.
echo [NEXUS] Installing this CA into your CurrentUser\Root store lets Edge/Chrome verify HTTPS without TLS bypasses.
echo [NEXUS] CA SHA-256 Fingerprint: %NEXUS_CA_SHA256%
echo [NEXUS] Note: Verify this fingerprint against the value printed when provision_local_tls.py was run.
echo.
set "CA_CONSENT="
set /p "CA_CONSENT=[NEXUS] Install NEXUS Local Root CA into CurrentUser\Root? [Y/N]: "
if /i not "!CA_CONSENT!"=="Y" (
    echo [NEXUS] CA trust declined. Aborting safely without launching browser.
    echo [NEXUS] To trust manually later, run: certutil -user -addstore Root "%NEXUS_TLS_CA_CERT%"
    exit /b 1
)

certutil -user -addstore Root "%NEXUS_TLS_CA_CERT%" >nul
if errorlevel 1 (
    echo [NEXUS ERROR] Failed to install NEXUS Local Root CA into CurrentUser\Root.
    exit /b 1
)
echo [NEXUS] Installed NEXUS Local Root CA into CurrentUser\Root.

:ca_ready
:: 4. Step 3 - Backend Startup and Port-3000 Listener Validation
netstat -ano -p tcp | findstr /R /C:":3000 .*LISTENING" >nul 2>&1
if not errorlevel 1 (
    echo [NEXUS] Port 3000 is already listening; verifying NEXUS TLS and service identity...
    goto :verify_https_ready
)

echo [NEXUS] Starting NEXUS HTTPS Backend Server using %PYTHON_EXE%...
start "NEXUS Backend Server" "%PYTHON_EXE%" -u server\server.py
echo [NEXUS] Waiting for HTTPS backend readiness on https://127.0.0.1:3000/api/health...

:verify_https_ready
set "READY_OK="
for /L %%i in (1,1,45) do (
    "%PYTHON_EXE%" -c "import hashlib, json, os, socket, ssl, sys; ca=os.environ['NEXUS_TLS_CA_CERT']; exp=os.environ['NEXUS_LEAF_SHA256']; ctx=ssl.create_default_context(cafile=ca); ctx.minimum_version=ssl.TLSVersion.TLSv1_2; s=socket.create_connection(('127.0.0.1',3000),timeout=2.0); ss=ctx.wrap_socket(s,server_hostname='127.0.0.1'); der=ss.getpeercert(binary_form=True); fp=hashlib.sha256(der).hexdigest().lower(); (ss.close(), sys.exit(3)) if not (fp == exp) else None; ss.sendall(b'GET /api/health HTTP/1.1\r\nHost: 127.0.0.1:3000\r\nConnection: close\r\n\r\n'); raw=b''; [raw:=raw+c for c in iter(lambda: ss.recv(4096), b'')]; ss.close(); head,_,body=raw.partition(b'\r\n\r\n'); status=int(head.splitlines()[0].split()[1]); data=json.loads(body.decode('utf-8')); sys.exit(0 if status==200 and data.get('status')=='ok' and data.get('healthy') is True and data.get('service')=='NEXUS Core Python Server' else 4)" >nul 2>&1
    if not errorlevel 1 (
        set "READY_OK=1"
        goto :server_ready
    )
    if errorlevel 3 if not errorlevel 4 (
        echo [NEXUS ERROR] Port 3000 listener failed cryptographic server certificate pinning or service identity check.
        echo [NEXUS ERROR] Possible unrelated listener or mismatched certificate on port 3000. Aborting safely.
        exit /b 1
    )
    ping 127.0.0.1 -n 2 >nul
)

echo [NEXUS ERROR] NEXUS HTTPS server failed readiness and identity verification on port 3000.
exit /b 1

:server_ready
echo [NEXUS] Verified NEXUS HTTPS server identity and health on port 3000.

:: 5. Step 5 - Browser Launch (HTTPS only, zero bypass flags)
if not "%NEXUS_TEST_MODE%"=="1" goto :launch_browser
if not defined NEXUS_TEST_BROWSER_SHIM goto :launch_browser

echo [NEXUS] Test-only browser shim requested; validating confinement under NEXUS_TEST_DATA_DIR...
"%PYTHON_EXE%" -c "import os, pathlib, stat, subprocess, sys; td=os.environ.get('NEXUS_TEST_DATA_DIR','').strip(); sh=os.environ.get('NEXUS_TEST_BROWSER_SHIM','').strip(); sys.exit(2) if (not td or not sh) else None; td_p=pathlib.Path(td); sh_p=pathlib.Path(sh); sys.exit(2) if (not td_p.is_dir() or not sh_p.is_file() or not (sh_p.suffix.lower() == '.py')) else None; chk=lambda p: (stat.S_ISLNK(os.lstat(p).st_mode) or p.is_symlink() or (getattr(os.path,'isjunction',lambda x:False)(p)) or bool(getattr(os.lstat(p),'st_file_attributes',0)&0x400)); sys.exit(2) if (chk(td_p) or chk(sh_p)) else None; td_r=os.path.realpath(td_p); sh_r=os.path.realpath(sh_p); sys.exit(2) if (not (os.path.commonpath([td_r, sh_r]) == td_r) or sh_r == td_r) else None; res=subprocess.run([sys.executable, sh_r, 'https://localhost:3000'], shell=False); sys.exit(res.returncode)"
set "SHIM_RC=%ERRORLEVEL%"
if not "%SHIM_RC%"=="0" (
    echo [NEXUS ERROR] Test-only browser shim validation or execution failed ^(exit %SHIM_RC%^). Aborting without browser fallback.
    exit /b %SHIM_RC%
)
echo [NEXUS] Test-only browser shim completed cleanly.
exit /b 0

:launch_browser

echo [NEXUS] Launching Standalone Desktop App Window ^(https://localhost:3000^)...

if exist "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe" (
    start "" "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe" --app="https://localhost:3000" --window-size=1360,860
) else if exist "C:\Program Files\Google\Chrome\Application\chrome.exe" (
    start "" "C:\Program Files\Google\Chrome\Application\chrome.exe" --app="https://localhost:3000" --window-size=1360,860
) else (
    start https://localhost:3000
)

echo [NEXUS] Application is now running over HTTPS!
exit /b 0
