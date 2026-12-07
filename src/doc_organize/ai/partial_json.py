"""Lectura de un JSON a medias, para pintar una respuesta de `LlmClient.stream_json` mientras llega (3.4.0).

`parse_partial_json` cierra lo que esté abierto (la cadena, los objetos y las listas) y, si el último elemento está a
medias de una forma que no se puede cerrar (una clave sin valor, un número o un literal cortados), lo quita. Es para
mostrar un avance: lo que devuelve no está validado y puede cambiar con el siguiente trozo (una cadena crece, una
clave aparece). El valor bueno es el de `LlmJsonEnd.value`.
"""

from __future__ import annotations

import json
import re

from typing import Any, Final

#: Cuántos cortes hacia atrás se prueban como mucho si cerrar lo abierto no basta (cada uno es un `json.loads`).
_MAX_CUTS: Final = 8
#: Un escape `\uXXXX` a medias al final de una cadena abierta.
_PARTIAL_UNICODE: Final = re.compile(r"\\u[0-9a-fA-F]{0,3}\Z")
#: La primera línea de un bloque de código Markdown (```` ```json ````).
_FENCE_OPEN: Final = re.compile(r"\A\s*```[^\n`]*\n")


def parse_partial_json(text: str) -> Any:
    """El valor JSON del comienzo de `text`, cerrando lo que esté abierto; `None` si aún no hay nada que leer.

    Acepta el texto de una respuesta en curso: un objeto o una lista sin terminar, con o sin la valla de un bloque de
    código Markdown (```` ```json ````) que algunos modelos ponen. Una cadena abierta se cierra con lo que lleve (así
    se ve crecer el texto); una clave sin valor, una coma colgando o un número o literal cortado se descartan.

    Args:
        text: Lo recibido hasta ahora (la unión de los `LlmTextDelta`).

    Returns:
        El valor leído (lo normal, un `dict` o una `list` incompletos), o `None` si todavía no se puede leer nada.

    Example:
        >>> parse_partial_json('{"claims": [{"text": "El corte dur')
        {'claims': [{'text': 'El corte dur'}]}
        >>> parse_partial_json('{"claims": [{"text": "Dos horas", "kind": ')
        {'claims': [{'text': 'Dos horas'}]}
        >>> parse_partial_json('```json\\n{"status": "comp')
        {'status': 'comp'}
        >>> parse_partial_json("") is None, parse_partial_json('{"a": 1}')
        (True, {'a': 1})
    """
    body = _without_fence(text)
    if body is None or not body.strip():
        return None
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        pass
    for candidate in _candidates(body):
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            continue
    return None


def _without_fence(text: str) -> str | None:
    """`text` sin la valla de un bloque de código; `None` si la primera línea de la valla aún no ha terminado."""
    stripped = text.lstrip()
    if not stripped.startswith("`"):
        return text
    match = _FENCE_OPEN.match(stripped)
    if match is None:
        return None
    return stripped[match.end() :].rstrip().rstrip("`")


def _candidates(body: str) -> list[str]:
    """Textos que probar, del más completo al menos: todo cerrado y, después, cortes en `,`, `{` o `[` hacia atrás."""
    stack: list[str] = []
    cuts: list[tuple[int, str]] = []  # (fin del prefijo, cierres que necesita)
    in_string = escape = False
    for index, char in enumerate(body):
        if in_string:
            if escape:
                escape = False
            elif char == "\\":
                escape = True
            elif char == '"':
                in_string = False
        elif char == '"':
            in_string = True
        elif char in "{[":
            stack.append("}" if char == "{" else "]")
            cuts.append((index + 1, "".join(reversed(stack))))
        elif char in "}]":
            if stack:
                stack.pop()
        elif char == ",":
            cuts.append((index, "".join(reversed(stack))))
    tail = body
    if in_string:
        if escape:
            tail = tail[:-1]
        tail = _PARTIAL_UNICODE.sub("", tail) + '"'
    candidates = [tail.rstrip() + "".join(reversed(stack))]
    candidates.extend(body[:end].rstrip() + closers for end, closers in reversed(cuts[-_MAX_CUTS:]))
    return candidates


__all__ = ["parse_partial_json"]
