from textwrap import dedent

from marko import Markdown
from marko.ext.latex_renderer import LatexRenderer


def test_render_paragraph():
    markdown = """\
        This is a paragraph.

        This is
         another paragraph.

        This has line   \n\
           break!
        """
    latex = """\
        \\documentclass{article}
        \\begin{document}
        This is a paragraph.

        This is
        another paragraph.

        This has line\\\\
        break!
        \\end{document}
        """

    _assert_latex(markdown, latex)


def test_render_special_characters():
    markdown = "\\# This paragraph contains $pecial_characters like: {%, ^, ~ & \\\\}"
    latex = """\
        \\documentclass{article}
        \\begin{document}
        \\# This paragraph contains \\$pecial\\_characters like: \\{\\%, \\^{}, \\~{} \\& \\textbackslash{}\\}
        \\end{document}
        """

    _assert_latex(markdown, latex)


def test_render_format():
    markdown = "This `test case` *tests* **basic** *text **formatting***."
    latex = """\
        \\documentclass{article}
        \\begin{document}
        This \\texttt{test case} \\textit{tests} \\textbf{basic} \\textit{text \\textbf{formatting}}.
        \\end{document}
        """

    _assert_latex(markdown, latex)


def test_render_unordered_list():
    markdown = """\
        Items:

        * Item 1
        * Item 2
        * Item 3
        """
    latex = """\
        \\documentclass{article}
        \\begin{document}
        Items:

        \\begin{itemize}
        \\item Item 1
        \\item Item 2
        \\item Item 3
        \\end{itemize}
        \\end{document}
        """

    _assert_latex(markdown, latex)


def test_render_ordered_list():
    markdown = """\
        Items:

        1. Item 1
        1. Item 2
        1. Item 3
        """
    latex = """\
        \\documentclass{article}
        \\begin{document}
        Items:

        \\begin{enumerate}
        \\item Item 1
        \\item Item 2
        \\item Item 3
        \\end{enumerate}
        \\end{document}
        """

    _assert_latex(markdown, latex)


def test_render_ordered_list_change_start(caplog):
    markdown = """\
        Items:

        5. Item 5
        5. Item 6
        """
    latex = """\
        \\documentclass{article}
        \\begin{document}
        Items:

        \\begin{enumerate}
        \\item Item 5
        \\item Item 6
        \\end{enumerate}
        \\end{document}
        """

    _assert_latex(markdown, latex)
    assert "Setting the starting number of the list is not supported!" in caplog.text


def test_render_headers():
    markdown = """\
        # Header 1
        Paragraph 1.

        ## Header 2
        Paragraph 2.

        ### Header 3
        Paragraph 3.

        #### Header 4
        Paragraph 4.

        ##### Header 5
        Paragraph 5.

        ###### Header 6
        Paragraph 6.

        Alternate Header 1
        ==================
        Alternate 1

        Alternate Header 2
        ------------------
        Alternate 2
        """
    latex = """\
        \\documentclass{article}
        \\begin{document}
        \\part*{Header 1}
        Paragraph 1.

        \\section*{Header 2}
        Paragraph 2.

        \\subsection*{Header 3}
        Paragraph 3.

        \\subsubsection*{Header 4}
        Paragraph 4.

        \\paragraph*{Header 5}
        Paragraph 5.

        \\subparagraph*{Header 6}
        Paragraph 6.

        \\part*{Alternate Header 1}
        Alternate 1

        \\section*{Alternate Header 2}
        Alternate 2
        \\end{document}
        """

    _assert_latex(markdown, latex)


def test_render_code():
    markdown = """\
        The following is a code block:

            Text enclosed inside \\texttt{verbatim} environment
            is printed directly and all \\LaTeX{} commands are ignored.

        While the following is a fenced code block:

        ```python
        def do_while():
            while(not_finished):
                print("do something ...")
            print("finished!")
        ```
        """
    latex = """\
        \\documentclass{article}
        \\usepackage{listings}
        \\begin{document}
        The following is a code block:

        \\begin{verbatim}
        Text enclosed inside \\texttt{verbatim} environment
        is printed directly and all \\LaTeX{} commands are ignored.
        \\end{verbatim}

        While the following is a fenced code block:

        \\begin{lstlisting}[language=python]
        def do_while():
            while(not_finished):
                print("do something ...")
            print("finished!")
        \\end{lstlisting}
        \\end{document}
        """

    _assert_latex(markdown, latex)


def test_render_links():
    markdown = """\
        [marko](https://github.com/frostming/marko "marko on GitHub"): A markdown parser with high extensibility,
          see [Extensions][extensions] for details.

        Documentation: <https://marko-py.readthedocs.io/en/latest/>.

        [extensions]: https://github.com/frostming/marko#extensions
        """
    latex = """\
        \\documentclass{article}
        \\begin{document}
        \\href{https://github.com/frostming/marko}{marko}: A markdown parser with high extensibility,
        see \\href{https://github.com/frostming/marko\\#extensions}{Extensions} for details.

        Documentation: \\url{https://marko-py.readthedocs.io/en/latest/}.

        \\end{document}
        """

    _assert_latex(markdown, latex)


def test_render_quote():
    markdown = """\
        They used to say:

        > Take care of
        > important quotes.
        """
    latex = """\
        \\documentclass{article}
        \\usepackage{csquotes}
        \\begin{document}
        They used to say:

        \\begin{displayquote}
        Take care of
        important quotes.
        \\end{displayquote}
        \\end{document}
        """

    _assert_latex(markdown, latex)


