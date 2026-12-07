"""Describe syntax in a bounded indexed Python excerpt without evaluating it."""

import ast
from dataclasses import dataclass
from textwrap import dedent

from app.services.source import SECRET_CONTENT

_FUNCTION = (ast.FunctionDef, ast.AsyncFunctionDef)
_METHODS = {"get", "post", "put", "patch", "delete", "options", "head"}
_MISSING = object()


@dataclass(frozen=True)
class Fact:
    kind: str
    name: str
    start: int
    end: int
    values: dict
    owner: str = ""


def _literal(node):
    if isinstance(node, ast.Constant) and type(node.value) in (str, bool, int, float, type(None)):
        return node.value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        value = _literal(node.operand)
        if type(value) in (int, float):
            return -value if isinstance(node.op, ast.USub) else value
    return _MISSING


def _value(node):
    value = _literal(node)
    if value is not _MISSING:
        return repr(value)
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)) and all(_literal(part) is not _MISSING for part in node.elts):
        return ast.unparse(node)
    return None


def _options(node):
    return {item.arg: item.value for item in node.keywords if item.arg} if isinstance(node, ast.Call) else {}


def _arguments(node):
    args = node.args
    positioned = [*args.posonlyargs, *args.args]
    return list(zip(positioned, [None] * (len(positioned) - len(args.defaults)) + args.defaults, strict=True)) + list(
        zip(args.kwonlyargs, args.kw_defaults, strict=True)
    )


def _parameters(node, emit):
    for param, default in _arguments(node):
        data = {}
        argument = default if default is not None else param
        if isinstance(default, ast.Call) and isinstance(default.func, ast.Name) and default.func.id == "Query":
            options = _options(default)
            data = {key: value for key in ("ge", "gt", "le", "lt")
                    if type(value := _literal(options.get(key))) in (int, float)}
            default = default.args[0] if default.args else options.get("default")
        value = _literal(default)
        if value is not _MISSING:
            data["default"] = value
        emit("parameter", param.arg, param, data, end=argument.end_lineno)


def _decorators(node, emit):
    for decorator in node.decorator_list:
        if not isinstance(decorator, ast.Call) or not isinstance(decorator.func, ast.Attribute):
            continue
        value = _literal(decorator.args[0]) if decorator.args else _MISSING
        method = decorator.func.attr
        if method in _METHODS and isinstance(value, str) and value.startswith("/"):
            details = {"method": method.upper(), "path": value}
            status = _literal(_options(decorator).get("status_code"))
            if type(status) is int:
                details["status"] = status
            emit("route", node.name, decorator, details)
        elif method == "on_event" and value in ("startup", "shutdown"):
            emit("event", node.name, decorator, {"event": value})


def _duration_guards(test):
    """Recognize only explicit elapsed-time comparisons with literal timedeltas."""
    options = test.values if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.Or) else [test]
    for expr in options:
        if not isinstance(expr, ast.Compare) or len(expr.ops) != 1 or not isinstance(expr.ops[0], (ast.Gt, ast.GtE)):
            continue
        left, right = expr.left, expr.comparators[0]
        if (not isinstance(left, ast.BinOp) or not isinstance(left.op, ast.Sub)
                or not isinstance(left.left, ast.Name) or not isinstance(left.right, ast.Name)
                or not isinstance(right, ast.Call) or not isinstance(right.func, ast.Name)
                or right.func.id != "timedelta" or right.args or len(right.keywords) != 1):
            continue
        arg = right.keywords[0]
        units = {"seconds": 1, "minutes": 60, "hours": 3600, "days": 86400}
        value = _literal(arg.value)
        if arg.arg in units and type(value) in (int, float):
            yield value * units[arg.arg], isinstance(expr.ops[0], ast.GtE)


def _explicit_error(node):
    expr = node.exc
    if not isinstance(expr, ast.Call) or not isinstance(expr.func, ast.Name) or expr.func.id != "HTTPException":
        return None
    options = _options(expr)
    status = _literal(expr.args[0] if expr.args else options.get("status_code"))
    message = _literal(expr.args[1] if len(expr.args) > 1 else options.get("detail"))
    return (status, message) if type(status) is int and isinstance(message, str) else None


