# workflow_lint

Problems in an automation workflow before it goes live.

An automation that breaks does it quietly: a node renamed while a connection
still points at the old name, a step nobody wired in, an API key typed straight
into a parameter, a network call with no retry and no failure branch. None of it
shows until the run that matters.

This reads a workflow as JSON (nodes and connections, the shape n8n exports) and
reports those problems.

```
$ python3 workflow_lint.py demo-workflow.json
6 node(s), 6 problem(s).
  two nodes are both called 'Send to CRM', so a connection to that name is ambiguous
  a connection starts at 'Ghost node', which is not a node in this workflow
  a connection points at 'Orphan', which is not a node in this workflow
  'Never wired' is not connected to anything, so it never runs
  'Fetch company' calls out over the network with no retry and no failure branch
  'Send to CRM' has a apiKey typed straight into its parameters, not a credential reference
```

A clean workflow comes back as `3 node(s), nothing wrong: ...`.

## What it checks

| Check | Why |
| --- | --- |
| Duplicate names | a connection to that name is ambiguous, and n8n resolves it by name |
| Connections to unknown nodes | the node was renamed or deleted and the wire was left behind |
| Unconnected nodes | the step exists and never runs |
| Secrets in parameters | an `apiKey`, `token`, `secret` or `password` with a value typed in, rather than a credential reference; also catches a live-looking key in any field |
| Network calls with no safety | an HTTP or webhook node with no retry and no `continueOnFail` |

A trigger is never reported as unconnected, and the last node of a flow is not
reported for sending nothing on: both are how a working workflow looks.

## Run it

```
python3 workflow_lint.py workflow.json
python3 workflow_lint.py --selftest
```

Export the workflow from n8n (Download, or the API) and point the tool at the
file. Python 3 standard library only, no dependencies.

## What it is not

It does not run the workflow, so a node that is wired correctly and returns the
wrong thing is invisible to it. It catches the mistakes that are visible in the
shape of the graph.

Built by Deepak Adhikari.
