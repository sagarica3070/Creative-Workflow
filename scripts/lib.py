"""Shared helpers for the creative workflow scripts. Standard library only.

Every script reads thresholds from settings.json and the active project file;
nothing numeric is hardcoded here.
"""
import csv
import json
import os
import re
import sys
from datetime import date, datetime
from pathlib import Path

if sys.version_info < (3, 10):
    sys.exit(f"This workflow needs Python 3.10 or newer; this is {sys.version.split()[0]}. "
             "Install a newer Python and run the command again (python or python3).")

# Windows consoles default to a legacy code page; print customer text (₹, emoji, curly quotes) safely.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

ROOT = Path(__file__).resolve().parent.parent
# Sources: Q quote, T fact, C competitor ad, S source plan. Workflow records may also be cited by their own ID
# (AC claim, PR proof, LP landing page section, I insight, CN concept, V ad version, B brief); precheck
# requires each cited record to exist and, for content records, to be about the line.
TAG_RE = re.compile(r"\[(Q\d{3,}|T\d{2,}|C\d{3,}|S\d{2,}|AC\d{2,}|PR\d{2,}|LP\d{2,}|I\d{2,}|CN\d{2,}|V\d{3,}|B\d{3,}|SC\d{2,}|ASSUMPTION)\]")

# Which state files each step writes. Upstream of step N = outputs of steps < N.
STEP_OUTPUTS = {
    0: ["truth_sheet", "allowed_claims", "proof_inventory", "landing_page_snapshot"],
    1: ["source_plan", "quotes", "competitors"],
    2: ["insights"],
    3: ["concepts"],
    4: ["ad_variants"],
    5: ["briefs", "scripts"],
}


class WorkflowError(Exception):
    """Raised when a fail-fast check stops the workflow."""


def fail(msg, code=1):
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(code)


# ---------- config ----------

