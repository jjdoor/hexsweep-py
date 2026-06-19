"""hexsweep core — pure scanning logic. No fs, no walking, no clock.

Finds hardcoded color literals (hex + rgb/hsl functional notation) that should be
design tokens. The differentiation vs a raw grep lives here: comment-aware
blanking (but strings are KEPT, since CSS-in-JS colors live in strings), an
id-selector / url() gate, an allowlist, and a "definition vs usage" split that
exempts ``--token: #fff`` token definitions by default.

Every regex uses explicit ASCII classes ([0-9A-Fa-f], never \\d/\\w/\\s/\\b) and
columns are counted in UTF-8 bytes, so the Node and Python builds emit
byte-for-byte identical output.
"""

import re

# Hex: 3/4/6/8 digits, longest-first; left guard blocks #id chaining / $interp /
# .class / SHAs-with-#; right guard blocks 5/7-digit runs and word continuation.
HEX = r"(?<![0-9A-Za-z_#.$-])#(?:[0-9A-Fa-f]{8}|[0-9A-Fa-f]{6}|[0-9A-Fa-f]{4}|[0-9A-Fa-f]{3})(?![0-9A-Za-z_])"
# Functional rgb()/rgba()/hsl()/hsla() — explicit case classes (no re.I), single
# line. The left guard (like HEX's) stops identifiers ending in rgb/hsl (brgb(), to-hsl()).
FUNC = r"(?<![0-9A-Za-z_$@-])(?:[Rr][Gg][Bb][Aa]?|[Hh][Ss][Ll][Aa]?)\([^)\n]*\)"
COLOR_RE = re.compile(HEX + "|" + FUNC)

_DECL_RE = re.compile(r"([-_$@A-Za-z0-9]+)[ \t]*:[ \t]*[^:]*$")
_BRACE_RE = re.compile(r"[ \t]*\{")
_COMMA_RE = re.compile(r"[ \t]*,")
_URL_RE = re.compile(r"url\([ \t]*['\"]?$")


def comment_styles(ext):
    e = str(ext).lower()
    js = e in ("js", "jsx", "ts", "tsx", "mjs", "cjs")
    css_pre = e in ("scss", "sass", "less")
    css = e == "css"
    html = e in ("html", "htm", "vue", "svelte", "astro")
    return {
        "strings": js or css_pre or css,
        "template": js,
        "line": js or css_pre,
        "block": js or css_pre or css or html,
        "html": html,
    }


def strip_comments(text, ext):
    """Replace comment characters with spaces (newlines preserved) so the color
    regex never matches inside a comment, keeping string contents intact and all
    positions 1:1. Iterates by code point (== Node Array.from) for byte-stable
    columns even with astral chars inside comments."""
    st = comment_styles(ext)
    chars = list(text)
    n = len(chars)
    out = []
    state = "normal"
    delim = ""
    i = 0

    def at(k):
        return chars[k] if k < n else ""

    def blank(c):
        return "\n" if c == "\n" else " "

    while i < n:
        c = chars[i]
        c2 = at(i + 1)
        if state == "normal":
            if st["strings"] and (c == "'" or c == '"' or (st["template"] and c == "`")):
                state = "str"; delim = c; out.append(c); i += 1; continue
            if st["line"] and c == "/" and c2 == "/":
                state = "line"; out.append(" "); out.append(" "); i += 2; continue
            if st["block"] and c == "/" and c2 == "*":
                state = "block"; out.append(" "); out.append(" "); i += 2; continue
            if st["html"] and c == "<" and c2 == "!" and at(i + 2) == "-" and at(i + 3) == "-":
                state = "html"; out.extend([" ", " ", " ", " "]); i += 4; continue
            out.append(c); i += 1; continue
        if state == "str":
            if c == "\\":
                out.append(c)
                if i + 1 < n:
                    out.append(chars[i + 1])
                i += 2; continue
            if c == delim:
                state = "normal"; out.append(c); i += 1; continue
            out.append(c); i += 1; continue
        if state == "line":
            if c == "\n":
                state = "normal"; out.append("\n"); i += 1; continue
            out.append(blank(c)); i += 1; continue
        if state == "block":
            if c == "*" and c2 == "/":
                state = "normal"; out.append(" "); out.append(" "); i += 2; continue
            out.append(blank(c)); i += 1; continue
        if state == "html":
            if c == "-" and c2 == "-" and at(i + 2) == ">":
                state = "normal"; out.extend([" ", " ", " "]); i += 3; continue
            out.append(blank(c)); i += 1; continue
    return "".join(out)


def to_lines(text):
    t = text
    if t and t[0] == "﻿":
        t = t[1:]
    t = t.replace("\r\n", "\n").replace("\r", "\n")
    return t.split("\n")


def byte_len(s):
    return len(s.encode("utf-8"))