def _statements(body, emit, guards=()):
    for node in body:
        if isinstance(node, ast.If):
            emit("condition", "", node.test, {"expression": ast.unparse(node.test)})
            _statements(node.body, emit, (*guards, (node.test, False)))
            _statements(node.orelse, emit, (*guards, (node.test, True)))
        elif isinstance(node, ast.Try):
            _statements(node.body, emit, guards)
            for handler in node.handlers:
                _statements(handler.body, emit, (*guards, (handler, False), (node, False)))
        elif isinstance(node, ast.Raise) and (error := _explicit_error(node)):
            conditions = []
            for guard, negated in guards:
                if isinstance(guard, ast.ExceptHandler):
                    conditions.append(f"except {ast.unparse(guard.type)}" if guard.type else "except")
                elif isinstance(guard, ast.Try):
                    continue
                else:
                    conditions.append(f"not ({ast.unparse(guard)})" if negated else ast.unparse(guard))
            limits = list(_duration_guards(guards[0][0])) if len(guards) == 1 and not guards[0][1] else []
            emit("error", "", node, {"status": error[0], "message": error[1], "guards": conditions,
                                     "elapsed": limits}, start=min((guard.lineno for guard, _ in guards), default=node.lineno))
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.Expr, ast.Return)):
            value = node.value
            if isinstance(value, ast.Await):
                value = value.value
            if isinstance(value, ast.Call) and isinstance(value.func, (ast.Attribute, ast.Name)):
                target = ast.unparse(node.targets[0]) if isinstance(node, ast.Assign) else None
                emit("call", ast.unparse(value.func), node, {"expression": ast.unparse(value), "target": target,
                                                           "conditional": bool(guards), "returns": isinstance(node, ast.Return)})
            elif isinstance(value, ast.Dict) and isinstance(node, (ast.Assign, ast.Return)):
                fields = {key: ast.unparse(field) for label, field in zip(value.keys, value.values, strict=True)
                          if isinstance(key := _literal(label), str)}
                if fields:
                    emit("fields", ast.unparse(node.targets[0]) if isinstance(node, ast.Assign) else "response", node, fields)
            elif isinstance(node, ast.Assign) and isinstance(value, (ast.BinOp, ast.IfExp, ast.Compare)):
                emit("assignment", ast.unparse(node.targets[0]), node, {"expression": ast.unparse(value)})
            elif isinstance(node, ast.Return) and _value(value) is not None:
                emit("return", "", node, {"value": _value(value), "conditional": bool(guards)})


def extract(item):
    source = item.content
    if (not item.path.lower().endswith(".py") or len(source.encode()) > 10_000 or item.end - item.start >= 128
            or len(source.split("\n")) != item.end - item.start + 1 or SECRET_CONTENT.search(source)):
        return []
    try:
        module = ast.parse(dedent(source))
    except (SyntaxError, ValueError, RecursionError):
        return []
    facts = []

    def emit(kind, name, node, values, *, start=None, end=None, owner=""):
        first = item.start + (start or node.lineno) - 1
        last = item.start + (end or node.end_lineno) - 1
        facts.append(Fact(kind, name, first, last, values, owner))

    def declarations(nodes):
        for node in nodes:
            if isinstance(node, ast.ClassDef):
                emit("class", node.name, node, {}, end=node.lineno)
                declarations(node.body)
            elif isinstance(node, _FUNCTION):
                def function_fact(*args, **kwargs):
                    emit(*args, **kwargs, owner=node.name)

                function_fact("function", node.name, node, {}, end=node.lineno)
                _decorators(node, function_fact)
                _parameters(node, function_fact)
                _statements(node.body, function_fact)
            elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for target in targets:
                    if isinstance(target, ast.Name) and target.id.isupper() and (value := _value(node.value)) is not None:
                        emit("constant", target.id, node, {"value": value})

    try:
        declarations(module.body)
    except RecursionError:
        return []
    return facts
