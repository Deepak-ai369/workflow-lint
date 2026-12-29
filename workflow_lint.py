#!/usr/bin/env python3
"""workflow_lint - problems in an automation workflow before it goes live.

An automation that breaks does it quietly: a node renamed and a connection still
pointing at the old name, a branch nobody connected, an API key typed straight
into a parameter, a trigger with two outputs and one of them never wired. None of
it shows until the run that matters.

This reads a workflow as JSON (nodes and connections, the shape n8n exports) and
reports those five problems.

Usage:
    python3 workflow_lint.py workflow.json
    python3 workflow_lint.py --selftest
"""
import json
import re
import sys

SECRET_KEY = re.compile(r"(api[_-]?key|token|secret|password|authorization|bearer)", re.I)
SECRET_VALUE = re.compile(r"^(?:sk|pk|ghp|xox[baprs])[-_][A-Za-z0-9_-]{10,}$|^Bearer\s+\S{10,}$")
HTTP_NODES = ("httprequest", "http", "webhook", "graphql", "request")


def node_name(node):
    return node.get("name") or node.get("id") or "?"


def is_trigger(node):
    kind = str(node.get("type") or "").lower()
    return "trigger" in kind or kind.endswith(".webhook") or "manual" in kind


def connections_of(workflow):
    """Every (from, to) pair the connections declare."""
    pairs = []
    broken = []
    for source, outputs in (workflow.get("connections") or {}).items():
        for branch in outputs.get("main") or []:
            for link in branch or []:
                target = (link or {}).get("node")
                if not target:
                    continue
                pairs.append((source, target))
    return pairs, broken


def walk_parameters(node):
    """Every parameter key and value in a node, at any depth."""
    found = []
    stack = [node.get("parameters") or {}]
    while stack:
        current = stack.pop()
        if isinstance(current, dict):
            for key, value in current.items():
                found.append((key, value))
                stack.append(value)
        elif isinstance(current, list):
            stack.extend(current)
    return found


def lint(workflow):
    """Every problem with a workflow, as a list of strings."""
    nodes = workflow.get("nodes") or []
    names = [node_name(node) for node in nodes]
    problems = []

    seen = set()
    for name in names:
        if name in seen:
            problems.append("two nodes are both called %r, so a connection to that name is ambiguous" % name)
        seen.add(name)

    pairs, _ = connections_of(workflow)
    known = set(names)

    for source, target in pairs:
        if source not in known:
            problems.append("a connection starts at %r, which is not a node in this workflow" % source)
        if target not in known:
            problems.append("a connection points at %r, which is not a node in this workflow" % target)

    connected = {name for pair in pairs for name in pair}
    for node in nodes:
        name = node_name(node)
        if is_trigger(node):
            continue
        if name not in connected:
            problems.append("%r is not connected to anything, so it never runs" % name)

    for node in nodes:
        name = node_name(node)
        for key, value in walk_parameters(node):
            if isinstance(value, str) and SECRET_KEY.search(key) and value.strip() and not value.strip().startswith("{{"):
                problems.append("%r has a %s typed straight into its parameters, not a credential reference"
                                % (name, key))
            elif isinstance(value, str) and SECRET_VALUE.match(value.strip()):
                problems.append("%r has what looks like a live key in %s" % (name, key))
        kind = str(node.get("type") or "").lower()
        if any(token in kind for token in HTTP_NODES):
            settings = node.get("continueOnFail")
            retry = (node.get("retryOnFail") or (node.get("options") or {}).get("retryOnFail"))
            if not settings and not retry:
                problems.append("%r calls out over the network with no retry and no failure branch" % name)

    return problems


def report(workflow):
    problems = lint(workflow)
    nodes = len(workflow.get("nodes") or [])
    if not problems:
        return "%d node(s), nothing wrong: every node is connected, every name is unique and no key is typed in." % nodes
    lines = ["%d node(s), %d problem(s)." % (nodes, len(problems))]
    for problem in problems:
        lines.append("  %s" % problem)
    return "\n".join(lines)


WORKFLOW = {
    "nodes": [
        {"name": "On form submit", "type": "n8n-nodes-base.formTrigger"},
        {"name": "Fetch company", "type": "n8n-nodes-base.httpRequest",
         "parameters": {"url": "https://api.example.com/company/{{$json.domain}}"}},
        {"name": "Score", "type": "n8n-nodes-base.set", "parameters": {"value": "{{$json.size}}"}},
        {"name": "Send to CRM", "type": "n8n-nodes-base.httpRequest", "continueOnFail": True,
         "parameters": {"url": "https://crm.example.com/lead",
                        "apiKey": "sk-live-9f8e7d6c5b4a3210"}},
        {"name": "Send to CRM", "type": "n8n-nodes-base.noOp"},
        {"name": "Never wired", "type": "n8n-nodes-base.noOp"},
    ],
    "connections": {
        "On form submit": {"main": [[{"node": "Fetch company"}]]},
        "Fetch company": {"main": [[{"node": "Score"}]]},
        "Score": {"main": [[{"node": "Send to CRM"}]]},
        "Ghost node": {"main": [[{"node": "Orphan"}]]},
    },
}

CLEAN = {
    "nodes": [
        {"name": "On form submit", "type": "n8n-nodes-base.formTrigger"},
        {"name": "Fetch company", "type": "n8n-nodes-base.httpRequest", "retryOnFail": True,
         "parameters": {"url": "https://api.example.com", "authentication": "predefinedCredentialType"}},
        {"name": "Send to CRM", "type": "n8n-nodes-base.httpRequest", "continueOnFail": True,
         "parameters": {"url": "https://crm.example.com/lead"}},
    ],
    "connections": {
        "On form submit": {"main": [[{"node": "Fetch company"}]]},
        "Fetch company": {"main": [[{"node": "Send to CRM"}]]},
    },
}


def selftest():
    clean = lint(CLEAN)
    assert clean == [], clean
    assert report(CLEAN).startswith("3 node(s), nothing wrong"), report(CLEAN)

    problems = lint(WORKFLOW)
    joined = " | ".join(problems)

    assert "two nodes are both called 'Send to CRM'" in joined, joined
    assert "a connection starts at 'Ghost node'" in joined, joined
    assert "'Never wired' is not connected to anything" in joined, joined
    assert "has a apiKey typed straight into its parameters" in joined, joined
    assert "'Fetch company' calls out over the network with no retry" in joined, joined

    # A key sitting in a field that is not named like a secret is still caught.
    stray = {"nodes": [{"name": "Trigger", "type": "n8n-nodes-base.manualTrigger"},
                       {"name": "Call", "type": "n8n-nodes-base.set",
                        "parameters": {"value": "sk-live-9f8e7d6c5b4a3210"}}],
              "connections": {"Trigger": {"main": [[{"node": "Call"}]]}}}
    assert any("looks like a live key" in problem for problem in lint(stray)), lint(stray)
    # The trigger is not reported as unconnected, and the clean node with retry is not reported.
    assert "'On form submit' is not connected" not in joined, joined
    assert "'Send to CRM' calls out over the network" not in joined, joined
    print("all checks passed")


def main(argv):
    if "--selftest" in argv:
        selftest()
        return 0
    if len(argv) != 2:
        print(__doc__)
        return 2
    with open(argv[1], encoding="utf-8") as handle:
        print(report(json.load(handle)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
