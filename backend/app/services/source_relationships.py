"""Read bounded indexed Python modules and resolve unambiguous static relationships."""
import ast
import re
from collections import defaultdict, deque
from dataclasses import dataclass
from pathlib import PurePosixPath

from sqlalchemy import text

from app.services import chat_facts, vector_store
from app.services.source import SECRET_CONTENT

_FUNCTION = (ast.FunctionDef, ast.AsyncFunctionDef)
_MAX_FILE_LINES = 500
_MAX_FILE_BYTES = 40_000
_MAX_CHUNKS = 240
_TOKEN = re.compile(r"[a-z][a-z0-9]*")
_STOP = {"what", "which", "when", "does", "explain", "complete", "workflow", "from", "endpoint",
         "to", "the", "api", "service", "layer", "including", "validation", "and", "error", "handling",
         "about", "business", "rule", "determine", "existing", "calculate", "calculation",
         "add", "introduce", "automatic", "allow", "how", "step", "by", "per", "more", "than", "day"}


def terms(value):
    value = re.sub(r"([a-z])([A-Z])", r"\1 \2", value)
    return {w.removesuffix("s") for w in _TOKEN.findall(value.casefold()) if len(w) > 1} - _STOP


def _continuous(rows):
    lines = {}
    for start, end, chunk in rows:
        values = chunk.split("\n")
        if end > _MAX_FILE_LINES or len(values) != end - start + 1:
            return None
        for index, line in enumerate(values, start):
            if lines.setdefault(index, line) != line:
                return None
    if not lines or len(lines) != max(lines) or min(lines) != 1:
        return None
    source = "\n".join(lines[index] for index in range(1, len(lines) + 1))
    return source if len(source.encode()) <= _MAX_FILE_BYTES and not SECRET_CONTENT.search(source) else None


@dataclass(frozen=True)
class Symbol:
    path: str
    node: ast.AST


class Sources:
    def __init__(self, snapshot, files):
        self.snapshot = snapshot
        self.files = {}
        self.symbols = {}
        self.modules = defaultdict(list)
        self.aliases = {}
        for path, rows in files.items():
            source = _continuous(rows)
            if source is None:
                continue
            try:
                tree = ast.parse(source)
            except (ValueError, SyntaxError, RecursionError):
                continue
            self.files[path] = source.split("\n")
            module = path[:-3].replace("/", ".").removesuffix(".__init__")
            self.modules[module].append(path)
            symbols = defaultdict(list)
            aliases = defaultdict(set)
            package = module.split(".") if path.endswith("/__init__.py") else module.split(".")[:-1]
            for node in tree.body:
                if isinstance(node, _FUNCTION):
                    symbols[node.name].append(node)
                elif isinstance(node, ast.Import):
                    for imported in node.names:
                        aliases[imported.asname or imported.name.split(".")[0]].add(
                            imported.name if imported.asname else imported.name.split(".")[0])
                elif isinstance(node, ast.ImportFrom):
                    if node.level > len(package):
                        continue
                    prefix = package[:len(package) - node.level + 1] if node.level else []
                    prefix += (node.module or "").split(".")
                    for imported in node.names:
                        if imported.name != "*":
                            aliases[imported.asname or imported.name].add(".".join(
                                s for s in (*prefix, imported.name) if s))
                elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                    # A module assignment can shadow an import or function.
                    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                    for target in targets:
                        if isinstance(target, ast.Name):
                            symbols[target.id].append(node)
            self.symbols[path] = {name: Symbol(path, nodes[0]) for name, nodes in symbols.items()
                                  if len(nodes) == 1 and isinstance(nodes[0], _FUNCTION) and name not in aliases}
            self.aliases[path] = {name: next(iter(targets)) for name, targets in aliases.items()
                                  if name not in symbols and len(targets)==1}

    def functions(self):
        return [s for row in self.symbols.values() for s in row.values()]

    def window(self, symbol):
        node = symbol.node
        start = min((d.lineno for d in node.decorator_list), default=node.lineno)
        return self.lines(symbol.path, start, node.end_lineno)

    def lines(self, path, first, last):
        return vector_store.ProjectMatch(self.snapshot, path, first, last,
            "\n".join(self.files[path][first - 1:last]), None, anchor=True)

    def resolve(self, owner, expression):
        parts = expression.split(".")
        if len(parts) == 1 and expression in self.symbols[owner.path]:
            return self.symbols[owner.path][expression]
        prefix = self.aliases[owner.path].get(parts[0])
        if not prefix:
            return None
        module, _, name = ".".join([prefix, *parts[1:]]).rpartition(".")
        paths = self.modules.get(module, [])
        return self.symbols[paths[0]].get(name) if len(paths) == 1 else None

    def calls(self, symbol):
        # Nested functions, comprehensions and dynamic attributes can have different bindings.
        node = symbol.node
        locals_ = {a.arg for a in ast.walk(node.args) if isinstance(a, ast.arg)}
        locals_.update(n.id for n in ast.walk(node) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store))
        queue = list(node.body)
        while queue:
            child = queue.pop()
            if isinstance(child, (*_FUNCTION, ast.Lambda, ast.ClassDef, ast.comprehension)):
                continue
            if isinstance(child, ast.Call):
                if isinstance(child.func, (ast.Name, ast.Attribute)):
                    name = ast.unparse(child.func)
                    if re.fullmatch(r"[\w.]+", name) and name.split(".")[0] not in locals_:
                        yield child, self.resolve(symbol, name)
            queue.extend(ast.iter_child_nodes(child))

    def trace(self, roots, settings, *, callers=False):
        queue = deque((s, 0) for s in roots)
        visited, files, found = set(), set(), []
        reverse = defaultdict(list)
        if callers:
            for s in self.functions():
                for _, target in self.calls(s):
                    if target:
                        reverse[target].append(s)
        while queue and len(found) < settings.source_trace_symbols:
            symbol, depth = queue.popleft()
            if symbol in visited or (symbol.path not in files and len(files) >= settings.source_trace_files):
                continue
            visited.add(symbol)
            files.add(symbol.path)
            found.append(symbol)
            if depth < settings.source_trace_depth:
                edges = [target for _, target in sorted(self.calls(symbol), key=lambda item: item[0].lineno) if target]
                queue.extend((target, depth+1) for target in (*reverse[symbol], *edges))
        return found


