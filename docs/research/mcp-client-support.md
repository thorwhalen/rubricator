# Which MCP features the target clients support (prompts, resources, elicitation)

Open question 7 of the research ledger, [#36](https://github.com/thorwhalen/rubricator/issues/36). Read and probed on 2026-12-06; the elicitation hook run on 2026-12-08. **Only Claude Code was observed.** The Claude Desktop and claude.ai rows are what the documentation says and have not been tried against a probe server.

## Result

- Claude Code (2.1.337) declares elicitation in both form and URL modes and does not declare sampling; it speaks protocol revisions 2026-07-28 [1] and 2025-11-25. In `-p` mode it listed prompts and resources and called the tool, and never called `prompts/get` or `resources/read`.
- An ordinary elicitation (form mode, raised by a tool call, not by a task) reaches an `Elicitation` hook under `claude -p` (2.1.339), and the hook's `accept` with content comes back to the server as `action=accept` with that content. So once [#81](https://github.com/thorwhalen/rubricator/issues/81) wires `frame_confirm`'s elicitation path (today it is left to the connector), a scripted test can drive it with a hook standing in for the user. One run: form mode, accept only.
- For `frame_confirm`: elicitation is a real path in interactive Claude Code and in Claude Code cloud sessions (documented). The out-of-band path is the one that works in every client, so it is the one to test as the default ([#81](https://github.com/thorwhalen/rubricator/issues/81)). That it is the *common* case is established only for clients where elicitation is unavailable or unstated.
- The `confirm-frame` prompt and the `frame_confirm` elicitation are independent paths: the first needs a client that shows prompts to the user, the second a client that declares elicitation and can show it, or answer it by a hook.

## Matrix

| Client | Feature | Documented | Observed |
|---|---|---|---|
| Claude Code | prompts | slash command; arguments split on whitespace [2] | `prompts/list` called, `prompts/get` not (the menu cannot be seen in `-p` mode) |
| Claude Code | resources | `@server:uri` mention; plain text under `claude -p` [2] | `resources/list` called and the model could list the resource; `resources/read` not called |
| Claude Code | elicitation | interactive dialog (form, URL); an `Elicitation` hook can answer it [6]; an elicitation raised by an MCP *task* is cancelled under `claude -p` and the Agent SDK [2] | declared `{form, url}`; under `claude -p` an elicitation raised in a tool call went to the `Elicitation` hook (stdin: `mcp_server_name`, `message`, `mode: "form"`, `requested_schema`), and the hook's `{"hookSpecificOutput": {"hookEventName": "Elicitation", "action": "accept", "content": {...}}}` reached the server as `accept` with that content |
| Claude Desktop | prompts | listed as exposed to connectors [3]; how a user invokes one is not stated [4] | not observed |
| Claude Desktop | resources | text and binary resources supported [3]; how a user sees one is not stated [4] | not observed |
| Claude Desktop | elicitation | generally available "in Claude and Claude Code" on some plans, rolling out to others, with no per-surface detail [5]; the Code tab shows an answerable card [2]; plain chat is not described | not observed |
| claude.ai custom connector | prompts, resources | as Desktop [3] | not observed |
| claude.ai custom connector | elicitation | as [5]; Claude Code sessions on claude.ai show a card [2]; chat itself is not described; some unattended surfaces cannot answer a task's question [2] | not observed |

## Not settled

- The Agent SDK (an `Elicitation` hook or its `onElicitation` callback; only `claude -p` was run), and a task-raised elicitation: [2] says the task is cancelled under `claude -p` and the SDK, without running hooks or `onElicitation`.
- A declining or cancelling hook is documented to send `decline` or `cancel` [6] but was not run. With no hook, [6] leaves the request to a dialog, which `-p` lacks: that unattended case (elicitation declared, nobody to answer) is one [#81](https://github.com/thorwhalen/rubricator/issues/81) must handle. URL mode under `-p` is untried too.
- The hosted and Desktop rows. A hosted run needs a connector reachable at a public URL ([#8](https://github.com/thorwhalen/rubricator/issues/8)): expose one prompt, one resource and one tool that elicits, log the declared capabilities, and note how each client shows them.
- The probe saw only inbound messages, so why Claude Code sent a 2026-07-28 `server/discover` before a 2025-11-25 `initialize` is not known.

The probe servers were throwaway and are not kept. The 2026-12-08 one was a single tool on the MCP Python SDK's `FastMCP` that called `ctx.elicit(...)` with a two-field form (`confirmed: bool`, `note: str`) and logged the client's capabilities and the result; it ran under `claude -p --strict-mcp-config --mcp-config ... --settings ...`, with a settings file whose `Elicitation` hook (matcher: the server's name) printed the accept JSON above.

## References

1. [MCP specification, revision 2026-07-28](https://modelcontextprotocol.io/specification/latest)
2. [Claude Code: connect Claude Code to tools via MCP](https://code.claude.com/docs/en/mcp)
3. [Building connectors for Claude](https://claude.com/docs/connectors/building/index)
4. [Claude support: what are connectors](https://support.claude.com/en/articles/11175166-what-are-connectors)
5. [MCP servers can now ship skills, run tasks, and more with Claude](https://claude.com/blog/skills-over-mcp-tasks-and-more), 2026-11-24
6. [Claude Code: hooks reference, Elicitation](https://code.claude.com/docs/en/hooks#elicitation)