def load_json(path):
    path = Path(path)
    if not path.exists():
        raise WorkflowError(f"missing file: {path}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise WorkflowError(f"invalid JSON in {path}: {e}") from e


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def load_settings(root=ROOT):
    return load_json(Path(root) / "settings.json")


def active_project_name(root=ROOT, name=None):
    """--project wins, then the CREATIVE_PROJECT env var, then the only project folder."""
    name = name or os.environ.get("CREATIVE_PROJECT")
    if name:
        if not (Path(root) / "projects" / name / "project.json").exists():
            raise WorkflowError(f"no projects/{name}/project.json")
        return name
    projects = sorted(p.name for p in (Path(root) / "projects").iterdir()
                      if (p / "project.json").exists())
    if len(projects) != 1:
        raise WorkflowError(f"pass --project; found {len(projects)} projects: {projects}")
    return projects[0]


def load_config(root=ROOT, project=None):
    """settings.json merged with projects/<name>/project.json (project wins)."""
    settings = load_settings(root)
    name = active_project_name(root, project)
    proj = load_json(Path(root) / "projects" / name / "project.json")
    cfg = dict(settings)
    cfg.update(proj)
    cfg["_project_name"] = name
    cfg["_state_dir"] = Path(root) / "state" / name
    cfg["_raw_dir"] = Path(root) / "raw" / name
    return cfg


CATEGORY_REQUIRED = ("name", "ads_keep_pattern", "product_type_terms", "competitor_price_band")


def category(cfg):
    """The product category's own words, from project.json "category" (never from settings.json):
    name, ads_keep_pattern (regex: an ad is about this category), ads_other_products_pattern (optional
    regex: other products an ad may also sell), product_type_terms (products a quote may name),
    competitor_price_band ([low, high] in the project's currency: which competitors count as comparable)."""
    c = cfg.get("category") or {}
    missing = [f for f in CATEGORY_REQUIRED if not c.get(f)]
    if missing:
        raise WorkflowError(f"projects/{cfg.get('_project_name', '<project>')}/project.json needs category."
                            f"{missing[0]} (set at /creative-run start; see SKILL.md)")
    band = c["competitor_price_band"]
    if not (isinstance(band, list) and len(band) == 2 and all(isinstance(x, (int, float)) for x in band)
            and 0 <= band[0] < band[1]):
        raise WorkflowError(f"projects/{cfg.get('_project_name', '<project>')}/project.json category."
                            f"competitor_price_band must be [low, high] in {cfg.get('currency', 'the project currency')}")
    return c


def related(row):
    """An ads_candidates.csv row is about the category (column category_related; older files: blush_related)."""
    return str(row.get("category_related", row.get("blush_related"))) == "True"


def project_dirs(project=None, root=ROOT):
    """(name, state/<name>, raw/<name>) for the active project."""
    name = active_project_name(root, project)
    return name, Path(root) / "state" / name, Path(root) / "raw" / name


def brand_code(cfg):
    if cfg.get("brand_code"):
        return cfg["brand_code"].upper()
    words = re.findall(r"[A-Za-z0-9]+", cfg.get("brand", ""))
    if not words:
        raise WorkflowError("project.json needs brand or brand_code")
    return "".join(w[0] for w in words).upper()


# ---------- schema validation (subset of JSON Schema 2020-12) ----------

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _type_ok(value, t):
    types = t if isinstance(t, list) else [t]
    for one in types:
        if one == "string" and isinstance(value, str):
            return True
        if one == "integer" and isinstance(value, int) and not isinstance(value, bool):
            return True
        if one == "number" and isinstance(value, (int, float)) and not isinstance(value, bool):
            return True
        if one == "boolean" and isinstance(value, bool):
            return True
        if one == "array" and isinstance(value, list):
            return True
        if one == "object" and isinstance(value, dict):
            return True
        if one == "null" and value is None:
            return True
    return False


def validate(value, schema, path="$", root=None):
    """Return a list of error strings (empty = valid). Supports local "#/$defs/..." refs."""
    root = root if root is not None else schema
    if "$ref" in schema:
        node = root
        for part in schema["$ref"].lstrip("#/").split("/"):
            node = node[part]
        schema = node
    errs = []
    if "type" in schema and not _type_ok(value, schema["type"]):
        return [f"{path}: expected {schema['type']}, got {type(value).__name__}"]
    if "enum" in schema and value not in schema["enum"]:
        errs.append(f"{path}: {value!r} not in {schema['enum']}")
    if isinstance(value, str):
        if "minLength" in schema and len(value) < schema["minLength"]:
            errs.append(f"{path}: empty string")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            errs.append(f"{path}: {value!r} does not match {schema['pattern']}")
        if schema.get("format") == "date":
            if not DATE_RE.match(value):
                errs.append(f"{path}: {value!r} is not YYYY-MM-DD")
            else:
                try:
                    date.fromisoformat(value)
                except ValueError:
                    errs.append(f"{path}: {value!r} is not a real date")
        if schema.get("format") == "uri" and not re.match(r"^https?://\S+$", value):
            errs.append(f"{path}: {value!r} is not an http(s) URL")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            errs.append(f"{path}: {value} < minimum {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            errs.append(f"{path}: {value} > maximum {schema['maximum']}")
    if isinstance(value, list):
        if "minItems" in schema and len(value) < schema["minItems"]:
            errs.append(f"{path}: needs at least {schema['minItems']} items, has {len(value)}")
        if "items" in schema:
            for i, item in enumerate(value):
                errs.extend(validate(item, schema["items"], f"{path}[{i}]", root))
    if isinstance(value, dict):
        for key in schema.get("required", []):
            if key not in value:
                errs.append(f"{path}: missing required field '{key}'")
        props = schema.get("properties", {})
        for key, sub in props.items():
            if key in value:
                errs.extend(validate(value[key], sub, f"{path}.{key}", root))
        if schema.get("additionalProperties") is False:
            for key in value:
                if key not in props:
                    errs.append(f"{path}: unexpected field '{key}'")
    return errs


def load_schema(name, root=ROOT):
    return load_json(Path(root) / "schemas" / f"{name}.schema.json")


def id_field(schema):
    """The record's own ID field: first required field ending in _id."""
    for f in schema["items"]["required"]:
        if f.endswith("_id"):
            return f
    return None


def validate_state_file(name, state_dir, root=ROOT, data=None):
    """Validate <state_dir>/<name>.json. Returns (records, errors)."""
    schema = load_schema(name, root)
    if data is None:
        path = Path(state_dir) / f"{name}.json"
        if not path.exists():
            return None, [f"state/{name}.json is missing"]
        data = load_json(path)
    errs = [f"state/{name}.json {e}" for e in validate(data, schema)]
    fid = id_field(schema)
    if fid and isinstance(data, list):
        seen = set()
        for i, rec in enumerate(data):
            rid = rec.get(fid) if isinstance(rec, dict) else None
            if rid in seen:
                errs.append(f"state/{name}.json $[{i}].{fid}: duplicate id {rid}")
            seen.add(rid)
    return data, errs


# ---------- dates and text ----------

def parse_date(s):
    s = (s or "").strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    raise WorkflowError(f"unreadable date: {s!r}")


def months_between(earlier, later):
    months = (later.year - earlier.year) * 12 + (later.month - earlier.month)
    if later.day < earlier.day:
        months -= 1
    return months


def age_band(d, today, cfg):
    """hooks_ok / insights_only / stale / unknown from settings.data_age_months."""
    if d is None:
        return "unknown"
    if d > today:
        raise WorkflowError(f"date {d} is in the future (today {today})")
    m = months_between(d, today)
    bands = cfg["data_age_months"]
    if m < bands["hooks"]:
        return "hooks_ok"
    if m < bands["insights"]:
        return "insights_only"
    return "stale"


def normalize_text(s):
    """Lowercase, unify quotes/dashes, drop punctuation, collapse whitespace."""
    s = (s or "").lower()
    s = s.translate(str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"',
                                   "–": "-", "—": "-", " ": " "}))
    s = re.sub(r"[^\w\s]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def exact_span(text, excerpt):
    """The excerpt as it appears in text, character for character (curly quotes, emoji, case kept).
    Matches word for word, ignoring only punctuation and spacing differences; None if absent."""
    words = normalize_text(excerpt).split()
    if not words:
        return None
    rx = re.compile(r"(?<![^\W_])" + r"[\W_]+".join(re.escape(w) for w in words) + r"(?![^\W_])", re.I)
    m = rx.search(text or "")
    if not m:
        return None
    end = m.end()
    while end < len(text) and not text[end].isspace() and not (text[end].isalnum()) and end - m.end() < 4:
        end += 1  # keep trailing punctuation such as "??" or "!"
    return text[m.start():end]


def squash(s):
    return re.sub(r"\s+", " ", s or "").strip()


def read_csv(path):
    path = Path(path)
    if not path.exists():
        raise WorkflowError(f"missing file: {path}")
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def tags_in(text):
    return TAG_RE.findall(text or "")
