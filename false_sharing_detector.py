from collections import defaultdict

from perf_c2c_parser import parse_c2c_report
from source_analyzer import (find_write_target_on_line,
                              find_struct_definition_for_variable,
                              get_struct_field_offsets,
                              get_struct_kind,
                              get_field_types,
                              find_global_var_info,
                              find_all_write_targets_in_function)

CACHE_LINE_SIZE = 64


def _emit_degraded_finding(findings, cacheline, struct_var, entries, file_trees):
    """
    perf flagged this cache line as shared, and we know which struct
    fields are involved, but we couldn't determine the struct's layout
    (offsets/sizes). Still report the finding with whatever type info
    we can recover from the AST.
    """
    best_by_field = {}
    for e in entries:
        existing = best_by_field.get(e['field_name'])
        if existing is None or e['hitm_pct'] > existing['hitm_pct']:
            best_by_field[e['field_name']] = e

    if len(best_by_field) < 2:
        return

    # Try to get field types from the AST even though we couldn't get offsets
    field_types = {}
    for fp, (_, tree) in file_trees.items():
        struct_def = find_struct_definition_for_variable(tree.root_node, struct_var)
        if struct_def:
            field_types = get_field_types(struct_def)
            break

    field_infos = [
        {
            'name': field_name,
            'type': field_types.get(field_name),
            'offset': e.get('cl_offset'),
            'size': None,
            'file': e['filepath'],
            'line': e['line'],
            'function': e['function'],
            'hitm_pct': e['hitm_pct'],
        }
        for field_name, e in best_by_field.items()
    ]

    findings.append({
        'pattern': 'false_sharing',
        'cacheline': cacheline,
        'struct_var': struct_var,
        'kind': 'unknown',
        'fields': field_infos,
        'distance': None,  # reporter recomputes from cl_offset
    })


def _resolve_row(row, basename_to_path, file_trees):
    """
    Resolve a single perf c2c row to a write target. Returns a dict with
    keys: kind ('field' or 'var'), struct_var, field_name, filepath,
    line, function, hitm_pct, cl_offset — or None if unresolvable.

    Handles the normal file:line lookup, and falls back to scanning a
    matching function's body by name when the reported file is a
    library header (e.g. an inlined std::atomic call landing in
    atomic_base.h).
    """
    filepath = basename_to_path.get(row['file'])
    target = None
    resolved_line = row['line']
    tree = None

    if filepath and filepath in file_trees:
        _, tree = file_trees[filepath]
        target = find_write_target_on_line(tree.root_node, row['line'])

    if target is None:
        # Fallback: row['file'] may point into a library header (e.g.
        # 'atomic_base.h') because GCC inlined a std::atomic method
        # call — the debug info for the inlined instructions still
        # references where the STL function was originally written,
        # not the call site. The function NAME, however, usually still
        # resolves correctly to the user's own code. Try to recover
        # the write target by scanning that function's body in each
        # of the user's source files instead of giving up.
        func_name = (row['function'].rstrip('()').strip()
                    if row.get('function') else None)
        if func_name:
            # A function name can collide across files — e.g. two
            # different translation units each defining their own
            # 'static void bump()'. When that happens, this picks the
            # first file that has a single unambiguous write target
            # for that name. This is a best-effort guess: if two files
            # share a name, the wrong one could occasionally get
            # picked. That tradeoff is intentional — the alternative
            # (dropping the row whenever a name collides) would mean
            # silently losing real, hardware-confirmed contention
            # whenever a collision happens to occur on a cache line
            # that genuinely matters, which is worse than occasionally
            # mislabeling which variable is involved.
            for fp, (_, t) in file_trees.items():
                raw_targets = find_all_write_targets_in_function(
                    t.root_node, func_name)
                candidates = []
                for kind, base_name, field_name, line in raw_targets:
                    if kind == 'var':
                        type_str, _ = find_global_var_info(
                            t.root_node, base_name)
                        if type_str is None:
                            continue
                    candidates.append((kind, base_name, field_name, line))
                if len(candidates) == 1:
                    kind, base_name, field_name, line = candidates[0]
                    target = (kind, base_name, field_name)
                    filepath = fp
                    resolved_line = line
                    tree = t
                    break

    if target is None:
        return None

    hitm_pct = row['lcl_hitm_pct'] + row['rmt_hitm_pct']

    if target[0] == 'field':
        return {
            'kind': 'field',
            'filepath': filepath,
            'line': resolved_line,
            'function': row['function'],
            'hitm_pct': hitm_pct,
            'struct_var': target[1],
            'field_name': target[2],
            'cl_offset': row.get('cl_offset'),
            'cacheline': row['cacheline'],
        }
    elif target[0] == 'var':
        type_str, _ = find_global_var_info(tree.root_node, target[1])
        if type_str is None:
            return None
        return {
            'kind': 'var',
            'filepath': filepath,
            'line': resolved_line,
            'function': row['function'],
            'hitm_pct': hitm_pct,
            'var_name': target[1],
            'cl_offset': row.get('cl_offset'),
            'cacheline': row['cacheline'],
        }
    return None


