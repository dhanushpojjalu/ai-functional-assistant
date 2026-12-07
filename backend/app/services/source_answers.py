"""Answer explicit source questions with small, independently validated citations."""
import ast
import re

from app.services import chat_grounding as grounding, source_relationships as relationships


def mode(question):
    if grounding._WORKFLOW.search(question):
        return "workflow"
    if grounding._DEFAULT.search(question):
        return "parameters"
    if (grounding._ERROR.search(question)
            or re.search(r"\breturn\b.*\bif\s+(?:no|missing)\b", question,re.I)
            or re.search(r"\bstatus\b.*\b(?:return|raise|reject|use)\b",question,re.I)):
        return "error"
    if re.search(r"\b(?:business rules?|logic)\b", question, re.I):
        return "rules"
    return None


def _errors(item, facts):
    parts = []
    for fact in facts:
        if fact.kind != "error":
            continue
        data = fact.values
        clauses = " and ".join(grounding._code(guard) for guard in data["guards"])
        suffix = f" in the branch guarded by {clauses}" if clauses else ""
        parts.append((item, fact.start, fact.end,
                      f"**HTTP {data['status']}** with {grounding._code(data['message'])}{suffix}."))
    return parts


def _work_parts(graph, symbols, settings):
    parts = []
    for symbol in symbols:
        item, facts = relationships.facts(graph, symbol)
        if not facts:
            continue
        definitions = [f for f in facts if f.kind == "route"]
        params = [f for f in facts if f.kind == "parameter" and f.values]
        if not definitions and item.end-item.start <= 19 and len(item.content) <= 1000 and symbol not in symbols[:2]:
            parts.append((item,item.start,item.end, f"**{grounding._code(symbol.node.name)}** executes the following indexed implementation.\n\n```python\n{item.content}\n```"))
            continue
        for entry in definitions[:1]:
            description = f"**{entry.values['method']}** {grounding._code(entry.values['path'])} declares {grounding._code(symbol.node.name)}."
            parts.append((item, entry.start, entry.end, description))
        if definitions and params:
            labels = {"default":"default", "ge":"minimum", "gt":"greater than", "le":"maximum", "lt":"less than"}
            text = "; ".join(grounding._code(f.name) + " " + ", ".join(f"{labels[k]} {grounding._code(repr(v))}"
                for k,v in f.values.items()) for f in params[:6])
            parts.append((item, params[0].start, params[min(len(params),6)-1].end, text))
        result = grounding._workflow(item, facts)
        if result:
            answer, refs = result
            paragraphs = answer.split("\n\n")
            by_id = {s.evidence_id: s for s in refs}
            for paragraph in paragraphs[:-1]:
                marker = re.search(r" \[(\d+)\]$", paragraph)
                if marker:
                    s = by_id[int(marker[1])]
                    parts.append((item,s.start_line,s.end_line, f"**{grounding._code(symbol.node.name)}**\n\n" + paragraph[:marker.start()]))
        elif symbol.node.end_lineno - symbol.node.lineno <= 15:
            snippet = item.content
            if len(snippet) < 860:
                parts.append((item,item.start,item.end, f"**{grounding._code(symbol.node.name)}**\n\n```python\n{snippet}\n```"))
        # Keep a short explicit return even if a workflow summary hit its step budget.
        if result:
            last = result[1][-1].end_line
            for node in symbol.node.body:
                if isinstance(node, ast.Return) and node.lineno > last:
                    parts.append((item,node.lineno,node.end_lineno,
                                  f"**{grounding._code(symbol.node.name)}** returns {grounding._code(ast.unparse(node.value))}."))
    total, bounded = 0, []
    for part in parts:
        if total + len(part[3]) > 7200 or len(bounded) >= settings.source_trace_windows:
            break
        bounded.append(part)
        total += len(part[3])
    return bounded


