"""Генерация программы C11 из проверенного AST."""
from tyap.semantic import validate
from tyap.syntax.tree import Node


READ_FUNCTION = r'''
#ifdef _WIN32
#include <io.h>
#define input_is_terminal() _isatty(_fileno(stdin))
#else
#include <unistd.h>
#define input_is_terminal() isatty(STDIN_FILENO)
#endif

static bool read_bit(const char *name, int line, int column) {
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
    fprintf(stderr, "Строка %d, столбец %d: для %s ожидалось 0 или 1.\n", line, column, name);
    exit(1);
}
'''


def variable(node: Node) -> str:
    return 'v_' + node.token.lexeme


def expression(root: Node, lines: list[str], indent: str) -> str:
    """Разбивает глубокие выражения на подвыражения в пределах лимитов C."""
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
    target, rhs = node.children
    value = expression(rhs, lines, indent)
    lines.append(f'{indent}{variable(target)} = {value};')


def repeat(node: Node, lines: list[str]) -> None:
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
                  f'                fputs("Строка {token.line}, столбец {token.column}: '
                  r'цикл REPEAT повторяет состояние при ложном UNTIL.\n", stderr);',
                  '                return 1;', '            }',
                  '            if (period == 0 || period == limit) {',
                  '                memcpy(checkpoint, state, sizeof state);',
                  '                if (period && limit <= SIZE_MAX / 2) limit *= 2;',
                  '                period = 0;', '            }', '            ++period;',
                  '        }', '    }'])


def generate_c(program: Node) -> str:
    validate(program)
    block, declaration = program.children
    lines = ['#include <stdbool.h>', '#include <stdio.h>']
    if any(stmt.symbol == 'REPEAT' for stmt in block.children):
        lines.extend(['#include <stdint.h>', '#include <string.h>'])
    if any(stmt.symbol == 'READ' for stmt in block.children):
        lines.extend(['#include <ctype.h>', '#include <stdlib.h>', READ_FUNCTION.strip('\n')])
    lines.extend(['', 'int main(void) {'])
    for identifier in declaration.children:
        lines.append(f'    bool {variable(identifier)};')
    for stmt in block.children:
        match stmt.symbol:
            case 'Assignment':
                assignment(stmt, lines, '    ')
            case 'READ':
                for identifier in stmt.children:
                    t = identifier.token
                    lines.append(f'    {variable(identifier)} = read_bit("{t.lexeme}", '
                                 f'{t.line}, {t.column});')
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
