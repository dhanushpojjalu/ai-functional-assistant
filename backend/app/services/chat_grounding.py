"""Select explicit answers and check claims against the scoped source facts."""

import re

from app.services import chat_facts, chat_prompt
from app.services.source import SECRET_CONTENT

_ROUTE = re.compile(r"\b(GET|POST|PUT|PATCH|DELETE|OPTIONS|HEAD)\s+[`\"']?(/[\w.\-/{}]*)", re.I)
_DEFAULT = re.compile(r"\b(defaults?|minimum|maximum|optional\s+(?:query\s+)?(?:filter|parameter))\b", re.I)
_WORKFLOW = re.compile(r"\b(?:walk through|step[- ]by[- ]step|workflow|trace)\b", re.I)
_ERROR = re.compile(r"\b(?:error|exception|reject\w*|invalid|unsupported|duplicate|status and message|can .* accept)\b", re.I)
_README = re.compile(r"(?:^|/)readme(?:\.[^/]+)?$", re.I)
_UNIT_SECONDS = {"second": 1, "minute": 60, "hour": 3600, "day": 86400}
_NUMBER = r"(-?\d+(?:\.\d+)?)"


def _words(value):
    return set(re.findall(r"[a-z0-9_]+", re.sub(r"([a-z])([A-Z])", r"\1 \2", value).lower().replace("-", "_")))


def _mentioned(name, question):
    return re.search(rf"(?<!\w){re.escape(name.casefold())}(?!\w)", question.casefold().replace("-", "_"))


def _code(value):
    text = str(value).replace("\n", "\\n").replace("\r", "\\r")
    fence = "`" * (1 + max((len(run) for run in re.findall(r"`+", text)), default=0))
    return f"{fence} {text} {fence}" if "`" in text else f"`{text}`"


def _prose(line):
    line = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", line.strip())
    return re.sub(r"([\\`*_{}\[\]<>])", r"\\\1", line)


def _pack(parts, *, note=""):
    lines, sources = [], []
    for item, first, last, description in parts:
        if SECRET_CONTENT.search(description) or len(description) > 1250:
            return None
        citation = chat_prompt.citation_for(item, len(sources) + 1, first, last)
        if citation is None:
            return None
        sources.append(citation)
        separator = "\n\n" if description.endswith("```") else " "
        lines.append(f"{description}{separator}[{citation.evidence_id}]")
    if not lines:
        return None
    return "\n\n".join([*lines, note] if note else lines), sources


def _repo_overview(question, evidence, snapshot_count):
    if not re.search(r"\b(?:purpose|overview|describe|what (?:does|do).* do|integrat\w*|work together)\b", question, re.I):
        return None
    sections = []
    for item, _ in evidence:
        if not item.overview or not _README.search(item.path):
            continue
        for start, line in enumerate(item.content.split("\n")[:15], item.start):
            if (re.match(r"[A-Za-z][^<>]{27,399}[.!]$", line.strip()) and not SECRET_CONTENT.search(line)
                    and re.search(r"\b(?:project|demo|repository|application|API|tool|site|service|library)\b", line, re.I)):
                provider = "GitHub" if item.snapshot.provider == "GITHUB" else "GitLab"
                sections.append((item, start, start, f"**{provider}** {_code(item.snapshot.repository)}\n\nREADME description: {_prose(line)}"))
                break
    if len(sections) != snapshot_count or len({item.snapshot.id for item, *_ in sections}) != snapshot_count:
        return None
    note = ""
    if re.search(r"\b(?:integrat\w*|relationship|interact\w*|work together|depend\w*)\b", question, re.I):
        note = "The indexed repository descriptions do not establish an integration between them."
    return _pack(sections, note=note)


def _requirements(question, evidence):
    if not re.search(r"\b(?:prerequisites?|requirements?|what .* require)\b", question, re.I):
        return None
    terms = _words(question) - {"which", "what", "does", "the", "for", "running", "requires", "require"}
    found = {}
    for item, _ in evidence:
        if not _README.search(item.path) or SECRET_CONTENT.search(item.content):
            continue
        for start, line in enumerate(item.content.split("\n"), item.start):
            if (re.match(r"[A-Za-z][^<>]{15,330}\.", line.strip()) and len(terms & _words(line)) >= 2
                    and re.search(r"\brequires?\s+(?:a|an|the)\s", line, re.I)):
                found[item.snapshot.id, item.path, start] = (item, start, start, _prose(line))
    return _pack(found.values()) if len(found) == 1 else None


def _routes(evidence, route):
    method, path = route.groups()
    found = []
    for item, facts in evidence:
        for fact in facts:
            if fact.kind == "route" and fact.values["method"] == method.upper() and fact.values["path"] == path:
                found.append((item, fact, [candidate for candidate in facts if candidate.owner == fact.owner]))
    return found


