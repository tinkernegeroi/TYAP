"""Сервис перевода AST в C11 и сборки исполняемого файла."""
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import NamedTemporaryFile, TemporaryDirectory

from tyap.syntax.tree import Node
from .codegen import generate_c


class CompilationError(Exception):
    """Не удалось найти или запустить компилятор C."""


def _msvc_environment() -> dict[str, str] | None:
    """Находит Visual Studio и получает переменные среды для запуска компилятора MSVC."""
    installer = Path(os.environ.get('ProgramFiles(x86)', '')) / 'Microsoft Visual Studio/Installer'
    locator = installer / 'vswhere.exe'
    if not locator.is_file():
        return None
    query = subprocess.run(
        [locator, '-latest', '-products', '*', '-requires', 'Microsoft.VisualStudio.Component.VC.Tools.x86.x64',
         '-property', 'installationPath', '-utf8'], capture_output=True,
    )
    if query.returncode:
        raise CompilationError('Не удалось получить путь к Visual Studio через vswhere.')
    found = query.stdout.decode('utf-8-sig').strip()
    if not found:
        return None
    result = subprocess.run(
        ['cmd.exe', '/d', '/u', '/c', 'VsDevCmd.bat -arch=x64 -host_arch=x64 >nul && set'],
        cwd=Path(found) / 'Common7/Tools', capture_output=True,
    )
    if result.returncode:
        raise CompilationError('Не удалось настроить среду сборки Visual Studio.')
    variables = result.stdout.decode('utf-16-le').splitlines()
    return dict(line.split('=', 1) for line in variables if '=' in line and not line.startswith('='))


def _build(source: Path, binary: Path) -> None:
    """Выбирает доступный компилятор C, собирает исполняемый файл и сообщает об ошибках."""
    env = None
    compiler = shutil.which('gcc') or shutil.which('clang') or shutil.which('cl')
    if not compiler and os.name == 'nt':
        env = _msvc_environment()
        if env:
            path = next((v for k, v in env.items() if k.upper() == 'PATH'), '')
            compiler = shutil.which('cl.exe', path=path)
    if not compiler:
        raise CompilationError('Для сборки установите GCC, Clang или Visual Studio с компонентами C++.')
    if Path(compiler).stem.lower() == 'cl':
        flags = ['/nologo', '/utf-8', '/std:c11', source.name, '/Fe:' + binary.name]
    else:
        flags = ['-std=c11', source.name, '-o', binary.name]
    result = subprocess.run([compiler, *flags], cwd=source.parent, env=env, capture_output=True)
    if result.returncode:
        detail = (result.stdout + result.stderr).decode(errors='replace').strip()
        raise CompilationError(f'Ошибка сборки C ({Path(compiler).name}):\n{detail}')


def compile_program(program: Node, output: Path) -> Path:
    """Сохраняет C11 или собирает .exe и заменяет выходной файл после успеха."""
    code = generate_c(program)
    output = output.absolute()
    with TemporaryDirectory(dir=output.parent) as staging:
        source = Path(staging) / 'program.c'
        source.write_text(code, encoding='utf-8')
        result = source
        if output.suffix.lower() != '.c':
            result = Path(staging) / 'program.exe'
            _build(source, result)
        # A file created beside the output inherits its directory's Windows ACL.
        # Moving the build result directly would keep the private staging ACL.
        with NamedTemporaryFile(dir=output.parent, delete=False) as handle:
            publication = Path(handle.name)
        try:
            shutil.copy(result, publication)
            publication.replace(output)
        finally:
            publication.unlink(missing_ok=True)
    return output
