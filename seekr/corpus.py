"""Ways to fill an index: a folder of files, or the documentation of Python's own standard library."""
import importlib
import inspect
import os
import pkgutil
import re
import sys
import warnings

TEXT_EXT = {".txt", ".md", ".rst", ".py", ".js", ".ts", ".html", ".css", ".c", ".h", ".cpp", ".java", ".go", ".rs",
            ".json", ".yml", ".yaml", ".toml", ".csv", ".tex", ".org"}
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build"}


def index_folder(index, root, max_bytes=2_000_000):
    count = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
        for name in sorted(filenames):
            if os.path.splitext(name)[1].lower() not in TEXT_EXT:
                continue
            path = os.path.join(dirpath, name)
            try:
                if os.path.getsize(path) > max_bytes:
                    continue
                with open(path, encoding="utf-8", errors="replace") as f:
                    text = f.read()
            except OSError:
                continue
            title = os.path.relpath(path, root)
            first = next((l.strip("# ").strip() for l in text.splitlines() if l.strip()), "")
            if name.lower().endswith((".md", ".rst", ".txt")) and first and len(first) < 120:
                title = f"{first} ({title})"
            index.add(title, text, path)
            count += 1
    return count


UNSAFE = {"antigravity", "this", "idlelib", "tkinter", "turtle", "turtledemo", "lib2to3", "ensurepip", "venv", "pydoc_data",
          "__hello__", "__phello__", "_testcapi", "test", "msvcrt", "winreg", "winsound", "_winapi", "nt"}


def index_stdlib(index, verbose=False):
    """Index docstrings of every public module, class and function in the standard library."""
    names = sorted(n for n in getattr(sys, "stdlib_module_names", ()) if not n.startswith("_") and n not in UNSAFE)
    count = 0
    seen = set()
    for modname in names:
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                mod = importlib.import_module(modname)
        except Exception:
            continue
        mods = [mod]
        if hasattr(mod, "__path__"):
            for info in pkgutil.iter_modules(mod.__path__, modname + "."):
                if any(part in UNSAFE or part.startswith("_") for part in info.name.split(".")[1:]) or "test" in info.name:
                    continue
                try:
                    with warnings.catch_warnings():
                        warnings.simplefilter("ignore")
                        mods.append(importlib.import_module(info.name))
                except Exception:
                    pass
        for m in mods:
            doc = inspect.getdoc(m)
            if doc and m.__name__ not in seen:
                seen.add(m.__name__)
                index.add(f"{m.__name__} (module)", doc, m.__name__); count += 1
            for attr, obj in sorted(vars(m).items()):
                if attr.startswith("_") or getattr(obj, "__module__", None) != m.__name__:
                    continue
                if not (inspect.isclass(obj) or inspect.isfunction(obj) or inspect.isbuiltin(obj)):
                    continue
                full = f"{m.__name__}.{attr}"
                doc = inspect.getdoc(obj)
                if not doc or full in seen:
                    continue
                seen.add(full)
                try:
                    sig = re.sub(r"<object object at 0x[0-9a-f]+>", "<default>", str(inspect.signature(obj)))
                except (TypeError, ValueError):
                    sig = "(...)" if callable(obj) else ""
                index.add(f"{full}{sig if not inspect.isclass(obj) else ''}", doc, full); count += 1
                if inspect.isclass(obj):
                    for mname, meth in sorted(vars(obj).items()):
                        if mname.startswith("_") or not callable(meth):
                            continue
                        mdoc = inspect.getdoc(meth)
                        if mdoc and len(mdoc) > 20:
                            index.add(f"{full}.{mname}", mdoc, f"{full}.{mname}"); count += 1
    if verbose:
        print(f"collected {count:,} docstrings", file=sys.stderr)
    return count
