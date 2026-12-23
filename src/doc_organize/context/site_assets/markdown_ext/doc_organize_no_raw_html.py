"""Extensión de Python-Markdown del sitio sin conexión (3.5.3): el HTML escrito en el texto no se interpreta nunca.

La carga el proceso de `zensical build` por `PYTHONPATH` (`SiteGenerator._run_build`), que puede ser otro entorno: solo
depende de `markdown`. Tiene que ir **la última** de `markdown_extensions`, porque `md_in_html` vuelve a registrar
`html_block`. Lo que genera el propio Markdown (tablas, código, enlaces) no cambia; los comentarios se descartan.
"""

import re

from markdown import Markdown
from markdown.extensions import Extension
from markdown.inlinepatterns import InlineProcessor


class _DropComment(InlineProcessor):
    """Quita `<!-- … -->` (p. ej. el `<!-- image -->` de Docling), que sin `html` se vería como texto."""

    def handleMatch(self, m: re.Match[str], data: str) -> tuple[str, int, int]:  # noqa: N802
        return "", m.start(0), m.end(0)


class NoRawHtmlExtension(Extension):
    """Quita los dos puntos por los que Python-Markdown deja pasar HTML del texto: bloques y en línea."""

    def extendMarkdown(self, md: Markdown) -> None:  # noqa: N802
        md.registerExtension(self)
        self.md = md
        md.inlinePatterns.register(_DropComment(r"<!--(?:(?!-->).)*-->", md), "doc_organize_comment", 95)
        self.reset()

    def reset(self) -> None:
        """También en cada página: otra extensión pudo volver a registrarlos después."""
        for registry, name in ((self.md.preprocessors, "html_block"), (self.md.inlinePatterns, "html")):
            if name in registry:
                registry.deregister(name)


def makeExtension(**kwargs: object) -> NoRawHtmlExtension:  # noqa: N802
    """Punto de entrada que busca Python-Markdown."""
    return NoRawHtmlExtension(**kwargs)
