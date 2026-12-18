# anny

A fully local tool that scans text, Office documents and source code for
anything that looks like confidential data - personal data, client and
project names, internal hostnames, credentials, IDs, intellectual property -
notifies you about what it found, and produces a cleaned, anonymized version
safe to paste into a third-party AI tool (ChatGPT, Gemini, etc.) without
leaking company or personal information.

**Nothing in this pipeline calls out to the internet.** Detection runs with
[Microsoft Presidio](https://github.com/microsoft/presidio) (MIT) and spaCy
(MIT), and the optional contextual review pass runs against a model served
locally by [llama.cpp](https://github.com/ggml-org/llama.cpp) (MIT) - never
a cloud API.

## How it works

1. **Deterministic detection** - Presidio + spaCy NER + custom
   regex/deny-list recognizers catch emails, IPs, tokens, internal
   hostnames, ID numbers, and any client/project name you've listed.
2. **Optional LLM review** (`--llm` flag) - a local model (served via
   `llama-server`, llama.cpp's OpenAI-compatible HTTP server on
   `127.0.0.1`) catches sensitive mentions written in prose that regex
   rules miss.
3. **Output** - a `*.anonymized.*` file with every sensitive fragment
   replaced by a marker like `<CLIENT_1>`, plus a `*.local-map.json` file
   that maps each marker back to its real value. The map **never leaves
   your machine** and is excluded from git by `.gitignore`.

Detection is never perfect. Treat this as a strong first pass, not a
substitute for reviewing the anonymized output yourself before sending it
anywhere - especially client names, project names and intellectual property,
which rely on the deny-lists you maintain in `lists/`.

## Requirements

- macOS (Apple Silicon recommended: M1 or newer)
- [Homebrew](https://brew.sh)
- 16 GB RAM minimum (7B models); 32 GB recommended for 14B models
- ~10 GB free disk space for the model and dependencies

## Setup (first time, on each machine)

```zsh
git clone git@github.com:alexpradap/anny.git
cd anny
./scripts/setup.sh
```

`scripts/setup.sh` will:

- Install `llama.cpp` and Python 3.12 via Homebrew (if missing)
- Create a `.venv` virtual environment and install `requirements.txt`
- Download the spaCy English NER model (`en_core_web_lg`)
- Copy `config/config.example.yaml` -> `config/config.yaml`
- Copy `lists/*.example.txt` -> `lists/clients.txt` / `lists/projects.txt`

`config/config.yaml` and `lists/*.txt` (the real ones, without
`.example`) are listed in `.gitignore` and are **never committed** - they're
specific to you and may contain real client/project names.

### Fill in your deny-lists

Edit `lists/clients.txt` and `lists/projects.txt` with the real client
and project names you want always caught, one per line. These files stay
local only.

### Download a model

The default model is **Phi-4-mini-instruct**, built by Microsoft, trained
in the US, and released under the **MIT license** - fully open source,
free for corporate use, no usage-policy strings attached.

```zsh
mkdir -p models
curl -L -o models/microsoft_Phi-4-mini-instruct-Q4_K_M.gguf \
  "https://huggingface.co/bartowski/microsoft_Phi-4-mini-instruct-GGUF/resolve/main/microsoft_Phi-4-mini-instruct-Q4_K_M.gguf"
```

This is a ~2.5 GB 4-bit quantization of a 3.8B-parameter model - it runs
comfortably on 16 GB RAM and needs no GPU. Point `config/config.yaml` ->
`llm.model_path` at wherever you put it (the default already matches the
path above).

#### Other local model options

Phi-4-mini is a good default, but any instruction-tuned GGUF model works.
If you want a different balance of size, quality, or country/company of
origin:

| Model | Trained by | Size options | License | Notes |
|---|---|---|---|---|
| **Phi-4 / Phi-4-mini** (default here) | Microsoft (US) | 3.8B-14B | MIT | Fully open source. Phi-4-mini is the lightest option; the full 14B Phi-4 gives noticeably better contextual review if you have 32 GB+ RAM. |
| **Mistral Small 3.x / Mistral Nemo** | Mistral AI (France, EU) | 7B-24B | Apache 2.0 | EU-trained and fully permissive. A good choice if EU data sovereignty specifically matters for your organization. |
| **IBM Granite 3.x** | IBM (US) | 2B-8B | Apache 2.0 | Built for enterprise use (instruction-following, tool use); IBM publishes GGUF builds directly. |
| Llama 3.x | Meta (US) | 1B-70B | Meta community license | US-trained and widely supported, but **not** OSI-approved open source - it carries Meta's acceptable-use restrictions and a usage-threshold clause. Not recommended given this project's "fully open source, no strings" requirement. |

To switch models, download the GGUF file of your choice and update
`llm.model_path` (and `llm.context_size` if needed) in `config/config.yaml`.

## Running it

**1. Start the local model server** (leave this running in its own
terminal, or set it up as a background service - see "Running as a
background service" below):

```zsh
scripts/start_llm_server.sh
```

Verify it's bound to localhost only and not exposed on the network:

```zsh
lsof -iTCP:8080 -sTCP:LISTEN   # should show 127.0.0.1, never *:8080
```

**2. From the terminal (zsh):**

```zsh
source .venv/bin/activate
python src/anonymize.py path/to/file.docx            # rules only
python src/anonymize.py --llm path/to/file.docx       # + contextual LLM review
```

Add a shortcut to `~/.zshrc` so you can call it from anywhere:

```zsh
anny() { /path/to/anny/.venv/bin/python /path/to/anny/src/anonymize.py "$@"; }
```

then `source ~/.zshrc` and run `anny --llm report.docx`.

**3. From the Finder (right-click -> Quick Action):**

1. Open **Automator** -> *New Document* -> **Quick Action**.
2. Set "Workflow receives": **files or folders** in **Finder**.
3. Add a **Run Shell Script** action, "Pass input": **as arguments**:
   ```zsh
   /path/to/anny/.venv/bin/python /path/to/anny/src/anonymize.py --llm "$@"
   ```
4. Save it as "Anonymize with anny". It now appears under Finder's
   right-click -> Quick Actions menu.

If macOS blocks file access, grant **Full Disk Access** to Automator /
Terminal under **System Settings -> Privacy & Security**.

### Accepted inputs

Plain text, Markdown, JSON, source code (.cs, .java, .js, .ts, .py, ...),
and Office documents (`.docx`, `.xlsx`, `.pptx`, `.pdf`), which are
converted to Markdown first via [markitdown](https://github.com/microsoft/markitdown).

### Running as a background service

To avoid starting the model server by hand every time, wrap
`scripts/start_llm_server.sh` in a `launchd` user agent (`~/Library/LaunchAgents`)
set to `RunAtLoad`. This is optional and left to personal preference.

## Checking nothing leaves the machine

- Install [LuLu](https://objective-see.org/products/lulu.html) (`brew
  install --cask lulu`), a free, open-source (GPL-3.0) firewall, and
  confirm Python and `llama-server` make no outbound connections once the
  model is downloaded.
- After the initial setup, you can disconnect from the network entirely
  and confirm `anonymize.py --llm` still works.

## Scanning source code for secrets

For repositories (`.cs`, `.java`, `.js`, `.json`, config files, etc.),
pair this tool with [gitleaks](https://github.com/gitleaks/gitleaks) (MIT),
which is purpose-built for finding hardcoded credentials in code:

```zsh
brew install gitleaks
gitleaks dir ./my-project --report-format json --report-path reports/secrets.json
```

## Prompt templates for the third-party AI tool

Once you have an `*.anonymized.*` file, prepend something like this when
pasting it into ChatGPT, Gemini, or any other external tool:

```text
I am sending you a document that has already been anonymized. Markers in
the form <TYPE_n> (for example <CLIENT_1>, <INTERNAL_HOST_2>, <SECRET_1>)
intentionally replace confidential data. Do not try to guess their real
values, do not ask for them, and keep the markers exactly as they are in
your response.

Task: [describe what you need: summarize, review code, draft, etc.]
Output format: [Markdown / bullet list / code / JSON]
If you lack information, state which marker or role is missing.

--- DOCUMENT ---
[paste the .anonymized content here]
```

When the response comes back, replace the markers with their real values
yourself, locally, using `*.local-map.json`. Delete that file (or store it
on an encrypted volume) once you no longer need it.

## Project layout

```
anny/
├── config/
│   ├── config.example.yaml   # committed template
│   └── config.yaml           # gitignored, machine-specific
├── lists/
│   ├── clients.example.txt   # committed template
│   ├── projects.example.txt  # committed template
│   ├── clients.txt           # gitignored, your real client names
│   └── projects.txt          # gitignored, your real project names
├── models/                   # gitignored, GGUF model files you download
├── reports/                  # gitignored, gitleaks / run output
├── scripts/
│   ├── setup.sh              # one-time environment setup
│   └── start_llm_server.sh   # launches llama-server from config.yaml
├── src/
│   └── anonymize.py          # main CLI
└── requirements.txt
```

## Licenses of components used

| Component | Role | License |
|---|---|---|
| llama.cpp | Local LLM inference server | MIT |
| Presidio (analyzer) | PII/pattern detection | MIT |
| spaCy + `en_core_web_lg` | NLP / NER | MIT |
| markitdown | Office/PDF -> Markdown | MIT |
| gitleaks | Secrets in source code | MIT |
| Phi-4-mini (model weights) | Local LLM used for review | MIT |
| LuLu (optional) | Outbound-connection firewall | GPL-3.0 |

Everything required to run this tool is open source and free to use in a
corporate environment. Verify current licenses against each project's own
repository before relying on this table, since terms can change over time.

## Limitations

- No detection is perfect. Keep a human in the loop, especially for client
  names and intellectual property described in prose.
- False negatives are the main risk: keep `lists/clients.txt` and
  `lists/projects.txt` up to date - they are the most reliable layer.
- The LLM review pass is probabilistic. Use it as a second pass
  (`--llm`), never as the sole safeguard.
- Office files are read via `markitdown` and output as Markdown. Returning
  a `.docx`/`.xlsx` with the original formatting intact would require
  additional work (e.g. with `python-docx` / `openpyxl`) not included here.
- Confirm this workflow satisfies your organization's information security
  policy before using it with real confidential data.