def _rules(graph, question, settings):
    query = relationships.terms(question)
    parts = []
    # Find direct literal rule declarations and actual uses of those declarations.
    declarations = {}
    for path, lines in graph.files.items():
        for index, line in enumerate(lines, 1):
            match = re.match(r"^([A-Z][A-Z0-9_]+)\s*=", line)
            if not match or not relationships.terms(match[1]) & query:
                continue
            item = graph.lines(path, index, index)
            for fact in relationships.chat_facts.extract(item):
                if fact.kind == "constant":
                    declarations[fact.name] = path[:-3].replace("/", ".")
                    parts.append((item,index,index, f"**{grounding._code(fact.name)}** is defined as {grounding._code(fact.values['value'])}."))
    if not parts:
        return None
    uses = []
    for symbol in graph.functions():
        nodes = list(ast.walk(symbol.node))
        references = [n for n in nodes if isinstance(n, ast.Name) and n.id in declarations
                      and graph.aliases[symbol.path].get(n.id) == f"{declarations[n.id]}.{n.id}"]
        if references:
            uses.append((symbol, min(n.lineno for n in references)))
    for sym, line in uses[:5]:
        window = graph.lines(sym.path, max(sym.node.lineno,line-2), min(sym.node.end_lineno,line+2))
        parts.append((window,window.start,window.end,
                      f"**{grounding._code(sym.node.name)}** applies the status set here:\n\n```python\n{window.content}\n```"))
    # Indexed derived fields name the relationship between fractional attendance and elapsed work.
    for symbol in graph.functions():
        item = graph.window(symbol)
        for n in ast.walk(symbol.node):
            if not isinstance(n, ast.Dict):
                continue
            for key, value in zip(n.keys,n.values):
                if isinstance(key, ast.Constant) and key.value == "half_day" and isinstance(value, (ast.Compare,ast.BoolOp)):
                    parts.append((item,value.lineno,value.end_lineno,
                                  f"**{grounding._code(symbol.node.name)}** sets {grounding._code(key.value)} using {grounding._code(ast.unparse(value))}."))
                    for candidate in symbol.node.body:
                        if isinstance(candidate, ast.Assign) and isinstance(candidate.value, (ast.Call,ast.IfExp)):
                            names = {x.id for x in ast.walk(value) if isinstance(x, ast.Name)}
                            if any(isinstance(t,ast.Name) and t.id in names for t in candidate.targets):
                                parts.append((item,candidate.lineno,candidate.end_lineno,
                                              "The metric is assigned by " + grounding._code(ast.unparse(candidate)) + "."))
                                for call,target in graph.calls(symbol):
                                    if target and candidate.lineno<=call.lineno<=candidate.end_lineno:
                                        callee = graph.window(target)
                                        if callee.end-callee.start<=14 and len(callee.content)<=900:
                                            parts.append((callee,callee.start,callee.end,
                                                f"**{grounding._code(target.node.name)}** computes the input metric here:\n\n```python\n{callee.content}\n```"))
    for symbol in graph.functions():
        if not any(s==symbol for s,_ in uses):
            continue
        for node in ast.walk(symbol.node):
            if isinstance(node, ast.Dict):
                pair = next(((k,v) for k,v in zip(node.keys,node.values) if isinstance(k,ast.Constant)
                            and k.value=="$sum" and "half_day" in ast.unparse(v)),None)
                if pair:
                    k,v = pair
                    if v.end_lineno-k.lineno > 12:
                        continue
                    item = graph.lines(symbol.path,k.lineno,v.end_lineno)
                    if len(item.content)>900:
                        continue
                    parts.append((item,item.start,item.end,
                        f"**{grounding._code(symbol.node.name)}** uses this sum expression for half-day records:\n\n```python\n{item.content}\n```"))
                    break
    return grounding._pack(parts[:settings.source_trace_windows],
                           note="The cited rules are explicit. The complete aggregation and reporting behavior requires the linked implementations.")


def answer(graph, question, settings, kind):
    if kind == "rules":
        return _rules(graph, question, settings)
    subject = (re.split(r"\b(?:return|raise)\b.*?\b(?:if|when)\b",question,maxsplit=1,flags=re.I)[0]
               if kind=="error" else question)
    roots = relationships.roots(graph, subject)
    route_request = grounding._ROUTE.search(question)
    if route_request:
        method,path = route_request.groups()
        roots = [s for s in graph.functions() if any(f.kind=="route" and f.values["method"]==method.upper()
                 and f.values["path"]==path for f in relationships.facts(graph,s)[1])]
    if kind == "parameters":
        sections = []
        for symbol in roots or graph.functions():
            item, facts = relationships.facts(graph, symbol)
            route = next((f for f in facts if f.kind=="route"), None)
            if route_request and route is None:
                continue
            only_pagination = not roots and re.search(r"\b(?:pagination|paging)\b",question,re.I)
            if not roots and (not only_pagination or route is None):
                continue
            if only_pagination:
                params = [f for f in facts if f.kind=="parameter" and f.name in {"page","page_size","per_page","offset","limit","cursor"}
                          and "default" in f.values]
                if not params:
                    continue
                detail = ", ".join(
                    f"{grounding._code(f.name)} defaults to {grounding._code(repr(f.values['default']))}" +
                    (f" with a maximum of {grounding._code(f.values['le'])}" if "le" in f.values else "") for f in params)
                text = f"**{route.values['method']}** {grounding._code(route.values['path'])} declares {detail}."
                sections.append((item,route.start,params[-1].end,text))
                continue
            answer = grounding._parameters(question,item,facts,route)
            if answer:
                _, refs = answer
                for paragraph, src in zip(answer[0].split("\n\n"),refs):
                    sections.append((item,src.start_line,src.end_line,paragraph.rsplit(" [",1)[0]))
        return grounding._pack(sections[:settings.source_trace_windows],
            note="Defaults are shown for the matching routes. Specify the endpoint if a particular route is intended." if len(sections)>1 and not roots else "")
    if kind == "error":
        implementations = [(s,*relationships.facts(graph,s)) for s in roots]
        implementations = [(s,i,f) for s,i,f in implementations if any(x.kind=="error" for x in f)]
        if len(implementations)==1:
            _, item, facts = implementations[0]
            if len(_errors(item,facts))>1 and re.search(r"\b(?:validation fails|validation errors?|error handling)\b",question,re.I):
                return grounding._pack(_errors(item,facts)[:settings.source_trace_windows])
            if result := grounding._error(question,item,facts):
                return result
        if not roots and "duplicate" in relationships.terms(question):
            matching=[]
            for s in graph.functions():
                i, fs = relationships.facts(graph,s)
                if not (relationships.terms(s.node.name) & relationships.terms(question)):
                    continue
                for f in fs:
                    if f.kind=="error" and any("duplicate" in v.lower() for v in f.values["guards"]):
                        if relationships.terms(f.values["message"]) & relationships.terms(question):
                            matching.extend(_errors(i,[f]))
            if len(matching)==1:
                return grounding._pack(matching)
        return None
    if kind == "workflow" and roots:
        routed = [s for s in roots if any(f.kind=="route" for f in relationships.facts(graph,s)[1])]
        starts = routed or roots
        if len(starts)==1:
            related = graph.trace(starts,settings)
            return grounding._pack(_work_parts(graph,related,settings),
                note="These steps follow statically resolved calls. External services, runtime bindings and behavior beyond the cited windows remain unverified.")
    return None
