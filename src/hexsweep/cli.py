import json
import os
import signal
import sys

from . import __version__
from . import core
from . import walk as walkmod


def _mk_paint(on):
    def col(c, s):
        return f"\x1b[{c}m{s}\x1b[0m" if on else s
    return {
        "red": lambda s: col("31", s), "green": lambda s: col("32", s),
        "yellow": lambda s: col("33", s), "dim": lambda s: col("2", s),
        "bold": lambda s: col("1", s), "cyan": lambda s: col("36", s),
    }


def _help(p):
    b = p["bold"]
    return (
        f"{b('hexsweep')} — find hardcoded colors that should be design tokens. Zero dependencies.\n"
        "\n"
        "Scans your source for raw color literals (#hex, rgb()/hsl()) that escaped a\n"
        "design-token migration — the `background: #3f82f0` that should be `var(--primary)`.\n"
        "Token definitions (`--primary: #3f82f0`) are allowed by default; usages are flagged.\n"
        "\n"
        f"{b('Usage')}\n"
        "  hexsweep [path...]          Scan paths (default: current directory)\n"
        "  hexsweep src/ --json        Machine-readable output, for CI\n"
        "\n"
        f"{b('Options')}\n"
        "  --ext css,scss,tsx     Override the scanned extension set\n"
        "  --allow \"#000,#fff\"    Allowlist literals that are OK to hardcode\n"
        "  --strict               Also flag token DEFINITIONS (--x/$x/@x), not just usages\n"
        "  --exclude dirA,dirB    Extra directory names to skip (node_modules/.git/dist… already skipped)\n"
        "  --json                 JSON output (byte-identical across the Node and Python builds)\n"
        "  --quiet                Only print the summary line\n"
        "  --no-color             Disable ANSI color\n"
        "  --help | --version\n"
        "\n"
        f"{b('Exit')}  0 clean · 1 hardcoded colors found · 2 error\n"
    )


def main(argv=None):
    try:
        signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    except (AttributeError, ValueError):
        pass

    argv = list(sys.argv[1:] if argv is None else argv)
    use_color = sys.stdout.isatty() and not os.environ.get("NO_COLOR")

    def die(msg):
        sys.stderr.write(_mk_paint(use_color)["red"](f"hexsweep: {msg}\n"))
        return 2

    dd_idx = argv.index("--") if "--" in argv else len(argv)
    pre_argv = argv[:dd_idx]
    if "-h" in pre_argv or "--help" in pre_argv:
        sys.stdout.write(_help(_mk_paint(use_color)))
        return 0
    if "-v" in pre_argv or "--version" in pre_argv:
        sys.stdout.write(__version__ + "\n")
        return 0

    as_json = strict = quiet = no_color = False
    exts = None
    allow_list = []
    exclude_dirs = []
    roots = []
    dd = False
    i = 0
    while i < len(argv):
        a = argv[i]
        if dd:
            roots.append(a); i += 1; continue
        if a == "--":
            dd = True; i += 1; continue
        eq = a.find("=")
        flag = a[:eq] if (a.startswith("--") and eq != -1) else a
        inline = a[eq + 1:] if (a.startswith("--") and eq != -1) else None

        def take():
            nonlocal i
            if inline is not None:
                return inline
            i += 1
            return argv[i] if i < len(argv) else ""

        if flag == "--json":
            as_json = True
        elif flag == "--strict":
            strict = True
        elif flag == "--quiet":
            quiet = True
        elif flag == "--no-color":
            no_color = True
        elif flag == "--ext":
            exts = [t for t in (s.strip().lstrip(".") for s in take().split(",")) if t]
        elif flag == "--allow":
            allow_list += core.split_color_list(take())
        elif flag == "--exclude":
            exclude_dirs += [s.strip() for s in take().split(",") if s.strip()]
        elif a in ("-h", "--help", "-v", "--version"):
            pass
        elif a.startswith("-") and a != "-":
            return die(f"unknown option: {a} (use -- to end options)")
        else:
            roots.append(a)
        i += 1

    if not roots:
        roots.append(".")
    scan_exts = exts if exts else walkmod.DEFAULT_EXTS
    allow = core.build_allow(allow_list)
    paint = _mk_paint(use_color and not no_color)

    try:
        files = walkmod.collect_files(roots, scan_exts, exclude_dirs)
    except OSError as e:
        return die(str(e))

    findings = []
    for f in files:
        text = walkmod.read_file_text(f)
        if text is None:
            continue
        ext = (f.rsplit(".", 1)[-1] if "." in f else "").lower()
        findings += core.scan_text(text, walkmod.to_posix(f), ext, {"allow": allow, "strict": strict})
    findings = core.sort_findings(findings)
    summary = core.summarize(findings, len(files))

    if as_json:
        sys.stdout.write(json.dumps(core.to_json(findings, summary), indent=2, ensure_ascii=False) + "\n")
    else:
        sys.stdout.write(core.format_report(findings, summary, paint, {"quiet": quiet}) + "\n")
    return 1 if findings else 0