def detect_false_sharing(c2c_report_path, source_files, file_trees,
                         hitm_threshold=0, binary_path=None):
    """
    Detect false sharing by combining perf c2c data with AST analysis.

    Returns a list of finding dicts, one per category per cache line:
      - 'vars'   : two or more plain global variables sharing a cache line
      - 'struct' : two or more fields of the same struct sharing a cache line
      - 'mixed'  : global variable(s) and struct field(s) sharing a cache line

    All three can fire for the same physical cache line if warranted.
    """
    rows = parse_c2c_report(c2c_report_path, hitm_threshold=hitm_threshold,
                            binary_path=binary_path)

    by_cacheline = defaultdict(list)
    for row in rows:
        by_cacheline[row['cacheline']].append(row)

    basename_to_path = {}
    for fp in source_files:
        basename_to_path[fp.split('/')[-1]] = fp

    # Global pass: resolve every row once (regardless of which perf
    # cache-line group it came from) to determine which structs have
    # 2+ distinct contended fields ANYWHERE in the file. perf can
    # scatter the same struct's fields across different sample
    # addresses, so checking this per-cacheline-group (as the mixed
    # path below does for its own grouping) would miss real internal
    # struct contention whenever a given sample only captured one of
    # the struct's fields. A struct's own contention is always more
    # specific and more useful to report than lumping its fields into
    # a vaguer mixed finding, so this global set is used to exclude
    # such fields from the mixed path everywhere, not just locally.
    global_struct_fields = defaultdict(set)
    for row in rows:
        r = _resolve_row(row, basename_to_path, file_trees)
        if r and r['kind'] == 'field':
            global_struct_fields[r['struct_var']].add(r['field_name'])
    has_own_finding_global = {sv for sv, flds in global_struct_fields.items()
                              if len(flds) >= 2}

    findings = []

    for cacheline, group in by_cacheline.items():
        resolved = []        # struct/class field writes
        resolved_vars = []   # plain global variable writes

        for row in group:
            r = _resolve_row(row, basename_to_path, file_trees)
            if r is None:
                continue
            if r['kind'] == 'field':
                resolved.append({
                    'filepath': r['filepath'],
                    'line': r['line'],
                    'function': r['function'],
                    'hitm_pct': r['hitm_pct'],
                    'struct_var': r['struct_var'],
                    'field_name': r['field_name'],
                    'cl_offset': r['cl_offset'],
                })
            elif r['kind'] == 'var':
                # _resolve_row already confirmed this is a genuine
                # file-scope global, not a local/loop counter.
                resolved_vars.append({
                    'filepath': r['filepath'],
                    'line': r['line'],
                    'function': r['function'],
                    'hitm_pct': r['hitm_pct'],
                    'var_name': r['var_name'],
                    'cl_offset': r['cl_offset'],
                })

        # Deduplicate: keep best hitm_pct entry per name
        distinct_vars = {}
        for r in resolved_vars:
            name = r['var_name']
            if name not in distinct_vars or r['hitm_pct'] > distinct_vars[name]['hitm_pct']:
                distinct_vars[name] = r

        def _get_global_info(var_name):
            """Look up (type_str, size) for a global variable across all files."""
            for fp, (_, tree) in file_trees.items():
                type_str, size = find_global_var_info(tree.root_node, var_name)
                if type_str:
                    return type_str, size
            return None, None

        # ── Path 1: plain global variable false sharing ───────────────────
        if len(distinct_vars) >= 2:
            var_fields = []
            for r in distinct_vars.values():
                type_str, size = _get_global_info(r['var_name'])
                var_fields.append({
                    'name': r['var_name'],
                    'offset': r.get('cl_offset'),
                    'size': size,
                    'type': type_str,
                    'file': r['filepath'],
                    'line': r['line'],
                    'function': r['function'],
                    'hitm_pct': r['hitm_pct'],
                    'is_var': True,
                })
            var_fields.sort(key=lambda f: (f['offset'] is None, f['offset']))
            findings.append({
                'pattern': 'false_sharing',
                'cacheline': cacheline,
                'struct_var': None,
                'kind': 'vars',
                'fields': var_fields,
                'distance': None,
            })

        # ── Path 2: mixed (globals + struct fields) ───────────────────────
        # Only include struct fields whose struct_var does NOT have its
        # own 2+-field finding ANYWHERE in the file (has_own_finding_global,
        # computed once up front) — those fields get their own struct
        # finding in Path 3 and don't need to appear here too. Checked
        # globally rather than per-cacheline-group because perf can
        # scatter the same struct's fields across different sample
        # addresses, so a single group might only see one of the two
        # fields even though the struct genuinely has its own finding.
        if resolved_vars and resolved:
            mixed_fields = []
            for r in distinct_vars.values():
                type_str, size = _get_global_info(r['var_name'])
                mixed_fields.append({
                    'name': r['var_name'],
                    'offset': r.get('cl_offset'),
                    'size': size,
                    'type': type_str,
                    'file': r['filepath'],
                    'line': r['line'],
                    'function': r['function'],
                    'hitm_pct': r['hitm_pct'],
                    'is_var': True,
                })
            best_fields = {}
            for r in resolved:
                if r['struct_var'] in has_own_finding_global:
                    continue  # already covered by a struct finding
                key = (r['struct_var'], r['field_name'])
                if key not in best_fields or r['hitm_pct'] > best_fields[key]['hitm_pct']:
                    best_fields[key] = r
            for (sv, field_name), r in best_fields.items():
                field_type = None
                struct_def = None
                _, tree = file_trees[r['filepath']]
                struct_def = find_struct_definition_for_variable(tree.root_node, sv)
                if not struct_def:
                    for fp, (_, t) in file_trees.items():
                        struct_def = find_struct_definition_for_variable(t.root_node, sv)
                        if struct_def:
                            break
                if struct_def:
                    field_type = get_field_types(struct_def).get(field_name)
                mixed_fields.append({
                    'name': f'{sv}.{field_name}',
                    'offset': r.get('cl_offset'),
                    'size': None,
                    'type': field_type,
                    'file': r['filepath'],
                    'line': r['line'],
                    'function': r['function'],
                    'hitm_pct': r['hitm_pct'],
                    'is_var': False,
                })
            has_globals      = any(f.get('is_var') for f in mixed_fields)
            has_struct_fields = any(not f.get('is_var') for f in mixed_fields)
            if len(mixed_fields) >= 2 and has_globals and has_struct_fields:
                mixed_fields.sort(key=lambda f: (f['offset'] is None, f['offset']))
                findings.append({
                    'pattern': 'false_sharing',
                    'cacheline': cacheline,
                    'struct_var': None,
                    'kind': 'mixed',
                    'fields': mixed_fields,
                    'distance': None,
                })

        # ── Path 3: struct field false sharing ────────────────────────────
        if len(resolved) < 2:
            continue

        by_struct_var = defaultdict(list)
        for r in resolved:
            by_struct_var[r['struct_var']].append(r)

        for struct_var, entries in by_struct_var.items():
            distinct_fields = {e['field_name'] for e in entries}
            if len(distinct_fields) < 2:
                continue

            struct_def = None
            for e in entries:
                _, tree = file_trees[e['filepath']]
                struct_def = find_struct_definition_for_variable(
                    tree.root_node, struct_var)
                if struct_def:
                    break
            if not struct_def:
                for filepath, (_, tree) in file_trees.items():
                    struct_def = find_struct_definition_for_variable(
                        tree.root_node, struct_var)
                    if struct_def:
                        break

            if not struct_def:
                _emit_degraded_finding(findings, cacheline, struct_var, entries, file_trees)
                continue

            offsets = get_struct_field_offsets(struct_def)
            if not offsets:
                _emit_degraded_finding(findings, cacheline, struct_var, entries, file_trees)
                continue

            kind = get_struct_kind(struct_def)
            field_types = get_field_types(struct_def)

            best_by_field = {}
            for e in entries:
                if e['field_name'] not in offsets:
                    continue
                existing = best_by_field.get(e['field_name'])
                if existing is None or e['hitm_pct'] > existing['hitm_pct']:
                    best_by_field[e['field_name']] = e

            field_infos = []
            for field_name, e in best_by_field.items():
                offset, size = offsets[field_name]
                field_infos.append({
                    'name': field_name,
                    'type': field_types.get(field_name, ''),
                    'offset': offset,
                    'size': size,
                    'file': e['filepath'],
                    'line': e['line'],
                    'function': e['function'],
                    'hitm_pct': e['hitm_pct'],
                })

            if len(field_infos) < 2:
                continue

            field_infos.sort(key=lambda f: f['offset'])

            cacheline_groups = defaultdict(list)
            for f in field_infos:
                start_line_idx = f['offset'] // CACHE_LINE_SIZE
                end_line_idx = (f['offset'] + f['size'] - 1) // CACHE_LINE_SIZE
                for line_idx in range(start_line_idx, end_line_idx + 1):
                    cacheline_groups[line_idx].append(f)

            for line_idx, group in cacheline_groups.items():
                if len(group) < 2:
                    continue
                min_off = min(f['offset'] for f in group)
                max_off = max(f['offset'] + f['size'] for f in group)
                distance = max_off - min_off
                findings.append({
                    'pattern': 'false_sharing',
                    'cacheline': cacheline,
                    'struct_var': struct_var,
                    'kind': kind,
                    'fields': group,
                    'distance': distance,
                })

    return _deduplicate_findings(findings)


