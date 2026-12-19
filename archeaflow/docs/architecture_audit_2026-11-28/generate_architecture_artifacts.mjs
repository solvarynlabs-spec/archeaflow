import fs from 'node:fs';
import path from 'node:path';

const HERE = path.dirname(new URL(import.meta.url).pathname);
const INVENTORY = path.join(HERE, 'architecture_inventory.json');
const inventory = JSON.parse(fs.readFileSync(INVENTORY, 'utf8'));

const RELATIONS = new Set([
  'CALLS',
  'IMPORTS',
  'DATA_CHANNEL',
  'HANDOFF',
  'PUBLISHES',
  'VALIDATES',
  'READS_DATABASE',
  'WRITES_OUTPUT',
]);
const STATUSES = new Set([
  'implemented+verified',
  'implemented-not-independently-verified',
  'optional-conditional',
  'development-only',
  'legacy',
  'planned',
  'verified',
  'inferred',
  'planned',
  'unresolved',
]);

const components = inventory.components ?? [];
const edges = inventory.edges ?? [];
const byId = new Map(components.map((c) => [c.id, c]));

function fail(message) {
  throw new Error(`inventory validation failed: ${message}`);
}

function refs(evidence) {
  if (!Array.isArray(evidence) || evidence.length === 0) fail('empty evidence array');
  return evidence
    .map((e) => {
      const range = e.lines ? `:${e.lines}` : '';
      return `\`${e.file}${range}\``;
    })
    .join('; ');
}

function esc(value) {
  return String(value ?? '')
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll('|', '&#124;');
}

function inView(component, view) {
  return Array.isArray(component.maps)
    ? component.maps.includes(view)
    : Boolean(component.maps?.[view]);
}

function nodeId(id) {
  return `n_${String(id).replace(/[^A-Za-z0-9_]/g, '_')}`;
}

function classId(id) {
  return `c_${String(id).replace(/[^A-Za-z0-9_]/g, '_')}`;
}

function validate() {
  const ids = new Set();
  for (const c of components) {
    if (!c.id || ids.has(c.id)) fail(`duplicate/empty component id ${c.id}`);
    ids.add(c.id);
    if (!c.name) fail(`component ${c.id} has no name`);
    if (!c.status || !STATUSES.has(c.status)) fail(`component ${c.id} has invalid status ${c.status}`);
    refs(c.evidence);
  }
  const edgeIds = new Set();
  for (const e of edges) {
    if (!e.id || edgeIds.has(e.id)) fail(`duplicate/empty edge id ${e.id}`);
    edgeIds.add(e.id);
    if (!byId.has(e.source)) fail(`edge ${e.id} has unknown source ${e.source}`);
    if (!byId.has(e.target)) fail(`edge ${e.id} has unknown target ${e.target}`);
    if (!RELATIONS.has(e.relationship)) fail(`edge ${e.id} has invalid relationship ${e.relationship}`);
    if (!e.status || !STATUSES.has(e.status)) fail(`edge ${e.id} has invalid status ${e.status}`);
    refs(e.evidence);
  }
}

function markdownCell(value) {
  return String(value ?? '').replaceAll('|', '\\|').replaceAll('\n', ' ');
}

