"""Консольный интерфейс без логики распознавания."""
import argparse
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from tyap.compiler import CompilationError, compile_program
from tyap.diagnostics import ParseError, SemanticError
from tyap.lexical.lexer import Lexer
from tyap.syntax.nodes import build_ast
from tyap.syntax.parser import Parser, TraceStep

DEMO = Path(__file__).resolve().parents[1] / 'examples/valid/program.tyap'


def print_trace(step: TraceStep) -> None:
    """Печатает один шаг разбора со стеками, текущей лексемой и выбранным действием."""
    print(f'{step.position:>4} | {" ".join(map(str, step.states))} | '
          f'{" ".join(step.symbols)} | {step.lookahead.lexeme or "EOF"} | {step.action}')


def read_console_source() -> str | None:
    """Читает программу до отдельной точки. Пустая первая строка выбирает пример."""
    print('Введите программу. Завершите ввод точкой на отдельной строке.\n'
          'Чтобы запустить пример, нажмите Enter в первой строке.', flush=True)
    lines = []
    for line in sys.stdin:
        if not lines and not line.strip():
            return None
        if line.strip() == '.':
            break
        lines.append(line)
    return ''.join(lines)


def main(argv: list[str] | None = None) -> int:
    """Читает параметры и исходник, запускает нужные этапы и возвращает код завершения."""
    arguments = argparse.ArgumentParser(
        description='TYAP — компилятор языка варианта 10', add_help=False,
        epilog='Запуск без аргументов включает --console. Если указаны только флаги обработки, '
               'исходником служит examples/valid/program.tyap.',
    )
    arguments.add_argument('-h', '--help', action='help', help='Показать справку и выйти')
    sources = arguments.add_mutually_exclusive_group()
    sources.add_argument('file', nargs='?', metavar='ИСХОДНИК',
                         help='Проверить лексику и синтаксис файла UTF-8. Знак - читает исходник '
                              'из стандартного ввода до конца потока')
    sources.add_argument('--file', dest='run_file', type=Path, metavar='ПУТЬ',
                         help='Прочитать и показать файл UTF-8. По умолчанию собрать и запустить '
                              'программу')
    sources.add_argument('--console', action='store_true',
                         help='Ввести исходник до точки на отдельной строке. Пустая первая строка '
                              'выбирает пример. По умолчанию собрать и запустить программу')
    arguments.add_argument('--tokens', action='store_true',
                           help='Показать токены с координатами и таблицы имён и констант')
    arguments.add_argument('--trace', action='store_true',
                           help='Показать стеки и шаги синтаксического анализатора')
    arguments.add_argument('--tree', action='store_true',
                           help='Показать абстрактное синтаксическое дерево (AST)')
    arguments.add_argument('--tree-output', type=Path, metavar='ФАЙЛ',
                           help='Записать AST в текстовый файл UTF-8')
    arguments.add_argument('--run', action='store_true',
                           help='Собрать и запустить программу. Без -o исполняемый файл временный')
    arguments.add_argument('-o', '--output', type=Path, metavar='ФАЙЛ',
                           help='Сохранить исходник C11 (.c) или исполняемый файл (.exe). '
                                'Для запуска добавьте --run к сборке .exe')
    arguments.add_argument('--input', type=Path, metavar='ДАННЫЕ',
                           help='При запуске брать значения 0 и 1 для READ из файла UTF-8')
    argv = sys.argv[1:] if argv is None else argv
    args = arguments.parse_args(argv)
    console = args.console or not argv
    execute = args.run or ((console or args.run_file is not None) and not args.output)
    if args.output and args.output.suffix.lower() not in {'.c', '.exe'}:
        arguments.error('Для -o требуется файл .c или .exe')
    if execute and args.output and args.output.suffix.lower() == '.c':
        arguments.error('Для --run укажите выходной файл .exe')
    inputs = [p for p in (args.file, args.run_file, args.input) if p and p != '-']
    outputs = [p.resolve() for p in (args.tree_output, args.output) if p]
    if len(set(outputs)) != len(outputs) or set(outputs).intersection(Path(p).resolve() for p in inputs):
        arguments.error('Для исходника, входных данных и результатов нужны разные пути')
    if args.input and not execute:
        arguments.error('--input нужен при запуске программы. Для сборки с -o используйте '
                        '--run -o программа.exe')
    try:
        source = read_console_source() if console else None
        if args.file == '-':
            source = sys.stdin.read()
            if not sys.stdin.isatty():
                print(source, end='' if source.endswith('\n') else '\n', flush=True)
        elif source is None:
            path = Path(args.run_file or args.file or DEMO)
            source = path.read_text(encoding='utf-8-sig')
            print(f'Программа из файла {path}:')
            print(source, end='' if source.endswith('\n') else '\n', flush=True)
        result = Lexer(source).scan()
        if args.tokens:
            print('Код  Вид           Лексема          Строка:столбец  Индекс')
            for token in result.tokens:
                print(f'{token.code:<4} {token.kind.name:<13} {token.lexeme!r:<16} '
                      f'{token.line}:{token.column}  {token.symbol_index}')
            print('Идентификаторы:', list(enumerate(result.identifiers.entries)))
            print('Константы:', list(enumerate(result.constants.entries)))
        if result.errors:
            for error in result.errors:
                print(f'Лексическая ошибка. {error}', file=sys.stderr)
            return 1
        if args.trace:
            print('Вход | Стек состояний | Стек символов | Следующая лексема | Действие')
        tree = Parser().parse(result.tokens, print_trace if args.trace else None)
        if args.tree or args.tree_output or execute or args.output:
            tree = build_ast(tree)
        if args.tree:
            for line in tree.lines():
                print(line)
        if args.tree_output:
            with args.tree_output.open('w', encoding='utf-8') as output:
                for line in tree.lines():
                    output.write(line + '\n')
        if args.output or execute:
            with TemporaryDirectory() as folder:
                artifact = compile_program(tree, args.output or Path(folder) / 'program.exe')
                if args.output:
                    print(f'Создан файл {artifact}', flush=True)
                if execute:
                    sys.stdout.flush()
                    data = None
                    if args.input:
                        data = args.input.read_text(encoding='utf-8-sig').encode('utf-8')
                    elif console and not sys.stdin.isatty():
                        # Python мог уже прочитать данные READ в буфер вместе с исходником.
                        data = sys.stdin.read().encode('utf-8')
                    return subprocess.run([str(artifact)], input=data).returncode
        else:
            print('Синтаксический анализ успешно завершён.')
        return 0
    except ParseError as error:
        print(f'Синтаксическая ошибка. {error}', file=sys.stderr)
        return 1
    except SemanticError as error:
        print(error, file=sys.stderr)
        return 1
    except CompilationError as error:
        print(error, file=sys.stderr)
        return 2
    except (OSError, UnicodeError) as error:
        print(f'Ошибка чтения или записи файла: {error}', file=sys.stderr)
        return 2
