# Local LSP diagnostic adapter (independent slice of #5)

The integration in `buttress.integrations.lsp_diagnostics` publishes findings
from a configured project as Language Server Protocol diagnostic notifications.
It is a building block for a future `buttress lsp` command, **not** a complete
language server, editor extension or filesystem watcher.

A host that already owns a local binary JSON-RPC stream can create a dedicated
project and adapter:

```python
from buttress.api import Project
from buttress.integrations.lsp_diagnostics import LspDiagnosticAdapter

# The host supplies its binary LSP output stream, e.g. sys.stdout.buffer.
project = Project.open(".")
adapter = LspDiagnosticAdapter(project, output_stream)
adapter.refresh()  # e.g. on initial load or after a saved document changes
adapter.cancel()   # invalidate a pending refresh after a newer host event
adapter.close()    # clear existing diagnostics on shutdown
```

- A refresh forces the existing Project analysis coordinator to rescan on-disk
  sources and evaluate contracts. Suppressed and baseline-accepted findings
  are excluded, like a default `buttress check` report; finding severities are
  preserved.
- Diagnostics are grouped by canonical local file URI and ordered by range,
  severity, rule and message. The adapter uses LSP's default UTF-16 position
  encoding (zero-based lines/characters); AST byte columns are converted against
  the UTF-8 source text. Findings without an eligible file/line cannot be
  editor diagnostics and remain available through the normal project check.
- Each notification uses byte-accurate `Content-Length` framing, with no terminal
  formatting, networking, telemetry or additional dependencies. Locations
  outside the project's resolved root are not read or sent.
- Every successful refresh replaces each current URI's diagnostic list and
  sends an empty list for previously published URIs no longer present.
  Cancellation invalidates in-flight publication; it cannot interrupt the
  synchronous coordinator itself. Shutdown clears all published URIs and prevents
  further refreshes. Failed analysis or output writes are surfaced to the host;
  they are not interpreted as successful empty analysis.
- The host owns initialization, requests and responses, shutdown/exit and
  the output stream. It must serialize unrelated writes to that stream with
  diagnostic publication. This adapter does not implement unsaved editor buffer
  overlays, watch/debounce or full LSP request routing.
