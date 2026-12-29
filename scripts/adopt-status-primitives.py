#!/usr/bin/env python3
"""Issue #64 — adopt the shared status primitives + PageHeader across pages.

Mechanical, verifiable transformations:
1. delete each page's local TableSkeleton/LoadError definitions (duplicates of
   components/StatusStates.tsx) and import the shared primitives instead;
2. convert inline style={{ var-token }} objects to the equivalent token
   Tailwind classes (bg-surface, text-text-secondary, border-border, ...);
3. replace page-local h1 headers with <PageHeader>;
4. settle control density (px-3 py-1.5 controls / px-3 py-2 cells);
5. unify retry copy to "Try again".

Anything the mapping doesn't recognise is left untouched and reported, so
nothing is silently mangled.
"""
import re, sys, collections

PAGES = "/Users/jallamasc/Projects/vf-cmdb/.worktrees/64-consistency/frontend/src/pages"

# ---------------------------------------------------------------- style map
# key = normalised property list, value = tailwind token classes
STYLE_MAP = {
    'color:"var(--color-text-secondary)"': "text-text-secondary",
    'color:"var(--color-text-muted)"': "text-text-muted",
    'color:"var(--color-text)"': "text-text",
    'color:"var(--color-warning)"': "text-warning",
    'color:"var(--color-error)"': "text-error",
    'color:"var(--color-success)"': "text-success",
    'color:"var(--color-info)"': "text-primary-700",
    'background:"var(--color-neutral-200)"': "bg-neutral-200",
    'background:"var(--color-neutral-100)"': "bg-neutral-100",
    'background:"var(--color-error)"': "bg-error",
    'background:"var(--color-error)",color:"#ffffff"': "bg-error text-white",
    'background:"var(--color-info)",color:"#ffffff"': "bg-primary-600 text-white",
    'background:"var(--color-primary-600)",color:"#ffffff"': "bg-primary-600 text-white",
    'background:"var(--color-success)",color:"#0b3b2a"': "bg-success text-success-text",
    'border:"1pxsolidvar(--color-border)",background:"var(--color-surface)",color:"var(--color-text)"':
        "border border-border bg-surface text-text",
    'border:"1pxsolidvar(--color-border)",background:"var(--color-surface)"':
        "border border-border bg-surface",
    'border:"1pxsolidvar(--color-border)",background:"var(--color-surface)",boxShadow:"var(--shadow-sm)"':
        "border border-border bg-surface shadow-sm",
    'border:"1pxsolidvar(--color-border)",background:"var(--color-surface-raised)"':
        "border border-border bg-surface-raised",
    'borderTop:"1pxsolidvar(--color-border)"': "border-t border-border",
    'borderColor:"var(--color-border)",background:"var(--color-surface)"':
        "border border-border bg-surface",
    'borderColor:"var(--color-border)",background:"var(--color-surface-raised)"':
        "border border-border bg-surface-raised",
    'borderColor:"var(--color-border)",color:"var(--color-text-secondary)"':
        "border border-border text-text-secondary",
    'borderColor:"var(--color-border)",color:"var(--color-text-muted)"':
        "border border-border text-text-muted",
    'borderColor:"var(--color-error)",background:"var(--color-error-subtle)",color:"var(--color-text)"':
        "border border-error bg-error-subtle text-text",
    'background:"var(--color-surface-raised)",borderTop:"1pxsolidvar(--color-border)"':
        "bg-surface-raised border-t border-border",
    'background:"var(--color-surface-raised)",color:"var(--color-text-secondary)"':
        "bg-surface-raised text-text-secondary",
    'background:"var(--color-neutral-100)",color:"var(--color-text)",border:"1pxsolidvar(--color-border)"':
        "bg-neutral-100 text-text border border-border",
    'border:"1pxsolidvar(--color-primary-300)",background:"var(--color-info-subtle)"':
        "border border-primary-300 bg-info-subtle",
    'background:"var(--color-surface-raised)"': "bg-surface-raised",
}

def norm(obj: str) -> str:
    return re.sub(r"\s+", "", obj).rstrip(",")

def map_style_obj(obj: str):
    """Return tailwind classes for a style object body, or None if unmapped."""
    return STYLE_MAP.get(norm(obj))