def _parameters(question, item, candidates, route=None):
    params = [fact for fact in candidates if fact.kind == "parameter"]
    named = [fact for fact in params if _mentioned(fact.name, question)]
    params = named or params
    if not named and re.search(r"\b(?:page|pagination|paging)\b", question, re.I):
        params = [fact for fact in params if re.search(r"(?:^|_)(?:page|limit|offset|cursor|per_page)(?:_|$)", fact.name)]
    optional_filter = bool(re.search(r"\boptional\s+(?:query\s+)?filter", question, re.I))
    if optional_filter:
        params = [fact for fact in params if "default" in fact.values and fact.values["default"] is None]
    if not params or len(params) > 6:
        return None
    fields = [key for label, key in ((r"\bdefaults?\b", "default"), (r"\bmaximum\b", "le"),
                                     (r"\bminimum\b", "ge")) if re.search(label, question, re.I)]
    parts = []
    for param in params:
        values = param.values
        details = []
        for field in fields or ["default"]:
            if field not in values:
                stricter = {"ge": ("gt", "greater than"), "le": ("lt", "less than")}.get(field)
                if not stricter or stricter[0] not in values:
                    return None
                details.append(f"{stricter[1]} {_code(values[stricter[0]])}")
            else:
                label = {"default": "default", "ge": "minimum", "le": "maximum"}[field]
                details.append(f"{label} {_code(repr(values[field]))}")
        description = " is optional and has " if optional_filter else " has "
        text = _code(param.name) + description + " and ".join(details) + "."
        parts.append((item, param.start, param.end, text))
    if route:
        heading = f"**{route.values['method']}** {_code(route.values['path'])}"
        parts.insert(0, (item, route.start, route.end, heading))
    return _pack(parts)


def _elapsed(question):
    match = re.search(r"\b(\d+(?:\.\d+)?)\s+(second|minute|hour|day)s?\s+after\b", question, re.I)
    return float(match[1]) * _UNIT_SECONDS[match[2].lower()] if match else None


def _error(question, item, facts):
    duration = _elapsed(question)
    terms = _words(question)
    if "unsupported" in terms:
        terms.add("invalid")
    terms -= {"code", "can", "status", "message", "return", "error", "what", "raises", "accept", "when", "the"}
    ranked = []
    for fact in facts:
        if fact.kind != "error":
            continue
        data = fact.values
        if duration is not None:
            if any(duration > value or inclusive and duration == value for value, inclusive in data["elapsed"]):
                ranked.append((1, fact))
            continue
        guard = " ".join(data["guards"])
        score = len(terms & _words(guard + " " + data["message"]))
        if (re.search(r"\b(?:repeat(?:ed|ing)?|already|second attempt)\b", question, re.I)
                and re.search(r"\b(?:already|duplicate|repeat\w*)\b", data["message"], re.I)):
            score += 5
        if re.search(r"\bno\b.*\bfound\b", question, re.I) and data["message"].lower().startswith("no "):
            if _words(data["message"]) <= _words(question):
                score += 5
        if score:
            ranked.append((score, fact))
    if not ranked:
        return None
    max_rank = max(score for score, _ in ranked)
    best = [fact for score, fact in ranked if score == max_rank]
    if len(best) != 1:
        return None
    fact = best[0]
    data = fact.values
    text = f"**HTTP {data['status']}** with the exact message {_code(data['message'])}."
    if data["guards"]:
        text += " The source branch is guarded by " + " and ".join(_code(guard) for guard in data["guards"]) + "."
    if duration is not None:
        text += " This applies if execution reaches the elapsed-time check."
    return _pack([(item, fact.start, fact.end, text)])


def _workflow(item, facts):
    parts, steps = [], []
    for fact in facts:
        data = fact.values
        if fact.kind == "call" and not data["conditional"]:
            if data["target"]:
                step = f"Set {_code(data['target'])} from {_code(data['expression'])}."
            elif data["returns"]:
                step = f"Return the result of {_code(data['expression'])}."
            else:
                step = f"Call {_code(data['expression'])}."
        elif fact.kind == "fields":
            selected = [f"{key} = {value}" for key, value in data.items()][:10]
            step = f"Build {_code(fact.name)} with " + ", ".join(_code(field) for field in selected) + "."
        elif fact.kind == "error":
            condition = " and ".join(_code(guard) for guard in data["guards"])
            step = (f"When {condition}, raise" if condition else "Raise") + f" HTTP {data['status']} with {_code(data['message'])}."
        elif fact.kind == "return" and not data["conditional"]:
            step = f"Return {_code(data['value'])}."
        elif fact.kind == "assignment":
            step = f"Set {_code(fact.name)} from {_code(data['expression'])}."
        else:
            continue
        if len(step) > 480:
            continue
        steps.append((fact, step))
        if len(steps) == 12:
            break
    if not steps:
        return None
    # Split a long workflow across two citations while keeping its source ranges intact.
    for begin in range(0, len(steps), 3):
        end = min(begin + 3, len(steps))
        if begin != end:
            section = steps[begin:end]
            first = min(fact.start for fact, _ in section)
            last = max(fact.end for fact, _ in section)
            text = "\n".join(f"{i}. {step}" for i, (_, step) in enumerate(section, begin + 1))
            parts.append((item, first, last, text))
    return _pack(parts, note="These steps are visible in the indexed function. The helper internals and other paths are unverified.")


