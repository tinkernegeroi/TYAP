"""Диагностика с координатами в исходной программе."""
from tyap.tokens import Token


class ParseError(Exception):
    def __init__(self, token: Token, expected: tuple[str, ...]):
        """Сохраняет неожиданный токен и формирует сообщение с координатами и ожидаемыми терминалами.
        """
        self.token = token
        self.expected = expected
        actual = repr(token.lexeme) if token.lexeme else 'конец файла'
        super().__init__(
            f'Строка {token.line}, столбец {token.column}: '
            f'неожиданный {actual}; ожидалось: {", ".join(expected)}'
        )


class SemanticError(Exception):
    def __init__(self, token: Token, message: str):
        """Добавляет координаты токена к сообщению о семантической ошибке."""
        super().__init__(f'Семантическая ошибка. Строка {token.line}, столбец {token.column}: {message}')


class ExecutionError(Exception):
    def __init__(self, token: Token, message: str):
        """Добавляет координаты токена к сообщению об ошибке выполнения."""
        super().__init__(f'Ошибка выполнения. Строка {token.line}, столбец {token.column}: {message}')
