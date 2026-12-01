"""Генерация программы C11 из проверенного AST."""
from tyap.semantic import validate
from tyap.syntax.tree import Node


EXIT_PAUSE = r'''
#ifdef _WIN32
#include <conio.h>
#include <windows.h>

static void pause_before_exit(void) {
    HANDLE input = GetStdHandle(STD_INPUT_HANDLE);
    HANDLE output = GetStdHandle(STD_OUTPUT_HANDLE);
    DWORD mode;
    if (!GetConsoleMode(input, &mode) || !GetConsoleMode(output, &mode))
        return;

    fflush(stdout);
    static const wchar_t prompt[] = L"Нажмите любую клавишу для выхода...\r\n";
    WriteConsoleW(output, prompt, (DWORD)(sizeof prompt / sizeof prompt[0] - 1), NULL, NULL);
    int key = _getwch();
    if (key == 0 || key == 0xe0)
        _getwch();
}
#endif
'''


RUNTIME_ERROR = r'''
static void report_error(const char *message) {
    bool printed = false;
#ifdef _WIN32
    HANDLE output = GetStdHandle(STD_ERROR_HANDLE);
    DWORD mode;
    if (GetConsoleMode(output, &mode)) {
        int length = MultiByteToWideChar(CP_UTF8, 0, message, -1, NULL, 0);
        wchar_t *wide = length > 0 ? malloc((size_t)length * sizeof *wide) : NULL;
        if (wide != NULL) {
            if (MultiByteToWideChar(CP_UTF8, 0, message, -1, wide, length))
                printed = WriteConsoleW(output, wide, (DWORD)(length - 1), NULL, NULL);
            free(wide);
        }
    }
#endif
    if (!printed)
        fputs(message, stderr);
    fputc('\n', stderr);
}
'''


READ_FUNCTION = r'''
#ifdef _WIN32
#include <io.h>
#define input_is_terminal() _isatty(_fileno(stdin))
#else
#include <unistd.h>
#define input_is_terminal() isatty(STDIN_FILENO)
#endif

static bool read_bit(const char *name, const char *error) {
    int c;
    if (input_is_terminal()) {
        fprintf(stderr, "%s (0/1): ", name);
        fflush(stderr);
    }
    do {
        c = getchar();
    } while (isspace(c));
    if (c == '0' || c == '1') {
        int next = getchar();
        if (next == EOF || isspace(next))
            return c == '1';
    }
    report_error(error);
    exit(1);
}
'''


def variable(node: Node) -> str:
    """Добавляет к имени переменной префикс v_, чтобы избежать совпадения с ключевыми словами C."""
    return 'v_' + node.token.lexeme


def expression(root: Node, lines: list[str], indent: str) -> str:
    """Переводит логическое выражение из AST в C.

    Выносит глубокие подвыражения во временные переменные с учётом лимитов C.
    """
    pending = [(root, False)]
    values: list[tuple[str, int]] = []
    while pending:
        node, expanded = pending.pop()
        if node.token:
            value = variable(node) if node.symbol == 'ID' else node.symbol
            values.append((value, 0))
        elif not expanded:
            pending.append((node, True))
            pending.extend((child, False) for child in reversed(node.children))
        else:
            right, depth = values.pop()
            if node.symbol == 'Unary NOT':
                value = f'(!{right})'
            else:
                left, left_depth = values.pop()
                depth = max(left_depth, depth)
                operator = {'Binary AND': '&&', 'Binary OR': '||', 'Binary IMP': '||'}[node.symbol]
                if node.symbol == 'Binary IMP':
                    left = '!' + left
                value = f'({left} {operator} {right})'
            if depth >= 30:
                temp = f'expr_{len(lines)}'
                lines.append(f'{indent}bool {temp} = {value};')
                value, depth = temp, 0
            values.append((value, depth + 1))
    return values[0][0]


def assignment(node: Node, lines: list[str], indent: str) -> None:
    """Переводит правую часть выражения и добавляет строку присваивания на C."""
    target, rhs = node.children
    value = expression(rhs, lines, indent)
    lines.append(f'{indent}{variable(target)} = {value};')


def repeat(node: Node, lines: list[str]) -> None:
    """Генерирует цикл с проверкой UNTIL после тела и обнаружением повторяющегося состояния."""
    body, condition = node.children
    targets = list(dict.fromkeys(variable(stmt.children[0]) for stmt in body.children))
    # Алгоритм Брента: сравниваем состояния с одной сохранённой точкой.
    # Тело содержит только присваивания, поэтому повтор однозначно задаёт цикл.
    lines.extend(['    {', '        size_t period = 0, limit = 1;',
                  f'        bool checkpoint[{len(targets)}];', '        for (;;) {'])
    for stmt in body.children:
        assignment(stmt, lines, '            ')
    test = expression(condition, lines, '            ')
    token = body.children[0].children[0].token
    lines.extend([f'            if ({test}) break;',
                  '            bool state[] = {' + ', '.join(targets) + '};',
                  '            if (period && memcmp(checkpoint, state, sizeof state) == 0) {',
                  f'                report_error("Строка {token.line}, столбец {token.column}: '
                  'цикл REPEAT повторяет состояние при ложном UNTIL.");',
                  '                return 1;', '            }',
                  '            if (period == 0 || period == limit) {',
                  '                memcpy(checkpoint, state, sizeof state);',
                  '                if (period && limit <= SIZE_MAX / 2) limit *= 2;',
                  '                period = 0;', '            }', '            ++period;',
                  '        }', '    }'])


def generate_c(program: Node) -> str:
    """Проверяет AST и собирает полный исходник C11 с нужными функциями ввода и диагностики."""
    validate(program)
    block, declaration = program.children
    statements = {stmt.symbol for stmt in block.children}
    lines = ['#include <stdbool.h>', '#include <stdio.h>', '#include <stdlib.h>']
    if 'REPEAT' in statements:
        lines.extend(['#include <stdint.h>', '#include <string.h>'])
    if 'READ' in statements:
        lines.append('#include <ctype.h>')
    lines.append(EXIT_PAUSE.strip('\n'))
    if statements.intersection({'READ', 'REPEAT'}):
        lines.append(RUNTIME_ERROR.strip('\n'))
    if 'READ' in statements:
        lines.append(READ_FUNCTION.strip('\n'))
    lines.extend(['', 'int main(void) {', '#ifdef _WIN32',
                  '    atexit(pause_before_exit);', '#endif'])
    for identifier in declaration.children:
        lines.append(f'    bool {variable(identifier)};')
    for stmt in block.children:
        match stmt.symbol:
            case 'Assignment':
                assignment(stmt, lines, '    ')
            case 'READ':
                for identifier in stmt.children:
                    t = identifier.token
                    error = (f'Строка {t.line}, столбец {t.column}: '
                             f'для {t.lexeme} ожидалось 0 или 1.')
                    lines.append(f'    {variable(identifier)} = read_bit("{t.lexeme}", "{error}");')
            case 'WRITE':
                for index, identifier in enumerate(stmt.children):
                    suffix = r'\n' if index == len(stmt.children) - 1 else ' '
                    lines.append(f'    printf("%d{suffix}", {variable(identifier)});')
            case 'REPEAT':
                repeat(stmt, lines)
            case _:
                raise ValueError(f'Неизвестная команда AST: {stmt.symbol}')
    lines.extend(['    return 0;', '}'])
    return '\n'.join(lines) + '\n'
