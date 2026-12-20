# Web GUI

`niyamic-ai gui` serves a browser interface for engineers and reviewers. It lets you upload
operating domains (ODDs), STL specs and evidence reports, run registered policies, and read
reports.

```console
$ pip install -e ".[gui]"
$ niyamic-ai gui --root ./workspace          # http://127.0.0.1:8770/
```

<p align="center"><img src="images/gui-report.png" alt="Niyamic-ai GUI report view: verdict banner, failure-probability bounds, integrity, violation probability by spec, runs" width="760"></p>

## What it does

| Page | |
| --- | --- |
| **Reports** | Every report from runs on this server and every uploaded report, newest first. Shows the verdict, policy, domain, runs, the upper failure-probability bound, and whether the report is signed. |
| **Report** | The verdict and its reasons; failure probability with its confidence bounds; ODD coverage; integrity (digest and signature, re-checked on every view); a chart of violation probability per spec against the target; and each run, failed runs first, with robustness per spec and its scenario parameters. Downloads: the report JSON and JUnit XML. |
| **Upload** | Drag and drop ODDs and specs (YAML or JSON) or reports (JSON). The type is detected from the content. ODDs and specs are validated and stored. Reports are accepted only if their digest matches their contents. |
| **Domains & specs** | Stored ODDs and specs. Open an ODD to see its parameters, validation warnings, and its approval state. |
| **Run** | Queue an evaluation: approved ODD, specs, a policy from `policies.yaml`, backend (`sim2d` or `matlab_mcp`), sampler, runs, seed, and verdict thresholds. The form shows how many failure-free runs the target needs. You can also build a MATLAB environment from a cell constants file. |
| **Jobs** | Queued, running and finished evaluations with progress. Click a finished job to open its report. |

The workspace is the same as the [MCP server's](mcp-server.md) (`policies.yaml` and
`.niyamic-ai/`). The GUI and AI agents can share one: an ODD an agent drafted can be approved and
run here, and a report from either shows in both.

## Documents

The **Documents** page is a library of reference material: manuals, surveys,
specifications, datasheets and drawings.

- **Upload single files or whole folders.** Use *Upload folder* to pick one, or drag a
  folder onto the page. The folder structure is kept, and files go into the folder you are
  viewing. Uploads run three at a time with progress. A file uploaded to an existing path
  replaces it.
- **Every kind of PDF.** Each PDF is inspected in a separate, time- and memory-limited
  process, and labelled:

  | Label | Meaning |
  | --- | --- |
  | Text PDF | Has a text layer; its text is indexed for search |
  | Scanned — no text layer | Image-only (scanned) or blank; viewable, but not searchable without OCR |
  | Password protected | Needs a password to open; stored and downloadable, not previewed or indexed |
  | owner-locked | Has an owner password only, so it opens normally; indexed |
  | form fields | Has fillable AcroForm fields |
  | contains JavaScript (not run) | Has script actions. Niyamic-ai never runs them, and the browser's PDF viewer gives them no access to the page |
  | Damaged / unreadable | Corrupt or truncated; stored so you can download it, but not previewed |

  A file named `.pdf` that is not a PDF is refused. PDF 1.x and 2.0 files with any number of
  pages are handled; text is indexed from up to 2,000 pages per file.
- **Other files.** Text (`.txt`, `.md`, `.csv`, `.json`, `.yaml`, `.xml`, `.log`) is
  previewed and searchable. PNG, JPEG, GIF and WebP images are previewed. Office (`.docx`,
  `.xlsx`, `.pptx` and older or ODF formats), TIFF and CAD files (`.dwg`, `.dxf`, `.step`,
  `.iges`, `.stl`) are stored for download. Executables, scripts, HTML and SVG are refused.
- **Search** covers PDF and text contents, file names, folder names and PDF titles. It
  shows highlighted matches.
- **Limits.** Up to 512 MB per file and 50 GB per library; 32 folder levels.

Files live in `.niyamic-ai/docs/files/` in the workspace, with their folder structure. The index
is `.niyamic-ai/docs/index.sqlite`. Back both up with the rest of `.niyamic-ai/`.

How documents are kept safe:
- **Paths are rebuilt from validated parts.** `..`, absolute paths, drive letters, hidden
  names, control characters and reserved names are refused. Paths are checked again to stay
  inside the library.
- **Previews use short-lived signed links.** A link is valid for 5 minutes, works for one
  file, and is signed with a key that changes on every server restart. The page's access
  token is never put in a URL.
- **Text and images are served sandboxed.** Their preview responses carry a `sandbox`
  Content-Security-Policy.
- **Downloads are attachments.** They are always served as `application/octet-stream`, with
  the same sandbox policy.

## The same rules as everywhere else

- **Verdicts come from reports.** The GUI displays the verdict Niyamic-ai computed. It never
  computes or edits one.
- **Only registered policies run.** The policy list comes from `policies.yaml`, written by a
  human. Uploads cannot add code.
- **Approval stays with a reviewer.** An ODD runs only after approval. A reviewer runs
  `niyamic-ai approve ODD_ID` (needs `NIYAMIC_AI_APPROVAL_KEY`) and pastes the printed token into the
  ODD's page.
- **Reports are evidence.** A tampered report (any change after it was sealed) is rejected on
  upload. A signed report's signature is checked when `NIYAMIC_AI_SIGNING_KEY` is set on the
  server.

## Access and security

- **Binding.** By default the GUI binds to `127.0.0.1` and needs no token. To serve it to
  others, set the `NIYAMIC_AI_GUI_TOKEN` secret (at least 32 characters). It then refuses to start
  on a non-loopback address without one, and the browser asks for the token once per session.
  Serve it over HTTPS (a reverse proxy) and pass `--allowed-host` with the proxy's host name.
- **Browser hardening.** The page loads only its own files. A strict Content-Security-Policy
  allows no third-party scripts, no inline script and no framing. Everything shown from
  uploads and reports is rendered as text, never as HTML. Other headers: `nosniff`,
  `no-referrer`, `no-store`.
- **Uploads are data.** YAML is read with `safe_load` and JSON as JSON. Uploads are
  size-limited: 2 MB for ODDs, specs and cell files; 64 MB for reports. Ids and digests are
  validated, so a path cannot reach the file system.
- **Host check.** The Host header is checked against the allowed hosts, which guards against
  DNS rebinding.

| Option | Default | |
| --- | --- | --- |
| `--root` | `.` | Workspace directory |
| `--policies` | `ROOT/policies.yaml` | Policy allowlist |
| `--host` | `127.0.0.1` | Bind address; anything else needs `NIYAMIC_AI_GUI_TOKEN` |
| `--port` | 8770 | |
| `--allowed-host` | | Extra Host header to accept (repeatable) |
| `--max-concurrent` | 1 | Evaluation jobs at once |

## Testing

`tests/gui/test_gui_api.py` covers the API:
- security headers and the host check;
- token auth;
- upload validation and rejection of non-data YAML;
- approval, runs, report view and downloads;
- tampered-report rejection;
- id validation.

The page itself was checked in Chromium:
- the whole flow, from upload through approval and runs to the report view;
- light and dark themes, and phone width;
- zero console errors with the Content-Security-Policy enforced.