def category_of(literal):
    if literal[0] == "#":
        return "hex" + str(len(literal) - 1)
    return re.match(r"[A-Za-z]+", literal).group(0).lower()


def normalize_color(lit):
    s = lit.lower()
    if s[0] == "#":
        h = s[1:]
        if len(h) in (3, 4):
            return "#" + "".join(ch * 2 for ch in h)
        return s
    return re.sub(r"[ \t]", "", s)


def property_and_definition(pre):
    frag = re.split(r"[;{]", pre)[-1]
    m = _DECL_RE.search(frag)
    if not m:
        return (None, False)
    prop = m.group(1)
    is_def = prop.startswith("--") or prop.startswith("$") or prop.startswith("@")
    return (prop, is_def)


def is_structural_hex(pre, post):
    # Followed by `{` => id-selector (a color value never is). Handles
    # `#fff {`, `input:focus #fff {`, minified `}#b{`.
    if _BRACE_RE.match(post):
        return True
    # Followed by `,` => selector list OR value list; a selector only if its own
    # fragment (after the last , { ;) has no `:` value separator.
    if _COMMA_RE.match(post) and re.split(r"[,{;]", pre)[-1].find(":") == -1:
        return True
    if _URL_RE.search(pre):
        return True
    return False


def scan_text(text, file, ext, opts):
    allow = opts.get("allow") or set()
    strict = bool(opts.get("strict"))
    lines = to_lines(strip_comments(text, ext))
    findings = []
    for li, line in enumerate(lines):
        for m in COLOR_RE.finditer(line):
            literal = m.group(0)
            start = m.start()
            pre = line[:start]
            post = line[start + len(literal):]
            if literal[0] == "#" and is_structural_hex(pre, post):
                continue
            if normalize_color(literal) in allow:
                continue
            prop, is_def = property_and_definition(pre)
            if is_def and not strict:
                continue
            findings.append({
                "file": file, "line": li + 1, "column": byte_len(pre) + 1,
                "literal": literal, "category": category_of(literal),
                "property": prop, "isDefinition": is_def,
            })
    return findings


def sort_findings(findings):
    return sorted(findings, key=lambda f: (f["file"].encode("utf-8"), f["line"], f["column"]))


def build_allow(items):
    s = set()
    for item in items or []:
        t = item.strip()
        if t:
            s.add(normalize_color(t))
    return s


def split_color_list(s):
    """Split a comma list, but NOT on commas inside rgb()/hsl() parens."""
    out = []
    cur = ""
    depth = 0
    for ch in str(s):
        if ch == "(":
            depth += 1
            cur += ch
        elif ch == ")":
            if depth > 0:
                depth -= 1
            cur += ch
        elif ch == "," and depth == 0:
            out.append(cur)
            cur = ""
        else:
            cur += ch
    out.append(cur)
    return out


def summarize(findings, files_scanned):
    files = {f["file"] for f in findings}
    return {"filesScanned": files_scanned, "filesWithFindings": len(files), "findingCount": len(findings)}


def to_json(findings, summary):
    return {
        "version": 1,
        "summary": summary,
        "findings": [{
            "file": f["file"], "line": f["line"], "column": f["column"], "literal": f["literal"],
            "category": f["category"], "property": f["property"], "isDefinition": f["isDefinition"],
        } for f in findings],
    }


PLAIN = {"red": lambda s: s, "green": lambda s: s, "yellow": lambda s: s,
         "dim": lambda s: s, "bold": lambda s: s, "cyan": lambda s: s}


def format_report(findings, summary, paint=None, opts=None):
    p = paint or PLAIN
    quiet = bool(opts and opts.get("quiet"))
    if not findings:
        n = summary["filesScanned"]
        return p["green"]("✓ no hardcoded colors found") + f" ({n} file{'' if n == 1 else 's'} scanned)"
    lines = []
    if not quiet:
        current = None
        for f in findings:
            if f["file"] != current:
                if current is not None:
                    lines.append("")
                current = f["file"]
                cnt = sum(1 for x in findings if x["file"] == f["file"])
                lines.append(p["bold"](f["file"]) + p["dim"](f"  ({cnt})"))
            loc = p["dim"](f"{f['line']}:{f['column']}")
            lit = p["yellow"](f["literal"])
            tag = p["cyan"](f"[{f['category']}]")
            prop = p["dim"](f"  {f['property']}") if f["property"] else ""
            lines.append(f"  {loc}  {lit}  {tag}{prop}")
        lines.append("")
    fc = summary["findingCount"]
    ff = summary["filesWithFindings"]
    clean = summary["filesScanned"] - ff
    lines.append(
        p["red"](f"✖ {fc} hardcoded color{'' if fc == 1 else 's'} in {ff} file{'' if ff == 1 else 's'}")
        + p["dim"](f" ({clean} file{'' if clean == 1 else 's'} clean)"))
    return "\n".join(lines)