def _deduplicate_findings(findings):
    """
    Deduplicate and merge findings:
    - Struct/class/unknown: bucket by struct_var (fields from different
      structs must never merge), then union-merge findings within each
      bucket that share at least one field name. This handles perf
      reporting overlapping-but-not-identical field subsets of the same
      struct across different cache-line address samples — e.g. one
      sample showing {a, b, c} and another showing only {a, c} should
      collapse into a single comprehensive finding, not stay separate.
    - Vars/mixed: same union-merge approach, but globally (no struct_var
      to bucket by) — merges any two findings that share at least one
      variable name into a single finding (union of their fields).
    """
    from collections import defaultdict
    by_kind = defaultdict(list)
    for f in findings:
        by_kind[f['kind']].append(f)

    result = []

    # Struct / class / unknown — bucket by struct_var first (a single
    # struct can still legitimately span multiple, non-overlapping cache
    # lines — e.g. fields {a,b} on one line and {c,z} on another — and
    # those must stay as separate findings since they share no field
    # names; the union-merge step below naturally preserves that
    # distinction since it only connects findings that share a field).
    for kind in ('struct', 'class', 'unknown'):
        by_struct_var = defaultdict(list)
        for f in by_kind.get(kind, []):
            by_struct_var[f['struct_var']].append(f)
        for struct_var, sv_findings in by_struct_var.items():
            result.extend(_union_merge(sv_findings, struct_var=struct_var,
                                       recompute_distance=True))

    # Vars / mixed — union-merge overlapping findings, no struct_var
    for kind in ('vars', 'mixed'):
        result.extend(_union_merge(by_kind.get(kind, [])))

    return result