# ---------------------------------------------------------------- helpers
def merge_class(tag_prefix: str, classes: str) -> str:
    """Insert `classes` into the className attr of the tag text preceding a
    removed style prop, or add a className attr if there is none."""
    m = re.search(r'className="([^"]*)"', tag_prefix)
    if m:
        existing = m.group(1).strip()
        merged = (existing + " " + classes).strip()
        return tag_prefix[:m.start()] + f'className="{merged}"' + tag_prefix[m.end():]
    # no className on this tag — add one just before the removed style spot
    return tag_prefix.rstrip() + f' className="{classes}"'

def convert_styles(text: str, name: str):
    """Replace style={{...}} whose object is fully mapped with classes.
    The style prop itself is REMOVED (classes replace it)."""
    leftover = collections.Counter()
    out = []
    pos = 0
    pattern = re.compile(r'style=\{\{([^{}]+)\}\}')
    for m in pattern.finditer(text):
        start, end = m.span()
        body = m.group(1)
        if "?" in body:  # conditional style — leave alone
            leftover[re.sub(r"\s+", " ", body)[:70]] += 1
            continue
        classes = map_style_obj(body)
        if classes is None:
            leftover[re.sub(r"\s+", " ", body)[:70]] += 1
            continue
        # find the tag this style belongs to (searching only unconsumed text,
        # back to the previous '<' after pos)
        tag_start = text.rfind("<", pos, start)
        if tag_start < pos:
            tag_start = pos
        prefix = text[tag_start:start]
        new_prefix = merge_class(prefix, classes)
        out.append(text[pos:tag_start])
        out.append(new_prefix)
        pos = end  # skip over style={{...}} entirely
    out.append(text[pos:])
    return "".join(out), leftover

def strip_unused_imports(text: str, name: str):
    """Remove StatusStates/PageHeader imports whose names are not referenced."""
    keep = []
    for line in text.split("\n"):
        if line.startswith('import { LoadError') or line.startswith('import PageHeader'):
            if line.startswith('import PageHeader') and "PageHeader" not in text.replace(line, ""):
                continue
            m = re.match(r'import \{([^}]*)\} from "\.\./components/StatusStates";', line)
            if m:
                names = [n.strip() for n in m.group(1).split(",")]
                body = text.replace(line, "")
                used = [n for n in names if n in body]
                if not used:
                    continue
                line = f'import {{ {", ".join(used)} }} from "../components/StatusStates";'
        keep.append(line)
    return "\n".join(keep)

# ---------------------------------------------------------------- per-file work
PRIMS_BLOCK = re.compile(
    r"// -+\n// Async-state primitives \(loading / error\).*?"
    r"Try again\n\s*</button>\s*</div>\s*\)\s*;\s*\}\n+",
    re.S,
)

H1_PATTERNS = [
    # h1 with a following subtitle <p> inside a wrapper div → PageHeader w/ subtitle
    (re.compile(
        r'<div className="mb-(?:4|6)">\s*\n\s*<h1 className="text-2xl font-semibold text-text mb-1">([^<]+)</h1>\s*\n\s*<p className="text-sm"[^>]*>\s*([\s\S]*?)\s*</p>\s*\n\s*</div>',
    ), lambda m: f'<PageHeader title="{m.group(1)}" subtitle={{<>{m.group(2)}</>}} />'),
    (re.compile(
        r'<div className="mb-(?:4|6)">\s*\n\s*<h1 className="text-2xl font-bold(?: text-text)?"(?: style=\{\{[^{}]*\}\})?>([^<]+)</h1>\s*\n\s*<p className="text-sm"[^>]*>\s*([\s\S]*?)\s*</p>\s*\n\s*</div>',
    ), lambda m: f'<PageHeader title="{m.group(1)}" subtitle={{<>{m.group(2)}</>}} />'),
    # branch headers (no subtitle)
    (re.compile(r'<h1 className="text-2xl font-semibold text-text mb-1">([^<]+)</h1>'),
     lambda m: f'<PageHeader title="{m.group(1)}" />'),
    (re.compile(r'<h1 className="text-2xl font-bold(?: text-text)?"(?: style=\{\{[^{}]*\}\})?>([^<]+)</h1>'),
     lambda m: f'<PageHeader title="{m.group(1)}" />'),
    (re.compile(r'<h1 className="text-xl font-semibold(?: text-text)?(?: mb-\d)?">([^<]+)</h1>'),
     lambda m: f'<PageHeader title="{m.group(1)}" />'),
]

