"""Supported LaTeX commands (documented subset) and their meaning."""

from __future__ import annotations

GREEK: dict[str, str] = {
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε", "varepsilon": "ε", "zeta": "ζ",
    "eta": "η", "theta": "θ", "vartheta": "θ", "iota": "ι", "kappa": "κ", "lambda": "λ", "mu": "μ", "nu": "ν",
    "xi": "ξ", "pi": "π", "rho": "ρ", "sigma": "σ", "tau": "τ", "upsilon": "υ", "phi": "φ", "varphi": "φ",
    "chi": "χ", "psi": "ψ", "omega": "ω",
    "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ", "Xi": "Ξ", "Pi": "Π", "Sigma": "Σ", "Phi": "Φ",
    "Psi": "Ψ", "Omega": "Ω",
}

# binary operators get medium spacing, relations thick spacing
BINARY: dict[str, str] = {
    "cdot": "·", "times": "×", "div": "÷", "pm": "±", "mp": "∓", "cup": "∪", "cap": "∩", "setminus": "∖",
    "circ": "∘", "ast": "∗",
}
RELATIONS: dict[str, str] = {
    "leq": "≤", "le": "≤", "geq": "≥", "ge": "≥", "neq": "≠", "ne": "≠", "approx": "≈", "equiv": "≡",
    "sim": "∼", "to": "→", "rightarrow": "→", "leftarrow": "←", "gets": "←", "Rightarrow": "⇒", "implies": "⇒",
    "Leftarrow": "⇐", "Leftrightarrow": "⇔", "iff": "⇔", "mapsto": "↦", "in": "∈", "notin": "∉",
    "subset": "⊂", "subseteq": "⊆", "supset": "⊃", "supseteq": "⊇", "perp": "⊥", "parallel": "∥",
    "propto": "∝", "ll": "≪", "gg": "≫",
}
ORDINARY: dict[str, str] = {
    "infty": "∞", "partial": "∂", "nabla": "∇", "forall": "∀", "exists": "∃", "emptyset": "∅",
    "varnothing": "∅", "prime": "′", "degree": "°", "angle": "∠", "triangle": "△", "neg": "¬",
    "ldots": "…", "dots": "…", "cdots": "⋯", "hbar": "ħ", "ell": "ℓ", "%": "%", "$": "$", "#": "#",
    "&": "&", "_": "_", "{": "{", "}": "}", "|": "‖",
}
BIG_OPERATORS: dict[str, tuple[str, bool]] = {
    # name: (symbol, limits above/below in display style)
    "sum": ("∑", True), "prod": ("∏", True), "coprod": ("∐", True), "bigcup": ("⋃", True),
    "bigcap": ("⋂", True), "int": ("∫", False), "iint": ("∬", False), "iiint": ("∭", False),
    "oint": ("∮", False),
}
FUNCTIONS: dict[str, bool] = {
    # name: takes limits below in display style
    "sin": False, "cos": False, "tan": False, "tg": False, "cot": False, "ctg": False, "sec": False,
    "csc": False, "arcsin": False, "arccos": False, "arctan": False, "arctg": False, "sinh": False,
    "cosh": False, "tanh": False, "log": False, "ln": False, "lg": False, "exp": False, "det": False,
    "dim": False, "ker": False, "deg": False, "arg": False, "gcd": True, "lim": True, "max": True,
    "min": True, "sup": True, "inf": True, "limsup": True, "liminf": True,
}
SPACES: dict[str, float] = {  # in em
    ",": 0.17, ":": 0.22, ">": 0.22, ";": 0.28, "!": -0.17, "quad": 1.0, "qquad": 2.0, " ": 0.33,
    "enspace": 0.5, "thinspace": 0.17,
}
ACCENTS = {"overline", "bar", "vec", "hat", "widehat", "underline", "dot", "tilde"}
FRACTIONS = {"frac", "dfrac", "tfrac", "cfrac"}
TEXT_COMMANDS = {"text", "mathrm", "textrm", "operatorname", "mathit", "textit", "mathbf", "textbf", "mbox"}
DELIMITERS = {"(": "(", ")": ")", "[": "[", "]": "]", "\\{": "{", "\\}": "}", "|": "|", "\\|": "‖",
              ".": "", "\\langle": "⟨", "\\rangle": "⟩", "\\lfloor": "⌊", "\\rfloor": "⌋",
              "\\lceil": "⌈", "\\rceil": "⌉"}
IGNORED = {"displaystyle", "textstyle", "limits", "nolimits", "left.", "right.", "big", "Big", "bigg", "Bigg"}

BINARY_CHARS = set("+−-·×÷±∓∪∩∘∗∖")
RELATION_CHARS = set("=<>≤≥≠≈≡∼→←⇒⇐⇔↦∈∉⊂⊆⊃⊇⊥∥∝≪≫:")
OPEN_CHARS = set("([{⟨⌊⌈")
CLOSE_CHARS = set(")]}⟩⌋⌉")
PUNCT_CHARS = set(",;")


def supported_commands() -> list[str]:
    """Sorted list of all supported commands (for documentation and error hints)."""
    names = set(GREEK) | set(BINARY) | set(RELATIONS) | set(ORDINARY) | set(BIG_OPERATORS) | set(FUNCTIONS)
    names |= {k for k in SPACES if k.isalpha()} | ACCENTS | FRACTIONS | TEXT_COMMANDS
    names |= {"sqrt", "left", "right", "binom"}
    return sorted(n for n in names if n.isalpha())


def symbol_class(char: str) -> str:
    """TeX-like atom class of a character: ord, bin, rel, open, close, punct."""
    if char in BINARY_CHARS:
        return "bin"
    if char in RELATION_CHARS:
        return "rel"
    if char in OPEN_CHARS:
        return "open"
    if char in CLOSE_CHARS:
        return "close"
    if char in PUNCT_CHARS:
        return "punct"
    return "ord"