def test_render_thematic_break():
    markdown = """\
        This paragraph is above the horizontal line.

        ---

        While this paragraph is below the horizontal line.
        """
    latex = """\
        \\documentclass{article}
        \\begin{document}
        This paragraph is above the horizontal line.

        \\noindent\\rule{\\textwidth}{1pt}

        While this paragraph is below the horizontal line.
        \\end{document}
        """

    _assert_latex(markdown, latex)


def test_render_image():
    markdown = """\
        ## A simple image
        ![This is a sample for an image](sample.jpg "Title is ignored!")
        """
    latex = """\
        \\documentclass{article}
        \\usepackage{graphicx}
        \\begin{document}
        \\section*{A simple image}
        \\includegraphics{sample.jpg}
        \\end{document}
        """

    _assert_latex(markdown, latex)


def test_render_html(caplog):
    markdown = """\
        This HTML tag <br> will be ignored as well as the following HTML block.

        <table>
          <tr><th>X</th><th>Y</th></tr>
          <tr><td>1</td><td>2</td></tr>
        </table>
        """
    latex = """\
        \\documentclass{article}
        \\begin{document}
        This HTML tag  will be ignored as well as the following HTML block.

        \\end{document}
        """

    _assert_latex(markdown, latex)
    assert "Rendering HTML is not supported!" in caplog.text


def _assert_latex(markdown: str, latex: str):
    md = Markdown(renderer=LatexRenderer)
    assert md.convert(dedent(markdown)) == dedent(latex)


def test_render_footnotes():
    markdown = """\
        Text with a note[^1].

        More text[^note] here.

        [^1]: The first note.

        [^note]: The second *note*.
        """
    latex = """\
        \\documentclass{article}
        \\begin{document}
        Text with a note\\footnote{The first note.}.

        More text\\footnote{The second \\textit{note}.} here.

        \\end{document}
        """

    _assert_latex_footnotes(markdown, latex)


def test_render_unmatched_footnote_ref():
    markdown = "Dangling[^zz] ref."
    latex = """\
        \\documentclass{article}
        \\begin{document}
        Dangling[\\^{}zz] ref.
        \\end{document}
        """

    _assert_latex_footnotes(markdown, latex)


def _assert_latex_footnotes(markdown: str, latex: str):
    md = Markdown(renderer=LatexRenderer, extensions=["footnote"])
    assert md.convert(dedent(markdown)) == dedent(latex)


def _render_body(markdown: str) -> str:
    latex = Markdown(renderer=LatexRenderer).convert(markdown)
    return latex.split("\\begin{document}\n", 1)[1]


def test_code_block_body_cannot_end_its_environment():
    body = _render_body("```py\n\\end{lstlisting}\n\\input{/etc/passwd}\n```\n")
    assert body == (
        "\\begin{lstlisting}[language=py]\n"
        "\\end {lstlisting}\n\\input{/etc/passwd}\n"
        "\\end{lstlisting}\n\\end{document}\n"
    )
    body = _render_body("    \\end{verbatim}\n    \\input{/etc/passwd}\n")
    assert body == (
        "\\begin{verbatim}\n"
        "\\end {verbatim}\n\\input{/etc/passwd}\n"
        "\\end{verbatim}\n\\end{document}\n"
    )


def test_code_block_body_keeps_other_end_commands():
    body = _render_body("```\n\\end{itemize} \\end {lstlisting}\n```\n")
    assert "\\end{itemize} \\end {lstlisting}\n\\end{lstlisting}" in body


def test_fenced_code_language_cannot_add_listing_options():
    body = _render_body("```py,escapechar=!\n!\\input{/etc/passwd}!\n```\n")
    assert body.startswith("\\begin{lstlisting}\n")
    body = _render_body("```py]\\input{/etc/passwd}\nx\n```\n")
    assert body.startswith("\\begin{lstlisting}\n")


def test_fenced_code_language_names():
    for lang in ("Python", "C++", "[Sharp]C", "x86-64"):
        body = _render_body(f"```{lang}\nx\n```\n")
        assert body.startswith(f"\\begin{{lstlisting}}[language={lang}]\n")


def test_link_destinations_cannot_end_their_argument():
    assert _render_body("[t](x}\\input{/etc/passwd})\n") == (
        "\\href{x\\%7D\\%5Cinput\\%7B/etc/passwd\\%7D}{t}\n\\end{document}\n"
    )
    assert _render_body("<http://x}\\input{/etc/passwd}>\n") == (
        "\\url{http://x\\%7D\\%5Cinput\\%7B/etc/passwd\\%7D}\n\\end{document}\n"
    )
    assert _render_body("![a](x}\\input{/etc/passwd})\n") == (
        "\\includegraphics{x\\%7D\\%5Cinput\\%7B/etc/passwd\\%7D}\n\\end{document}\n"
    )
    # ^^5c is a backslash to TeX
    assert _render_body("![a](x^^5cinput)\n") == (
        "\\includegraphics{x\\%5E\\%5E5cinput}\n\\end{document}\n"
    )


def test_link_destination_escapes():
    assert _render_body("[t](<http://e.com/a b%20c#frag>)\n") == (
        "\\href{http://e.com/a\\%20b\\%20c\\#frag}{t}\n\\end{document}\n"
    )
    assert _render_body("![i](dir/img_1.png)\n") == (
        "\\includegraphics{dir/img_1.png}\n\\end{document}\n"
    )