function writeEvidenceMatrix() {
  const lines = [];
  lines.push('# ArcheaFlow architecture evidence matrix');
  lines.push('');
  lines.push(`Generated from \`architecture_inventory.json\` by \`generate_architecture_artifacts.mjs\` on ${inventory.generated_at}.`);
  lines.push('');
  lines.push('## Scope and authority');
  lines.push('');
  lines.push(`- Repository: \`${inventory.scope.repository}\``);
  lines.push(`- Adjacent adapter repository: \`${inventory.scope.adapter_repository}\``);
  lines.push(`- Authoritative tree: ${inventory.scope.authoritative_tree}`);
  lines.push(`- Excluded from authority: ${inventory.scope.excluded_from_authority}`);
  lines.push('');
  lines.push('## Status vocabulary');
  lines.push('');
  for (const [key, value] of Object.entries(inventory.status_vocabulary)) {
    lines.push(`- **${key}** — ${value}`);
  }
  lines.push('');
  lines.push('## Relationship vocabulary');
  lines.push('');
  for (const [key, value] of Object.entries(inventory.relationship_vocabulary)) {
    lines.push(`- **${key}** — ${value}`);
  }
  lines.push('');
  lines.push('## Components');
  lines.push('');
  lines.push('| ID | Component | Type | Line / owner | Status | Evidence | Responsibility |');
  lines.push('|---|---|---|---|---|---|---|');
  for (const c of components) {
    const grouping = [c.line, c.owner].filter(Boolean).join(' / ');
    lines.push(
      `| ${markdownCell(c.id)} | ${markdownCell(c.name)} | ${markdownCell(c.type)} | ${markdownCell(grouping)} | ${markdownCell(c.status)} | ${refs(c.evidence)} | ${markdownCell(c.summary)} |`
    );
  }
  lines.push('');
  lines.push('## Connections');
  lines.push('');
  lines.push('| ID | Source | Destination | Relationship | Status | Evidence | Note |');
  lines.push('|---|---|---|---|---|---|---|');
  for (const e of edges) {
    lines.push(
      `| ${markdownCell(e.id)} | ${markdownCell(e.source)} | ${markdownCell(e.target)} | ${markdownCell(e.relationship)} | ${markdownCell(e.status)} | ${refs(e.evidence)} | ${markdownCell(e.note ?? '')} |`
    );
  }
  lines.push('');
  lines.push('## External dependencies');
  lines.push('');
  lines.push('| Dependency | Kind | Required when | Owner / configured by | Status | Evidence |');
  lines.push('|---|---|---|---|---|---|');
  for (const d of inventory.external_dependencies ?? []) {
    lines.push(
      `| ${markdownCell(d.name)} | ${markdownCell(d.kind)} | ${markdownCell(d.required_when)} | ${markdownCell(d.configured_by)} | ${markdownCell(d.status)} | ${refs(d.evidence)} |`
    );
  }
  lines.push('');
  lines.push('## Outputs and publication');
  lines.push('');
  lines.push('| Output | Authority | Producer | Final destination | Status | Evidence |');
  lines.push('|---|---|---|---|---|---|');
  for (const o of inventory.outputs ?? []) {
    lines.push(
      `| ${markdownCell(o.name)} | ${markdownCell(o.authority)} | ${markdownCell(o.producer)} | ${markdownCell(o.destination)} | ${markdownCell(o.status)} | ${refs(o.evidence)} |`
    );
  }
  lines.push('');
  lines.push('## Coverage summary');
  lines.push('');
  lines.push(`- Components: ${components.length}`);
  lines.push(`- Connections: ${edges.length}`);
  lines.push(`- Production subworkflows: ${components.filter((c) => c.type === 'subworkflow').length}`);
  lines.push(`- Production module processes: ${components.filter((c) => c.type === 'process').length}`);
  lines.push(`- External dependencies: ${(inventory.external_dependencies ?? []).length}`);
  lines.push(`- Output contracts: ${(inventory.outputs ?? []).length}`);
  lines.push('');
  fs.writeFileSync(path.join(HERE, 'architecture_evidence_matrix.md'), lines.join('\n'));
}

function mermaidHeader() {
  return '%%{init: {"flowchart":{"htmlLabels":false,"nodeSpacing":34,"rankSpacing":52,"curve":"basis","padding":12},"theme":"base","themeVariables":{"fontFamily":"Helvetica Neue, Arial, sans-serif","fontSize":"13px","primaryTextColor":"#101820","lineColor":"#37474f","background":"#ffffff"}}}%%';
}

function mapPrelude(title) {
  return [`%% Generated from architecture_inventory.json — ${title}`, mermaidHeader()];
}

