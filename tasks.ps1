# W-ZERO task runner for Windows PowerShell.
#
# Mirrors the Makefile target for target, because `make` is not on PATH on the
# current dev machine. Keep the two in step.
#
#   .\tasks.ps1 install
#   .\tasks.ps1 test

param(
    [Parameter(Position = 0)]
    [ValidateSet('help', 'install', 'test', 'testv', 'doctest', 'cov', 'lint', 'clean')]
    [string]$Task = 'help'
)

$ErrorActionPreference = 'Stop'
Set-Location -Path $PSScriptRoot

# Prefer the project venv; fall back to whatever python is on PATH.
$VenvPython = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (Test-Path $VenvPython) { $Py = $VenvPython } else { $Py = 'python' }

switch ($Task) {
    'help' {
        Write-Output 'install  - create .venv and install runtime + dev dependencies'
        Write-Output 'test     - run the test suite (quiet)'
        Write-Output 'testv    - run the test suite (verbose, shows skip reasons)'
        Write-Output 'doctest  - run the doctests embedded in core/'
        Write-Output 'cov      - run tests with coverage, enforcing the 90% gate'
        Write-Output 'lint     - ruff check + format check'
        Write-Output 'clean    - remove caches and build artefacts'
    }
    'install' {
        if (-not (Test-Path $VenvPython)) { python -m venv .venv }
        & $VenvPython -m pip install --upgrade pip
        & $VenvPython -m pip install -e ".[dev]"
    }
    'test' { & $Py -m pytest }
    'testv' { & $Py -m pytest -v -ra }
    'doctest' { & $Py -m pytest --doctest-modules core -q }
    'cov' { & $Py -m pytest --cov=core --cov-report=term-missing --cov-report=html }
    'lint' {
        & $Py -m ruff check .
        & $Py -m ruff format --check .
    }
    'clean' {
        foreach ($p in @('.pytest_cache', 'htmlcov', '.coverage')) {
            if (Test-Path $p) { Remove-Item -Recurse -Force $p }
        }
        Get-ChildItem -Recurse -Directory -Filter '__pycache__' |
            Remove-Item -Recurse -Force
    }
}