def add_imports(text: str):
    lines = text.split("\n")
    if 'from "../components/StatusStates"' in text and 'from "../components/PageHeader"' in text:
        return text
    last_import = max(i for i, l in enumerate(lines) if l.startswith("import "))
    if 'from "../components/StatusStates"' not in text:
        lines.insert(last_import + 1, 'import { LoadError, TableSkeleton, EmptyState } from "../components/StatusStates";')
    if 'from "../components/PageHeader"' not in text:
        lines.insert(last_import + 2, 'import PageHeader from "../components/PageHeader";')
    return "\n".join(lines)

def density(text: str):
    """px-3 py-2 cells, px-3 py-1.5 controls."""
    # cells
    def cell_fix(m):
        return m.group(0).replace("px-2 py-1", "px-3 py-2").replace("px-3 py-1\"", "px-3 py-2\"")
    text = re.sub(r'<t[dh]\b[^>]*?>', cell_fix, text)
    # controls: buttons, inputs, selects
    def ctrl_fix(m):
        s = m.group(0)
        s = s.replace("px-2 py-0.5", "px-3 py-1.5")
        s = s.replace("px-2 py-1", "px-3 py-1.5")
        s = s.replace("px-3 py-1\"", "px-3 py-1.5\"")
        return s
    text = re.sub(r'<(?:button|input|select)\b[^>]*?>', ctrl_fix, text)
    # multi-line tags for input/select spanning lines (self-closing >)
    text = re.sub(r'(<(?:button|input|select)\b[^>]*?)\n(\s*)>', ctrl_fix_2, text)
    return text

def ctrl_fix_2(m):
    s = m.group(1) + "\n" + m.group(2) + ">"
    s = s.replace("px-2 py-0.5", "px-3 py-1.5")
    s = s.replace("px-2 py-1", "px-3 py-1.5")
    s = s.replace('px-3 py-1"', 'px-3 py-1.5"')
    return s

TARGETS = [
    "PortConfig.tsx", "IPAM.tsx", "CablesViewer.tsx", "Subnets.tsx",
    "PortConfigView.tsx", "NetworkDevices.tsx", "Vlans.tsx",
    "IpAssignments.tsx", "PatchPanelView.tsx", "Topology.tsx",
    "Dashboard.tsx", "Hierarchy.tsx", "Naming.tsx", "Changelog.tsx",
    "ReferenceData.tsx", "PlaceholderPage.tsx", "PowerDeviceView.tsx",
    "Ansible.tsx", "ImportWizard.tsx",
]

report = {}
for name in TARGETS:
    path = f"{PAGES}/{name}"
    t = open(path).read()
    orig = t
    notes = []

    # 1. delete duplicated state primitives
    t, n = PRIMS_BLOCK.subn("", t)
    if n:
        notes.append(f"removed {n} duplicated state-primitive block(s)")

    # 2. inline styles → token classes
    t, leftover = convert_styles(t, name)
    if leftover:
        notes.append(f"{sum(leftover.values())} inline style(s) left (dynamic/unmapped): "
                     + "; ".join(f"{c}x {s}" for s, c in leftover.most_common(8)))

    # 3. headers → PageHeader
    for pat, repl in H1_PATTERNS:
        t, n = pat.subn(repl, t)
        if n:
            notes.append(f"{n} header(s) → PageHeader")

    # 4. density
    before_density = t
    t = density(t)
    if t != before_density:
        notes.append("density normalised (px-3 py-2 cells / px-3 py-1.5 controls)")

    # 5. retry copy
    t, n = re.subn(r'>\s*Retry\s*</button>', '>Try again</button>', t)
    if n:
        notes.append(f"{n} retry copy → 'Try again'")

    # 6. imports
    if t != orig:
        t = add_imports(t)
        t = strip_unused_imports(t, name)
        if len(t) > len(orig) * 1.5:
            raise SystemExit(f"SAFETY: {name} grew from {len(orig)} to {len(t)} chars — aborting")
        open(path, "w").write(t)
        report[name] = notes
    else:
        report[name] = ["NO CHANGES"]

for k, v in report.items():
    print(f"== {k}")
    for n in v:
        print("   -", n)