def load(connection, project, snapshot, settings):
    rows = connection.execute(text(f"""
        WITH files AS (
            SELECT c.file_path FROM afa.code_chunks c
            JOIN afa.analysis_jobs a ON a.id=c.analysis_id
            JOIN afa.repositories r ON r.id=a.repository_id
            WHERE a.id=:pin AND r.id=:repo AND r.project_id=:project AND {vector_store._VALID_SNAPSHOT}
              AND c.file_path LIKE '%.py'
            GROUP BY c.file_path
            HAVING max(c.end_line)<=:lines AND sum(octet_length(c.content))<=:bytes
            ORDER BY c.file_path LIMIT :files
        )
        SELECT c.file_path,c.start_line,c.end_line,c.content FROM afa.code_chunks c
        JOIN files USING (file_path) WHERE c.analysis_id=:pin
        ORDER BY c.file_path,c.start_line,c.end_line LIMIT :chunks
    """), {"pin":snapshot.id,"repo":snapshot.repository_id,"project":project,
           "lines":_MAX_FILE_LINES,"bytes":2*_MAX_FILE_BYTES,"files":settings.source_trace_scan_files,
           "chunks":_MAX_CHUNKS}).all()
    # Discard the possibly truncated final file at the row cap.
    truncated = rows[-1][0] if len(rows) == _MAX_CHUNKS else None
    groups = defaultdict(list)
    for path, start, end, source in rows:
        if path != truncated and ".." not in PurePosixPath(path).parts:
            groups[path].append((start, end, source))
    return Sources(snapshot, groups)


def roots(graph, query):
    query_terms = terms(query)
    explicit = re.findall(r"(?<!\w)[a-zA-Z][\w]*_[\w]+", query.casefold().replace("-", "_"))
    known = graph.functions()
    direct = [s for s in known if s.node.name.casefold() in explicit]
    if direct:
        return direct
    ranked = [(len(terms(s.node.name) & query_terms), s) for s in known]
    return [s for score, s in ranked if score >= 2 and score == max(v for v, _ in ranked)] if ranked else []


def facts(graph, symbol):
    item = graph.window(symbol)
    return item, chat_facts.extract(item)