def _union_merge(findings, struct_var=None, recompute_distance=False):
    """
    Merge findings that share any field/variable name using union-find.
    Returns a list of merged findings, one per connected component.

    struct_var: if given, preserved on merged findings (for struct/class/
    unknown kinds) instead of the default None (vars/mixed have no
    single struct_var).

    recompute_distance: if True, recomputes 'distance' from each field's
    offset/size after merging (struct findings use a real byte-span
    distance; vars/mixed findings don't track this and stay None).
    """
    if not findings:
        return []

    n = len(findings)
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(x, y):
        parent[find(x)] = find(y)

    var_sets = [frozenset(f['name'] for f in finding['fields'])
                for finding in findings]

    for i in range(n):
        for j in range(i + 1, n):
            if var_sets[i] & var_sets[j]:
                union(i, j)

    components = defaultdict(list)
    for i in range(n):
        components[find(i)].append(i)

    merged = []
    for indices in components.values():
        if len(indices) == 1:
            merged.append(findings[indices[0]])
            continue

        best_by_name = {}
        for idx in indices:
            for f in findings[idx]['fields']:
                name = f['name']
                if name not in best_by_name or f['hitm_pct'] > best_by_name[name]['hitm_pct']:
                    best_by_name[name] = f

        merged_fields = sorted(
            best_by_name.values(),
            key=lambda f: (f.get('offset') is None, f.get('offset', 0))
        )

        distance = None
        if recompute_distance:
            offs = [f['offset'] for f in merged_fields
                    if f.get('offset') is not None and f.get('size') is not None]
            if len(offs) >= 2:
                min_off = min(f['offset'] for f in merged_fields
                              if f.get('offset') is not None)
                max_off = max(f['offset'] + f['size'] for f in merged_fields
                              if f.get('offset') is not None and f.get('size') is not None)
                distance = max_off - min_off

        base = max((findings[i] for i in indices), key=lambda f: len(f['fields']))
        merged.append({
            'pattern':    'false_sharing',
            'cacheline':  base['cacheline'],
            'struct_var': struct_var,
            'kind':       base['kind'],
            'fields':     merged_fields,
            'distance':   distance,
        })

    return merged