# GigaChat-Cli

The `gigachat_cli` provider uses the community project
[THEChrismoth/GigaChat-Cli](https://github.com/THEChrismoth/GigaChat-Cli).
It supports interactive questions and read-only review through the CAO terminal
and Web UI. Use `/review` to invoke the CLI's repository review mode.

## Install and authenticate

Install a GigaChat-Cli version with `-p --output-format json` and `--model`.
The CLI needs Python 3.13 or later. CAO runs it as a separate process.
The commands below use the tested CLI interface from version 2.6.1.

```bash
uv tool install --python 3.13 --with 'textual==6.2.0' 'gigachat-cli==2.6.1'
gigachat --help
```

The Textual pin matches the [GigaChat-Cli lockfile](https://github.com/THEChrismoth/GigaChat-Cli/blob/acb45e1/uv.lock#L595-L596).
GigaChat-Cli 2.6.1 starts its interactive UI with the `textual-ansi` theme,
which is unavailable in Textual 8.2.8. For an existing installation with that
error, repeat the install command with `--force`. CAO calls the JSON interface,
which bypasses the interactive UI.

From this CAO checkout, install the terminal bridge dependency.

```bash
uv sync --locked --extra gigachat
```

Set `GIGACHAT_API_KEY` in the CAO managed `.env` file (default
`~/.aws/cli-agent-orchestrator/.env`) with an editor. If your installation needs a
custom CA bundle, set `GIGACHAT_CA_BUNDLE_FILE` there as well, using an absolute
path. Variables already present in the GigaChat pane take precedence. The bridge
loads these two values only for the GigaChat child process. The
[GigaChat-Cli README](https://github.com/THEChrismoth/GigaChat-Cli#readme) describes
how to obtain a credential and configure TLS.

## Launch

For the Web UI, build the assets from the checkout with
`npm --prefix web ci` and `npm --prefix web run build`.
Start the server from the checkout with `uv run --extra gigachat cao-server`.
Then, from the checkout in a second terminal, launch the profile in a repo of
your choice.

```bash
uv run --extra gigachat cao launch --agents gigachat-review --provider gigachat_cli \
  --working-directory /path/to/repo
```

In the terminal or Web UI, ask a question or enter
`/review Check the latest commit for regressions and missing tests.` Use
`/exit` to close the bridge. You can also launch a single request with
`--headless` followed by the prompt. Set `model: GigaChat-2-Max` in your
agent profile or supply a model through the session API. With no
model selected, the standalone CLI picks its configured default.

`Processing` starts with each prompt. `Completed` requires a successful
non-empty JSON result for that turn. A failed or timed-out request appears as
`Error` with a diagnostic in the terminal. Retry a request from the open
terminal after addressing the error.

The headless CLI exposes read-only review and replies. The provider has no
MCP transport, autonomous editing, or effort setting. The bridge passes a
bounded amount of recent chat as context while the pane is alive. Closing the
pane ends that conversation.