function nodeDeclarations(view, key, groups) {
  const lines = [];
  const seenGroups = new Set();
  const groupOrder = groups.map((g) => g.id);
  for (const group of groups) {
    const members = components.filter((c) => inView(c, view) && (c[key] ?? '_ungrouped') === group.id);
    if (members.length === 0) continue;
    seenGroups.add(group.id);
    lines.push(`  subgraph ${classId(group.id)}["${esc(group.title)}"]`);
    lines.push('    direction TB');
    for (const c of members) {
      const shapeOpen = c.interchange ? '((' : '([';
      const shapeClose = c.interchange ? '))' : '])';
      lines.push(`    ${nodeId(c.id)}${shapeOpen}"${esc(c.map_label ?? c.name)}"${shapeClose}`);
    }
    lines.push('  end');
  }
  const ungrouped = components.filter((c) => inView(c, view) && !seenGroups.has(c[key] ?? '_ungrouped'));
  if (ungrouped.length > 0) {
    lines.push('  subgraph c_ungrouped["Other components"]');
    lines.push('    direction TB');
    for (const c of ungrouped) {
      lines.push(`    ${nodeId(c.id)}["${esc(c.map_label ?? c.name)}"]`);
    }
    lines.push('  end');
  }
  return lines;
}

function classDeclarations(view, key, groups) {
  const lines = [];
  for (const group of groups) {
    lines.push(`  classDef ${classId(group.id)} fill:${group.fill},stroke:${group.stroke},color:${group.text ?? '#101820'}`);
  }
  for (const c of components.filter((x) => inView(x, view))) {
    const classes = [classId(c[key] ?? '_ungrouped')];
    if (c.status === 'planned' || c.status === 'optional-conditional' || c.status === 'development-only') classes.push('conditional');
    if (c.status === 'unresolved' || c.status === 'legacy') classes.push('caution');
    if (c.interchange) classes.push('interchange');
    lines.push(`  class ${nodeId(c.id)} ${classes.join(',')}`);
  }
  lines.push('  classDef conditional stroke-dasharray:6 4');
  lines.push('  classDef caution stroke:#b71c1c,stroke-width:2px,stroke-dasharray:3 3');
  lines.push('  classDef interchange stroke-width:4px');
  return lines;
}

function edgeDeclarations(view) {
  const lines = [];
  for (const e of edges.filter((x) => inView(x, view))) {
    if (!inView(byId.get(e.source), view) || !inView(byId.get(e.target), view)) continue;
    const marker = e.status === 'verified' ? '-->' : '-.->';
    const label = `${e.id} ${e.relationship.toLowerCase()} · ${e.status}`;
    lines.push(`  ${nodeId(e.source)} ${marker}|"${esc(label)}"| ${nodeId(e.target)}`);
  }
  return lines;
}

function legendDeclarations(view, key, groups) {
  const lines = ['  subgraph c_legend["Legend"]', '    direction TB'];
  for (const group of groups) {
    lines.push(`    ${nodeId(`legend_${group.id}`)}("${esc(group.title)}")`);
    lines.push(`    class ${nodeId(`legend_${group.id}`)} ${classId(group.id)}`);
  }
  lines.push(`    ${nodeId('legend_conditional')}("dashed node = optional / planned / development-only")`);
  lines.push(`    ${nodeId('legend_caution')}("red dashed = unresolved / legacy")`);
  lines.push(`    ${nodeId('legend_double')}((double ring = interchange))`);
  lines.push(`    class ${nodeId('legend_conditional')} conditional`);
  lines.push(`    class ${nodeId('legend_caution')} caution`);
  lines.push(`    class ${nodeId('legend_double')} interchange`);
  lines.push('  end');
  return lines;
}

function writeMap(view, title, fileName, key, groups) {
  const lines = mapPrelude(title);
  lines.push(`flowchart TB`);
  lines.push(...nodeDeclarations(view, key, groups));
  lines.push(...legendDeclarations(view, key, groups));
  lines.push(...edgeDeclarations(view));
  lines.push(...classDeclarations(view, key, groups));
  fs.writeFileSync(path.join(HERE, fileName), `${lines.join('\n')}\n`);
}

validate();
writeEvidenceMatrix();
writeMap('master', 'ArcheaFlow master subway map', 'archeaflow_master_subway_map.mmd', 'line', inventory.map_groups.master);
writeMap('identity_adapter', 'ArcheaFlow identity and adapter detailed map', 'archeaflow_identity_adapter_map.mmd', 'detail_group', inventory.map_groups.identity_adapter);
writeMap('scientific', 'ArcheaFlow scientific workflow map', 'archeaflow_scientific_workflow_map.mmd', 'scientific_group', inventory.map_groups.scientific);
console.log('Generated evidence matrix and three Mermaid maps from architecture_inventory.json');
