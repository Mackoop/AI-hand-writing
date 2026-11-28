"""Parser of a documented LaTeX subset into a formula tree.

The tree captures mathematical structure (fractions, scripts, radicals,
big operators with limits, delimiters) which the layout engine turns into a
two-dimensional arrangement — formulas are never generated as a flat
character sequence.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from handwriting.core.errors import LatexParseError
from handwriting.math import symbols as S

HINT = "Obsługiwany podzbiór LaTeX opisano w docs/GENERATION.md (sekcja „Supported LaTeX subset”)."


# ------------------------------------------------------------------ nodes
@dataclass
class Node:
    pass


@dataclass
class Sym(Node):
    char: str
    cls: str = "ord"  # ord | bin | rel | open | close | punct


@dataclass
class Text(Node):
    text: str
    function: bool = False  # \sin, \lim... (upright, spaced like an operator)
    limits: bool = False  # function takes limits below (\lim, \max)


@dataclass
class Group(Node):
    items: list[Node] = field(default_factory=list)


@dataclass
class Frac(Node):
    num: Node
    den: Node
    style: str = "auto"  # auto | display (\dfrac) | text (\tfrac)


@dataclass
class Binom(Node):
    top: Node
    bottom: Node


@dataclass
class Sqrt(Node):
    body: Node
    index: Node | None = None


@dataclass
class BigOp(Node):
    char: str
    limits: bool  # limits above/below in display style


@dataclass
class Scripts(Node):
    base: Node
    sup: Node | None = None
    sub: Node | None = None


@dataclass
class Delimited(Node):
    left: str
    body: Group
    right: str


@dataclass
class Space(Node):
    em: float


@dataclass
class Accent(Node):
    kind: str
    body: Node


# ---------------------------------------------------------------- tokenizer
@dataclass
class Token:
    kind: str  # cmd | char | lbrace | rbrace | sup | sub | eof
    value: str
    pos: int


def tokenize(source: str) -> list[Token]:
    tokens: list[Token] = []
    i, n = 0, len(source)
    while i < n:
        ch = source[i]
        if ch.isspace():
            i += 1
            continue
        if ch == "\\":
            if i + 1 >= n:
                raise LatexParseError("Wzór kończy się pojedynczym znakiem \\.", i, HINT)
            nxt = source[i + 1]
            if nxt.isalpha():
                j = i + 1
                while j < n and source[j].isalpha():
                    j += 1
                tokens.append(Token("cmd", source[i + 1 : j], i))
                i = j
            else:
                tokens.append(Token("cmd", nxt, i))
                i += 2
            continue
        kind = {"{": "lbrace", "}": "rbrace", "^": "sup", "_": "sub"}.get(ch, "char")
        tokens.append(Token(kind, ch, i))
        i += 1
    tokens.append(Token("eof", "", n))
    return tokens


# ------------------------------------------------------------------ parser
class Parser:
    def __init__(self, source: str) -> None:
        self.source = source
        self.tokens = tokenize(source)
        self.i = 0

    def peek(self) -> Token:
        return self.tokens[self.i]

    def next(self) -> Token:
        tok = self.tokens[self.i]
        self.i += 1
        return tok

    def error(self, message: str, tok: Token | None = None) -> LatexParseError:
        tok = tok or self.peek()
        return LatexParseError(f"{message} (pozycja {tok.pos + 1})", tok.pos, HINT)

    def parse(self) -> Group:
        group = self.parse_list(stop=("eof",))
        if self.peek().kind != "eof":
            raise self.error("Nadmiarowy znak „}”")
        return group

    def parse_list(self, stop: tuple[str, ...], stop_cmds: tuple[str, ...] = ()) -> Group:
        items: list[Node] = []
        while True:
            tok = self.peek()
            if tok.kind in stop or (tok.kind == "cmd" and tok.value in stop_cmds):
                return Group(items)
            if tok.kind == "eof":
                raise self.error("Brak zamykającego nawiasu klamrowego „}”")
            if tok.kind in ("sup", "sub"):
                base = items.pop() if items else Group([])
                items.append(self.parse_scripts(base))
                continue
            if tok.kind == "char" and tok.value == "'":  # prime(s)
                self.next()
                base = items.pop() if items else Group([])
                primes = Group([Sym("′")])
                while self.peek().kind == "char" and self.peek().value == "'":
                    self.next()
                    primes.items.append(Sym("′"))
                items.append(Scripts(base, sup=primes))
                continue
            node = self.parse_atom()
            if node is not None:
                items.append(node)

    def parse_scripts(self, base: Node) -> Scripts:
        node = base if isinstance(base, Scripts) else Scripts(base)
        while self.peek().kind in ("sup", "sub"):
            tok = self.next()
            arg = self.parse_argument(f"po „{tok.value}” brakuje argumentu")
            if tok.kind == "sup":
                if node.sup is not None:
                    raise self.error("Podwójny indeks górny — użyj nawiasów klamrowych", tok)
                node.sup = arg
            else:
                if node.sub is not None:
                    raise self.error("Podwójny indeks dolny — użyj nawiasów klamrowych", tok)
                node.sub = arg
        return node

    def parse_argument(self, missing: str = "brak argumentu") -> Node:
        tok = self.peek()
        if tok.kind == "lbrace":
            self.next()
            group = self.parse_list(stop=("rbrace",))
            self.next()
            return group
        if tok.kind in ("eof", "rbrace", "sup", "sub"):
            raise self.error(f"Niepoprawny wzór: {missing}")
        node = self.parse_atom()
        if node is None:
            raise self.error(f"Niepoprawny wzór: {missing}")
        return node

    def parse_optional(self) -> Node | None:
        tok = self.peek()
        if tok.kind == "char" and tok.value == "[":
            self.next()
            items: list[Node] = []
            while not (self.peek().kind == "char" and self.peek().value == "]"):
                if self.peek().kind == "eof":
                    raise self.error("Brak zamykającego „]”")
                if self.peek().kind in ("sup", "sub"):
                    base = items.pop() if items else Group([])
                    items.append(self.parse_scripts(base))
                    continue
                node = self.parse_atom()
                if node is not None:
                    items.append(node)
            self.next()
            return Group(items)
        return None

    def parse_text_argument(self) -> str:
        tok = self.next()
        if tok.kind != "lbrace":
            raise self.error("Po \\text oczekiwano „{”", tok)
        depth, start = 1, tok.pos + 1
        while True:
            t = self.next()
            if t.kind == "eof":
                raise self.error("Brak „}” po tekście", t)
            if t.kind == "lbrace":
                depth += 1
            elif t.kind == "rbrace":
                depth -= 1
                if depth == 0:
                    return self.source[start : t.pos]

    def parse_delimiter(self) -> str:
        tok = self.next()
        key = tok.value if tok.kind == "char" else "\\" + tok.value
        if tok.kind in ("lbrace", "rbrace"):
            key = tok.value
        if key not in S.DELIMITERS:
            raise self.error(f"Nieobsługiwany ogranicznik po \\left/\\right: „{tok.value}”", tok)
        return S.DELIMITERS[key]

    def parse_atom(self) -> Node | None:
        tok = self.next()
        if tok.kind == "lbrace":
            group = self.parse_list(stop=("rbrace",))
            self.next()
            return group
        if tok.kind == "rbrace":
            raise self.error("Nadmiarowy znak „}”", tok)
        if tok.kind == "char":
            ch = "−" if tok.value == "-" else ("·" if tok.value == "*" else tok.value)
            if ch == "~":
                return Space(S.SPACES[" "])
            return Sym(ch, S.symbol_class(ch))
        if tok.kind == "cmd":
            return self.parse_command(tok)
        raise self.error(f"Nieoczekiwany element „{tok.value}”", tok)

    def parse_command(self, tok: Token) -> Node | None:
        name = tok.value
        if name in S.IGNORED:
            return None
        if name in S.GREEK:
            return Sym(S.GREEK[name], "ord")
        if name in S.BINARY:
            return Sym(S.BINARY[name], "bin")
        if name in S.RELATIONS:
            return Sym(S.RELATIONS[name], "rel")
        if name in S.ORDINARY:
            return Sym(S.ORDINARY[name], "ord")
        if name in S.SPACES:
            return Space(S.SPACES[name])
        if name in S.BIG_OPERATORS:
            char, limits = S.BIG_OPERATORS[name]
            return BigOp(char, limits)
        if name in S.FUNCTIONS:
            return Text(name, function=True, limits=S.FUNCTIONS[name])
        if name in S.FRACTIONS:
            num = self.parse_argument("\\frac wymaga dwóch argumentów: \\frac{licznik}{mianownik}")
            den = self.parse_argument("\\frac wymaga dwóch argumentów: \\frac{licznik}{mianownik}")
            return Frac(num, den, {"dfrac": "display", "tfrac": "text"}.get(name, "auto"))
        if name == "binom":
            return Binom(self.parse_argument("\\binom wymaga dwóch argumentów"),
                         self.parse_argument("\\binom wymaga dwóch argumentów"))
        if name == "sqrt":
            index = self.parse_optional()
            return Sqrt(self.parse_argument("\\sqrt wymaga argumentu: \\sqrt{x}"), index)
        if name in S.ACCENTS:
            return Accent(name, self.parse_argument(f"\\{name} wymaga argumentu"))
        if name in S.TEXT_COMMANDS:
            return Text(self.parse_text_argument())
        if name == "left":
            left = self.parse_delimiter()
            body = self.parse_list(stop=("eof",), stop_cmds=("right",))
            if self.peek().kind != "cmd":
                raise self.error("Brak \\right do pary z \\left")
            self.next()
            return Delimited(left, body, self.parse_delimiter())
        if name == "right":
            raise self.error("\\right bez odpowiadającego \\left", tok)
        raise self.error(f"Nieobsługiwane polecenie „\\{name}”", tok)


def parse_latex(source: str) -> Group:
    """Parse LaTeX (without surrounding ``$``) into a :class:`Group` tree.

    Raises:
        LatexParseError: with the position of the problem and a hint.
    """
    source = source.strip()
    if source.startswith("$") and source.endswith("$"):
        source = source.strip("$").strip()
    if not source:
        raise LatexParseError("Pusty wzór.", 0, HINT)
    return Parser(source).parse()