class Grounding:
    def __init__(self):
        self._facts = {}

    def facts(self, item):
        if item not in self._facts:
            self._facts[item] = chat_facts.extract(item)
        return self._facts[item]

    def prompt_facts(self, item):
        return [{"kind": fact.kind, "name": fact.name, "lines": [fact.start, fact.end], **fact.values}
                for fact in self.facts(item) if fact.kind in {"parameter", "route", "error", "constant"} and fact.values][:4]

    def answer(self, question, matches, snapshot_count):
        evidence = [(item, self.facts(item)) for item in matches]
        if snapshot_count > 1:
            # An overview needs independent evidence for each selected repository.
            return _repo_overview(question, evidence, snapshot_count)
        if result := _requirements(question, evidence):
            return result
        route = _ROUTE.search(question)
        if route:
            selected = _routes(evidence, route)
            if len(selected) != 1:
                return None
            item, fact, candidates = selected[0]
            if _DEFAULT.search(question):
                return _parameters(question, item, candidates, fact)
            if re.search(r"\b(?:handler|route|endpoint|status code)\b", question, re.I):
                operation = f"**{fact.values['method']}** {_code(fact.values['path'])} declares handler {_code(fact.name)}."
                if "status" in fact.values:
                    operation += f" It declares HTTP {fact.values['status']}."
                end = next(candidate.end for candidate in candidates if candidate.kind == "function")
                return _pack([(item, fact.start, end, operation)])
            return None

        exact = [(item, fact) for item, facts in evidence if item.anchor for fact in facts
                 if fact.kind == "constant" and _mentioned(fact.name, question)]
        if len(exact) == 1 and re.search(r"\b(?:constant|values?|default|set)\b", question, re.I):
            item, fact = exact[0]
            return _pack([(item, fact.start, fact.end, f"{_code(fact.name)} is assigned {_code(fact.values['value'])}.")])
        functions = [(item, fact, [candidate for candidate in facts if candidate.owner == fact.owner])
                     for item, facts in evidence if item.anchor for fact in facts
                     if fact.kind == "function" and _mentioned(fact.name, question)]
        if len(functions) > 1 and _ERROR.search(question) and not _WORKFLOW.search(question):
            functions = [entry for entry in functions if any(fact.kind == "error" for fact in entry[2])]
        if len(functions) != 1:
            return None
        item, symbol, facts = functions[0]
        if _DEFAULT.search(question):
            return _parameters(question, item, facts)
        if event := next((fact for fact in facts if fact.kind == "event" and _mentioned(fact.values["event"], question)), None):
            calls = [fact for fact in facts if fact.kind == "call" and not fact.values["conditional"]]
            if calls:
                names = ", ".join(_code(fact.values["expression"]) for fact in calls)
                return _pack([(item, event.start, max(fact.end for fact in calls),
                               f"The {_code(event.values['event'])} hook {_code(symbol.name)} calls {names}.")])
        if _WORKFLOW.search(question):
            return _workflow(item, facts)
        if _ERROR.search(question):
            return _error(question, item, facts)
        return None

    def claim_matches(self, claim, item):
        other_provider = "gitlab" if item.snapshot.provider == "GITHUB" else "github"
        if re.search(rf"\b{other_provider}\s+(?:repository|project)\b", claim, re.I):
            return False
        facts = self.facts(item)
        for fact in facts:
            if fact.kind != "parameter" or not _mentioned(fact.name, claim):
                continue
            name = re.escape(fact.name)
            flat = claim.replace("`", "").replace("*", "")
            coordinated = re.search(rf"\bdefault and maximum\s+{name}\b[^.\d]*{_NUMBER}\s+and\s+{_NUMBER}", flat, re.I)
            if coordinated and any(key in fact.values and fact.values[key] != float(value)
                                   for key, value in zip(("default", "le"), coordinated.groups(), strict=True)):
                return False
            for label, key in (("default", "default"), ("minimum", "ge"), ("maximum", "le")):
                value = fact.values.get(key)
                if type(value) not in (int, float):
                    continue
                exact = re.search(rf"\b(?:{name}\s+{label}s?\s*(?:to|is|=)|{label}\s+{name}\s*(?:is|=))\s*{_NUMBER}", flat, re.I)
                if exact and float(exact[1]) != value:
                    return False
        errors = [fact.values for fact in facts if fact.kind == "error"]
        status = re.search(r"\bHTTP\s+(?:status\s+(?:code\s+)?)?(\d{3})\b", claim, re.I)
        message = re.search(r"\b(?:message|detail)\s+(?:is\s+)?[`'\"]([^`'\"]+)[`'\"]", claim, re.I)
        if errors and (status or message):
            return any((not status or int(status[1]) == error["status"]) and (not message or message[1] == error["message"])
                       for error in errors)
        return True
