#!/usr/bin/env python3
"""anny: detects and masks sensitive data, fully local.

Pipeline:
  1. Presidio + spaCy NER + custom pattern/deny-list recognizers (always on,
     deterministic, no network).
  2. Optional contextual review by a local LLM served over llama.cpp's
     OpenAI-compatible API (--llm flag). Nothing ever leaves this machine:
     both the Presidio pass and the LLM pass run against localhost only.

Usage:
  anonymize.py file1 [file2 ...]      # writes *.anonymized.* and *.local-map.json
  anonymize.py --llm file             # adds contextual review via local llama-server
  cat text.txt | anonymize.py -       # stdin in, stdout out
  anonymize.py -c path/to/config.yaml file    # use a config file elsewhere

Setup:
  See README.md. In short: copy config/config.example.yaml to
  config/config.yaml, copy lists/*.example.txt to lists/*.txt (and fill
  them with your real client/project names), then run scripts/setup.sh.
"""
import argparse
import json
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

import yaml
from presidio_analyzer import AnalyzerEngine, Pattern, PatternRecognizer
from presidio_analyzer.nlp_engine import NlpEngineProvider

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = REPO_ROOT / "config" / "config.yaml"
OFFICE_EXTENSIONS = {".docx", ".xlsx", ".pptx", ".pdf"}


