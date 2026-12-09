"""App language (plan §1): English source strings, translations in clockedin/translations/<lang>.json.

UI code calls tr() as usual; strings kept in containers are marked with N_() so the extractor (and the test that
checks every string has a translation) can find them. Static error messages (raise X('...')) are translated
when shown."""
import ast
import json
from pathlib import Path

APP_LANGUAGES = {'en': 'English', 'it': 'Italiano'}
TRANSLATIONS = Path(__file__).with_name('translations')


def N_(text: str) -> str:
    """Mark a string for translation where it is defined; it is translated where it is shown."""
    return text


def load(lang: str) -> dict[str, str]:
    path = TRANSLATIONS / f'{lang}.json'
    return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}


def _name(node) -> str | None:
    if isinstance(node, ast.Call):
        f = node.func
        return f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else None
    return None


def _const(node) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def extract(root: Path) -> set[str]:
    """Every translatable string in the package: tr()/translate()/N_() literals, literals of tuples iterated by a
    loop that passes the loop variable to tr(), and static messages of raised exceptions."""
    found: set[str] = set()
    for path in root.rglob('*.py'):
        tree = ast.parse(path.read_text(encoding='utf-8'))
        for node in ast.walk(tree):
            name = _name(node)
            if name in ('tr', 'N_') and node.args and _const(node.args[0]):
                found.add(_const(node.args[0]))
            elif name == 'translate' and len(node.args) > 1 and _const(node.args[1]):
                found.add(_const(node.args[1]))
            elif isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call) and node.exc.args \
                    and _const(node.exc.args[0]):
                found.add(_const(node.exc.args[0]))
            # for a, b in (('x', 'Label'), ...): self.tr(b)   /   [self.tr(h) for h in ('A', 'B')]
            loops = []
            if isinstance(node, ast.For):
                loops.append((node.target, node.iter, node.body))
            elif isinstance(node, (ast.ListComp, ast.GeneratorExp, ast.SetComp)):
                loops += [(g.target, g.iter, [node.elt]) for g in node.generators]
            for target, it, body in loops:
                if not isinstance(it, (ast.Tuple, ast.List)):
                    continue
                names = [target.id] if isinstance(target, ast.Name) else \
                    [t.id if isinstance(t, ast.Name) else None for t in getattr(target, 'elts', [])]
                used = {a.id for b in body for c in ast.walk(b) if _name(c) == 'tr' for a in c.args
                        if isinstance(a, ast.Name)}
                for item in it.elts:
                    values = [item] if isinstance(target, ast.Name) else getattr(item, 'elts', [])
                    for n, v in zip(names, values):
                        if n in used and _const(v):
                            found.add(_const(v))
    return found
