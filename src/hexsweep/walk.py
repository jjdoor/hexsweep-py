"""hexsweep IO — directory walking and file reading. No scanning logic.

Both builds must discover the SAME set of files (findings are sorted by path
afterwards, so visit order doesn't affect output — but the file SET must match):
identical ignore dirs, identical extension filter, identical symlink policy
(never follow), and identical "skip non-UTF-8 / binary" policy.
"""

import os
import stat as _stat

IGNORE_DIRS = {
    "node_modules", ".git", ".svn", ".hg", "dist", "build", "out",
    "coverage", ".next", ".nuxt", "vendor", ".cache",
}

DEFAULT_EXTS = [
    "css", "scss", "sass", "less", "vue", "svelte",
    "jsx", "tsx", "js", "ts", "html", "htm", "astro",
]


def to_posix(p):
    s = p.replace(os.sep, "/")
    return s[2:] if s.startswith("./") else s  # normalize `.`-root like Node path.join does


def collect_files(roots, exts, exclude_dirs):
    ext_set = {e.lower() for e in exts}
    ignore = set(IGNORE_DIRS) | set(exclude_dirs or [])
    out = []

    def visit(p, is_root):
        try:
            st = os.stat(p) if is_root else os.lstat(p)
        except OSError:
            return
        if not is_root and _stat.S_ISLNK(st.st_mode):
            return  # never follow symlinks during recursion
        if _stat.S_ISDIR(st.st_mode):
            if not is_root and os.path.basename(p) in ignore:
                return
            try:
                entries = os.listdir(p)
            except OSError:
                return
            entries.sort(key=lambda s: s.encode("utf-8"))
            for e in entries:
                visit(os.path.join(p, e), False)
        elif _stat.S_ISREG(st.st_mode):
            ext = os.path.splitext(p)[1][1:].lower()
            if ext in ext_set:
                out.append(p)

    for r in roots:
        visit(r, True)
    return out


def read_file_text(p):
    """Read a file as UTF-8 text, or None if binary / not valid UTF-8 (skipped
    identically to the Node build, which detects invalid bytes by re-encoding)."""
    try:
        with open(p, "rb") as fh:
            buf = fh.read()
    except OSError:
        return None
    if b"\x00" in buf:
        return None
    try:
        return buf.decode("utf-8")
    except UnicodeDecodeError:
        return None