def load_config(path: Path) -> dict:
    if not path.exists():
        example = path.with_name(path.stem + ".example" + path.suffix)
        hint = f" A template exists at {example}; copy it to {path}." if example.exists() else ""
        raise SystemExit(f"error: config file not found: {path}.{hint}")
    with path.open(encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def read_list(lists_dir: Path, name: str) -> list[str]:
    p = lists_dir / name
    if not p.exists():
        return []
    return [
        line.strip()
        for line in p.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    ]


def build_analyzer(cfg: dict) -> AnalyzerEngine:
    nlp_cfg = cfg.get("nlp", {})
    language = nlp_cfg.get("language", "en")
    spacy_model = nlp_cfg.get("spacy_model", "en_core_web_lg")

    provider = NlpEngineProvider(
        nlp_configuration={
            "nlp_engine_name": "spacy",
            "models": [{"lang_code": language, "model_name": spacy_model}],
        }
    )
    analyzer = AnalyzerEngine(nlp_engine=provider.create_engine(), supported_languages=[language])
    registry = analyzer.registry

    lists_dir = REPO_ROOT / cfg.get("detection", {}).get("lists_dir", "lists")

    clients = read_list(lists_dir, "clients.txt")
    if clients:
        registry.add_recognizer(
            PatternRecognizer(supported_entity="CLIENT", deny_list=clients, supported_language=language)
        )
    projects = read_list(lists_dir, "projects.txt")
    if projects:
        registry.add_recognizer(
            PatternRecognizer(supported_entity="PROJECT", deny_list=projects, supported_language=language)
        )

    # Corporate patterns. Adjust these to your own environment / naming
    # conventions - they are intentionally generic.
    registry.add_recognizer(
        PatternRecognizer(
            supported_entity="INTERNAL_HOST",
            patterns=[
                Pattern("internal domain", r"\b[\w-]+\.(?:corp|local|int|intranet)\b", 0.6),
                Pattern("hostname", r"\b(?:srv|svr|db|app|vm)[-\w]*\d+\b", 0.5),
            ],
            supported_language=language,
        )
    )
    registry.add_recognizer(
        PatternRecognizer(
            supported_entity="SECRET",
            patterns=[
                Pattern("token", r"\b(?:sk|pk|ghp|xox[bp])[-_][A-Za-z0-9_\-]{16,}\b", 0.9),
                Pattern(
                    "credential",
                    r"(?i)(?:password|passwd|pwd|secret|token|api[_-]?key|connection[_-]?string)\s*[:=]\s*\S+",
                    0.8,
                ),
            ],
            supported_language=language,
        )
    )
    registry.add_recognizer(
        PatternRecognizer(
            supported_entity="ID_NUMBER",
            patterns=[
                Pattern(
                    "business/personal id",
                    r"(?i)\b(?:national id|tax id|ein|employee id|customer id|account (?:no|number)|id no)\.?\s*[:#]?\s*[\w.\-]{5,20}",
                    0.7,
                ),
            ],
            supported_language=language,
        )
    )
    return analyzer


def chunks(text: str, size: int = 8000):
    return [text[i : i + size] for i in range(0, len(text), size)]


def review_with_llm(text: str, cfg: dict) -> list[dict]:
    """Ask the local llama-server for sensitive fragments the rules missed."""
    llm_cfg = cfg.get("llm", {})
    url = llm_cfg.get("url", "http://127.0.0.1:8080/v1/chat/completions")
    findings: list[dict] = []
    for part in chunks(text):
        prompt = (
            "You are a confidentiality reviewer. From the text below, list ONLY sensitive "
            "fragments: person names, client names, project names, internal products, "
            "locations, credentials, or intellectual property. Reply with exact JSON: "
            '{"findings":[{"value":"literal fragment","type":"CONFIDENTIAL"}]}\n\n'
            "TEXT:\n" + part
        )
        body = json.dumps(
            {
                "model": "local",
                "messages": [{"role": "user", "content": prompt}],
                "response_format": {"type": "json_object"},
            }
        ).encode()
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                resp = json.loads(r.read())
                out = json.loads(resp["choices"][0]["message"]["content"])
        except urllib.error.URLError as exc:
            raise SystemExit(
                f"error: could not reach the local LLM server at {url}.\n"
                f"  Is it running? Start it with: scripts/start_llm_server.sh\n"
                f"  ({exc})"
            ) from exc
        findings += out.get("findings", [])
    return findings


def anonymize(text: str, analyzer: AnalyzerEngine, cfg: dict, use_llm: bool = False):
    language = cfg.get("nlp", {}).get("language", "en")
    threshold = cfg.get("detection", {}).get("score_threshold", 0.5)
    results = analyzer.analyze(text=text, language=language, score_threshold=threshold)

    # Resolve overlaps: higher score wins; on a tie, the longer match wins.
    accepted = []
    for r in sorted(results, key=lambda r: (r.score, r.end - r.start), reverse=True):
        if not any(r.start < a.end and a.start < r.end for a in accepted):
            accepted.append(r)

    mapping: dict[tuple[str, str], str] = {}
    counters: dict[str, int] = {}
    entries = []
    for r in sorted(accepted, key=lambda r: r.start):
        value = text[r.start : r.end]
        key = (r.entity_type, value)
        if key not in mapping:
            counters[r.entity_type] = counters.get(r.entity_type, 0) + 1
            mapping[key] = f"<{r.entity_type}_{counters[r.entity_type]}>"
        entries.append((r.start, r.end, mapping[key]))

    out = text
    for s, e, marker in sorted(entries, reverse=True):
        out = out[:s] + marker + out[e:]

    if use_llm:
        for f in review_with_llm(text, cfg):
            value = (f.get("value") or "").strip()
            if not value or value not in out:
                continue
            kind = f.get("type", "CONFIDENTIAL")
            key = (kind, value)
            if key not in mapping:
                counters[kind] = counters.get(kind, 0) + 1
                mapping[key] = f"<{kind}_{counters[kind]}>"
            out = out.replace(value, mapping[key])

    findings = [{"type": t, "value": v, "marker": m} for (t, v), m in mapping.items()]
    return out, findings


def read_input(path: Path) -> str:
    if path.suffix.lower() in OFFICE_EXTENSIONS:
        result = subprocess.run(["markitdown", str(path)], capture_output=True, text=True, check=True)
        return result.stdout
    return path.read_text(encoding="utf-8", errors="replace")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("files", nargs="+", help="Files to process, or '-' for stdin/stdout")
    parser.add_argument("--llm", action="store_true", help="Add a contextual review pass via the local LLM server")
    parser.add_argument(
        "-c", "--config", type=Path, default=DEFAULT_CONFIG, help="Path to config.yaml (default: config/config.yaml)"
    )
    args = parser.parse_args()

    cfg = load_config(args.config)
    analyzer = build_analyzer(cfg)

    for arg in args.files:
        if arg == "-":
            clean, findings = anonymize(sys.stdin.read(), analyzer, cfg, args.llm)
            print(clean)
            print(
                "\n".join(f"[{f['type']}] {f['value']} -> {f['marker']}" for f in findings),
                file=sys.stderr,
            )
            continue

        path = Path(arg).expanduser().resolve()
        clean, findings = anonymize(read_input(path), analyzer, cfg, args.llm)

        ext = ".md" if path.suffix.lower() in OFFICE_EXTENSIONS else path.suffix
        out_file = path.with_name(f"{path.stem}.anonymized{ext}")
        map_file = path.with_name(f"{path.stem}.local-map.json")
        out_file.write_text(clean, encoding="utf-8")
        map_file.write_text(json.dumps(findings, ensure_ascii=False, indent=2), encoding="utf-8")

        print(f"\n\u2714 {path.name}: {len(findings)} sensitive items detected")
        for f in findings:
            print(f"   - [{f['type']}] {f['value']} \u2192 {f['marker']}")
        print(f"   Output for third parties: {out_file}")
        print(f"   LOCAL mapping (DO NOT SHARE): {map_file}")


if __name__ == "__main__":
    main()
