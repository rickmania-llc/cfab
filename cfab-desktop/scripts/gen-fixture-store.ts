/**
 * Writes a fictional `~/.cfab`-shaped store for trying the desktop app by hand, in the layout that the planning
 * template `schemas.md` documents. Every name in it is made up.
 *
 * Usage (see `fixtures/README.md`):
 *
 *   npx tsx scripts/gen-fixture-store.ts [options]
 *
 * Options:
 *   --out <dir>              Output directory, DELETED first (default: fixtures/store)
 *   --manifest <variant>     supported | unsupported | absent (default: supported)
 *   --corrupt                Also inject one corrupted-JSON and one truncated-markdown
 *                            file, and a truncated `legacy-plan` roadmap
 *   --test-config <variant>  missing-manual | e2e-not-object | invalid-json:
 *                            writes a malformed atlas-portal test config
 */

import { createHash } from 'node:crypto'
import { mkdir, writeFile, rm } from 'node:fs/promises'
import { dirname, join, resolve } from 'node:path'

type TestConfigVariant = 'missing-manual' | 'e2e-not-object' | 'invalid-json'

const TEST_CONFIG_VARIANTS: readonly TestConfigVariant[] = ['missing-manual', 'e2e-not-object', 'invalid-json']

interface Options {
  out: string
  manifest: 'supported' | 'unsupported' | 'absent'
  corrupt: boolean
  testConfig: TestConfigVariant | null
}

function parseArgs(argv: string[]): Options {
  const options: Options = { out: 'fixtures/store', manifest: 'supported', corrupt: false, testConfig: null }
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i]
    if (arg === '--out') {
      options.out = argv[++i] ?? options.out
    } else if (arg === '--manifest') {
      const value = argv[++i]
      if (value === 'supported' || value === 'unsupported' || value === 'absent') {
        options.manifest = value
      } else {
        throw new Error(`--manifest must be one of supported|unsupported|absent, got: ${value}`)
      }
    } else if (arg === '--corrupt') {
      options.corrupt = true
    } else if (arg === '--test-config') {
      const value = argv[++i]
      if (!(TEST_CONFIG_VARIANTS as readonly string[]).includes(value ?? '')) {
        throw new Error(`--test-config must be one of ${TEST_CONFIG_VARIANTS.join('|')}, got: ${value}`)
      }
      options.testConfig = value as TestConfigVariant
    }
  }
  return options
}

async function writeJson(path: string, data: unknown): Promise<void> {
  await mkdir(dirname(path), { recursive: true })
  await writeFile(path, `${JSON.stringify(data, null, 2)}\n`, 'utf-8')
}

async function writeMd(path: string, content: string): Promise<void> {
  await mkdir(dirname(path), { recursive: true })
  await writeFile(path, content.endsWith('\n') ? content : `${content}\n`, 'utf-8')
}

async function writeBytes(path: string, data: Buffer): Promise<void> {
  await mkdir(dirname(path), { recursive: true })
  await writeFile(path, data)
}

const NOW = '2026-07-01T10:00:00Z'
const LATER = '2026-07-03T15:30:00Z'

async function genPlanning(root: string): Promise<void> {
  const planningDir = join(root, 'planning')

  await writeJson(join(planningDir, 'epics.json'), {
    version: '1.0',
    epics: [
      {
        slug: 'checkout-v2',
        name: 'Checkout Revamp',
        status: 'active',
        created_at: NOW,
        updated_at: LATER
      },
      {
        slug: 'loyalty-program',
        name: 'Loyalty Program',
        status: 'active',
        created_at: NOW,
        updated_at: LATER
      }
    ]
  })

  await writeJson(join(planningDir, 'epics', 'loyalty-program', 'epic.json'), {
    slug: 'loyalty-program',
    name: 'Loyalty Program',
    status: 'active',
    created_at: NOW,
    updated_at: LATER,
    related_projects: ['atlas-portal'],
    quests: [],
    features: []
  })
  await writeMd(
    join(planningDir, 'epics', 'loyalty-program', 'description.md'),
    '# Loyalty Program\n\nFictional epic with no quests, features or roadmaps, so the roadmap views ' +
      'can show their empty state. Not a real product initiative.'
  )

  await writeJson(join(planningDir, 'epics', 'checkout-v2', 'epic.json'), {
    slug: 'checkout-v2',
    name: 'Checkout Revamp',
    status: 'active',
    created_at: NOW,
    updated_at: LATER,
    related_projects: ['atlas-portal', 'meridian-sync'],
    quests: [{ slug: 'payment-research', name: 'Payment Research', status: 'complete' }],
    features: [
      {
        slug: 'cart-sync',
        name: 'Cart Sync',
        status: 'executed',
        type: 'standard',
        quest_progress: '1/1',
        rd_progress: '1/1'
      },
      ...CLOSED_LOOP_FEATURES.map((feature) => ({
        slug: feature.slug,
        name: feature.name,
        status: feature.status,
        type: feature.type,
        quest_progress: '0/0',
        rd_progress: feature.type === 'dev_frd' ? '0/0' : '1/1'
      }))
    ]
  })
  await writeMd(
    join(planningDir, 'epics', 'checkout-v2', 'description.md'),
    '# Checkout Revamp\n\nFictional epic (D14) covering the checkout-v2 rework used as the ' +
      'store-read-layer fixture. Not a real product initiative.'
  )

  const questDir = join(planningDir, 'epics', 'checkout-v2', 'quests', 'payment-research')
  await writeJson(join(questDir, 'quest.json'), {
    slug: 'payment-research',
    name: 'Payment Research',
    status: 'complete',
    created_at: NOW,
    updated_at: LATER,
    goal_summary: 'Understand how fictional payment gateways sync cart state.',
    shard_map: [
      {
        slug: 'gateway-shard',
        question: 'How does the fictional payment gateway confirm a cart sync?',
        status: 'complete',
        priority: 1,
        depends_on: [],
        completed_at: NOW
      }
    ],
    recommended_questions: [],
    referenced_by_features: ['cart-sync'],
    created_by_feature: null,
    related_projects: ['atlas-portal'],
    related_systems: ['payment-sync']
  })
  await writeMd(
    join(questDir, 'goal.md'),
    '# Goal: Payment Research\n\nResearch how fictional gateway confirmations map onto cart state.'
  )
  await writeMd(
    join(questDir, 'shards', 'gateway-shard.md'),
    '# Shard: gateway-shard\n\n**Question:** How does the fictional payment gateway confirm a ' +
      'cart sync?\n\n## Finding\n\nThe fictional gateway posts a `cart.synced` webhook once ' +
      'settlement clears.'
  )
  await writeMd(
    join(questDir, 'grail.md'),
    '# Grail: Payment Research\n\n**Quest:** payment-research | **Completed:** 2026-07-01\n\n' +
      '## Summary\n\nCart sync completes when the fictional gateway emits `cart.synced`; the ' +
      'sync service is the single writer of cart totals.'
  )

  const featureDir = join(planningDir, 'epics', 'checkout-v2', 'features', 'cart-sync')
  await writeJson(join(featureDir, 'feature.json'), {
    slug: 'cart-sync',
    name: 'Cart Sync',
    status: 'executed',
    type: 'standard',
    created_at: NOW,
    updated_at: LATER,
    executed_at: LATER,
    size: 'M',
    size_details: { sprint_estimate: '1 sprint', duration: '~2 weeks' },
    quest_refs: [
      {
        slug: 'payment-research',
        status: 'complete',
        provides: 'Fictional gateway confirmation + cart-sync data model',
        grail_path: '../quests/payment-research/grail.md'
      }
    ],
    related_projects: ['atlas-portal', 'meridian-sync'],
    related_systems: ['payment-sync'],
    related_integrations: ['atlas-meridian-sync'],
    rds: [
      {
        slug: '1-atlas-portal',
        name: 'Atlas Portal -- Cart Sync',
        scope: 'atlas-portal',
        layer: 'backend',
        status: 'complete',
        path: 'rds/1-atlas-portal.md',
        created_at: NOW,
        updated_at: NOW
      }
    ],
    plans: [
      {
        slug: '1-atlas-portal-plan',
        name: 'Atlas Portal Cart Sync Implementation Plan',
        rd_slug: '1-atlas-portal',
        status: 'complete',
        path: 'plans/1-atlas-portal-plan.md',
        requirements: 5,
        created_at: NOW,
        updated_at: NOW
      }
    ],
    factory_runs: [
      {
        run_id: 'run-0142',
        plan_slug: '1-atlas-portal-plan',
        started_at: NOW,
        completed_at: LATER,
        status: 'completed',
        qc_status: 'clean',
        triage_status: 'clean',
        qc_report_path: 'factory-runs/run-0142/qc-report.md',
        triage_report_path: 'factory-runs/run-0142/triage-report.md',
        manual_test_suite_path: 'factory-runs/run-0142/e2e.md',
        manual_test_count: 2,
        diff_path: 'factory-runs/run-0142/DIFF.md'
      }
    ]
  })
  await writeMd(
    join(featureDir, 'frd.md'),
    '# FRD: Cart Sync\n\n**Status:** executed\n\n## Summary\n\nFictional feature syncing cart ' +
      'totals between atlas-portal and meridian-sync.\n\n## Research Dependencies\n\n' +
      '### Complete\n\n| Quest | Provides |\n|---|---|\n| payment-research | Fictional gateway ' +
      'confirmation + cart-sync data model |\n'
  )
  await writeMd(
    join(featureDir, 'rds', '1-atlas-portal.md'),
    '# RD: Atlas Portal -- Cart Sync\n\n**Feature:** cart-sync | **Scope:** atlas-portal\n\n' +
      '## Objective\n\nFictional requirements document for the store-read-layer fixture.'
  )
  await writeMd(
    join(featureDir, 'plans', '1-atlas-portal-plan.md'),
    '# Plan: Atlas Portal Cart Sync Implementation\n\n**Source RD:** 1-atlas-portal.md\n\n' +
      '## Implementation Order\n\n1. Fictional requirement one.\n2. Fictional requirement two.'
  )
  await writeMd(
    join(featureDir, 'factory-runs', 'run-0142', 'qc-report.md'),
    '# QC Report -- run-0142\n\n**Overall status:** clean\n\nNo findings.'
  )
  await writeMd(
    join(featureDir, 'factory-runs', 'run-0142', 'triage-report.md'),
    '# Triage Report -- run-0142\n\n**Overall status:** clean\n\nNothing to triage.'
  )
  await writeMd(
    join(featureDir, 'factory-runs', 'run-0142', 'e2e.md'),
    '# Manual Test Suite -- run-0142\n\n' +
      '### Test Case M-1\n\nSync a cart between atlas-portal and meridian-sync.\n\n' +
      '### Test Case M-2\n\nConfirm a component-less project still renders in the graph.'
  )
  await writeMd(
    join(featureDir, 'factory-runs', 'run-0142', 'DIFF.md'),
    '# Diff: dev-1-atlas-portal-plan vs main\n\n```diff\n+ fictional diff content\n```'
  )
}

async function genKnowledge(root: string): Promise<void> {
  const knowledgeDir = join(root, 'knowledge')

  await writeJson(join(knowledgeDir, 'projects.json'), {
    projects: [
      {
        id: 'atlas-portal',
        display_name: 'Atlas Portal',
        path: 'atlas-portal',
        branch: 'main',
        indexed_at: NOW,
        status: 'indexed',
        git_commit: 'a1b2c3d'
      },
      {
        id: 'meridian-sync',
        display_name: 'Meridian Sync',
        path: 'meridian-sync',
        branch: 'main',
        indexed_at: NOW,
        status: 'indexed',
        git_commit: 'e4f5a6b'
      },
      {
        id: 'helios-gateway',
        display_name: 'Helios Gateway',
        path: 'helios-gateway',
        branch: 'main',
        indexed_at: NOW,
        status: 'indexed',
        git_commit: 'c7d8e9f'
      }
    ]
  })

  // A migrated store: projects.json holds folder names, and the marker
  // records the pre-migration roots so no CLI touch re-migrates (and
  // rewrites) this tracked fixture.
  await writeJson(join(knowledgeDir, '.path-migration.json'), {
    version: 1,
    migrated_at: NOW,
    legacy_roots: {
      'atlas-portal': '/fictional/repos/atlas-portal',
      'meridian-sync': '/fictional/repos/meridian-sync',
      'helios-gateway': '/fictional/repos/helios-gateway'
    },
    git_remotes_captured: [],
    overrides_written: [],
    missing_locally: ['atlas-portal', 'meridian-sync', 'helios-gateway']
  })

  await writeJson(join(knowledgeDir, 'projects', 'atlas-portal', 'index.json'), {
    id: 'atlas-portal',
    name: 'Atlas Portal',
    description: 'Fictional customer-facing checkout portal.',
    branch: 'main',
    indexed_at: NOW,
    entry_point: 'src/main.ts',
    overview: 'Fictional overview of Atlas Portal.',
    tech_stack: 'TypeScript, React, fictional-framework',
    components: [
      { name: 'cart-service', type: 'service', technology: 'TypeScript', description: 'Cart totals service.' },
      { name: 'checkout-ui', type: 'frontend', technology: 'React', description: 'Checkout screens.' }
    ],
    systems: [
      {
        slug: 'payment-sync',
        name: 'Payment Sync',
        description: 'Syncs cart totals with the fictional payment gateway.',
        entry_points: ['src/main.ts', 'src/cart-service/index.ts']
      }
    ],
    files: ['src/main.ts', 'src/cart-service/index.ts', 'src/checkout-ui/index.tsx']
  })
  await writeMd(
    join(knowledgeDir, 'projects', 'atlas-portal', 'overview.md'),
    '# Atlas Portal\n\nFictional customer-facing checkout portal used as a store-read-layer fixture.'
  )
  await writeMd(
    join(knowledgeDir, 'projects', 'atlas-portal', 'tech-stack.md'),
    '# Tech Stack\n\n- TypeScript\n- React\n- fictional-framework'
  )
  await writeMd(
    join(knowledgeDir, 'projects', 'atlas-portal', 'code-map', 'index.md'),
    '# Code Map: Atlas Portal\n\n## Contents\n\n- [cart-service](cart-service/index.md)'
  )
  await writeMd(
    join(knowledgeDir, 'projects', 'atlas-portal', 'code-map', 'cart-service', 'index.md'),
    '# cart-service\n\nFictional cart totals service.'
  )
  await writeMd(
    join(knowledgeDir, 'projects', 'atlas-portal', 'systems', 'payment-sync.md'),
    '# System: Payment Sync\n\nSyncs cart totals with the fictional payment gateway on ' +
      '`cart.synced` webhook delivery.'
  )

  await writeJson(join(knowledgeDir, 'projects', 'meridian-sync', 'index.json'), {
    id: 'meridian-sync',
    name: 'Meridian Sync',
    description: 'Fictional inventory-to-cart reconciliation service.',
    branch: 'main',
    indexed_at: NOW,
    entry_point: 'src/index.ts',
    overview: 'Fictional overview of Meridian Sync.',
    tech_stack: 'Python, fictional-framework',
    components: [
      { name: 'reconciler', type: 'service', technology: 'Python', description: 'Reconciles inventory with cart totals.' }
    ],
    systems: [],
    files: ['src/index.ts']
  })
  await writeMd(
    join(knowledgeDir, 'projects', 'meridian-sync', 'overview.md'),
    '# Meridian Sync\n\nFictional inventory-to-cart reconciliation service.'
  )
  await writeMd(
    join(knowledgeDir, 'projects', 'meridian-sync', 'tech-stack.md'),
    '# Tech Stack\n\n- Python\n- fictional-framework'
  )
  await writeMd(
    join(knowledgeDir, 'projects', 'meridian-sync', 'code-map', 'index.md'),
    '# Code Map: Meridian Sync\n\nNo subdirectories indexed yet.'
  )

  // helios-gateway has no components, on purpose.
  await writeJson(join(knowledgeDir, 'projects', 'helios-gateway', 'index.json'), {
    id: 'helios-gateway',
    name: 'Helios Gateway',
    description: 'Fictional payment-gateway simulator; deliberately zero components.',
    branch: 'main',
    indexed_at: NOW,
    entry_point: '',
    overview: 'Fictional overview of Helios Gateway.',
    tech_stack: 'Go',
    components: [],
    systems: [],
    files: []
  })
  await writeMd(
    join(knowledgeDir, 'projects', 'helios-gateway', 'overview.md'),
    '# Helios Gateway\n\nFictional payment-gateway simulator. Zero components on purpose -- ' +
      'exercises the component_count uniform-node-size fallback.'
  )
  await writeMd(
    join(knowledgeDir, 'projects', 'helios-gateway', 'tech-stack.md'),
    '# Tech Stack\n\n- Go'
  )
  await writeMd(
    join(knowledgeDir, 'projects', 'helios-gateway', 'code-map', 'index.md'),
    '# Code Map: Helios Gateway\n\nNo subdirectories indexed yet.'
  )

  await writeJson(join(knowledgeDir, 'integrations', 'index.json'), {
    integrations: [
      {
        id: 'atlas-meridian-sync',
        name: 'Atlas <-> Meridian Cart Sync',
        description: 'Fictional REST integration reconciling cart totals between the two services.',
        type: 'rest_api',
        projects: ['atlas-portal', 'meridian-sync'],
        documented_at: NOW,
        status: 'active'
      }
    ]
  })
  await writeMd(
    join(knowledgeDir, 'integrations', 'atlas-meridian-sync.md'),
    '# Integration: Atlas <-> Meridian Cart Sync\n\nFictional REST call ' +
      '`POST /fictional/cart-sync` reconciling cart totals after a `cart.synced` webhook.'
  )
}

async function genFactory(root: string): Promise<void> {
  const runDir = join(root, 'factory', 'runs', 'run-0142')

  await writeJson(join(runDir, 'run-state.json'), {
    run_id: 'run-0142',
    status: 'completed',
    phase: 'triaging',
    model: 'default',
    project_name: 'atlas-portal',
    project_root: '/fictional/repos/atlas-portal',
    worktree_path: '/fictional/trees/atlas-portal-0142',
    plan_path:
      '/fictional/.cfab/planning/epics/checkout-v2/features/cart-sync/plans/1-atlas-portal-plan.md',
    base_branch: 'main',
    dev_branch: 'dev-1-atlas-portal-plan',
    started_at: NOW,
    completed_at: LATER,
    total_cost_usd: 4.21,
    requirements_completed: 5,
    requirements_total: 5,
    qc_status: 'clean',
    triage_status: 'clean',
    phase_timings: {
      init: { started_at: NOW, elapsed_ms: 60000, cost_usd: 0.1 },
      executing: { started_at: NOW, elapsed_ms: 1800000, cost_usd: 2.5 },
      qc: { started_at: NOW, elapsed_ms: 600000, cost_usd: 0.9 },
      triaging: { started_at: NOW, elapsed_ms: 300000, cost_usd: 0.71 }
    },
    pid: null,
    last_seq: 0,
    source: 'cli',
    last_heartbeat_at: LATER
  })
  await writeMd(join(runDir, 'qc-report.md'), '# QC Report -- run-0142\n\n**Overall status:** clean\n\nNo findings.')
  await writeMd(
    join(runDir, 'triage-report.md'),
    '# Triage Report -- run-0142\n\n**Overall status:** clean\n\nNothing to triage.'
  )
  await writeMd(
    join(runDir, 'e2e.md'),
    '# Manual Test Suite -- run-0142\n\n### Test Case M-1\n\nSync a cart between atlas-portal ' +
      'and meridian-sync.\n\n### Test Case M-2\n\nConfirm a component-less project still ' +
      'renders in the graph.'
  )
  await writeMd(
    join(runDir, 'diff.html'),
    '<!DOCTYPE html>\n<html><head><title>Diff: dev-1-atlas-portal-plan vs main</title></head>' +
      '<body><p>Fictional rendered diff.</p></body></html>'
  )
}

const PNG_GREEN = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAACAAAAAUCAIAAABj86gYAAAAIElEQVR42mPQqzWiKWIYtWDUglELRi0YtWDUglELiEEA7Tcon7AGecEAAAAASUVORK5CYII=',
  'base64'
)
const PNG_RED = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAACAAAAAUCAIAAABj86gYAAAAIElEQVR42mM4pqFBU8QwasGoBaMWjFowasGoBaMWEIMAkvm3H4iGhf0AAAAASUVORK5CYII=',
  'base64'
)
const PNG_BLUE = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAACAAAAAUCAIAAABj86gYAAAAIElEQVR42mOQi9pCU8QwasGoBaMWjFowasGoBaMWEIMAAwvuHzoQ5KIAAAAASUVORK5CYII=',
  'base64'
)

const T0 = '2026-08-01T09:00:00Z'
const T1 = '2026-08-01T11:30:00Z'
const T2 = '2026-08-04T10:00:00Z'
const T3 = '2026-08-04T13:45:00Z'
const T4 = '2026-08-06T08:15:00Z'
const T5 = '2026-08-06T12:40:00Z'
const T6 = '2026-08-07T16:20:00Z'

const EPIC = 'checkout-v2'
const PLAN_ROOT = '/fictional/.cfab/planning/epics/checkout-v2/features'

interface ClosedLoopFeature {
  slug: string
  name: string
  status: string
  type: 'standard' | 'dev_frd'
  executed?: boolean
  withPlan: boolean
}

const CLOSED_LOOP_FEATURES: readonly ClosedLoopFeature[] = [
  { slug: 'cart-promotions', name: 'Cart Promotions', status: 'complete', type: 'standard', withPlan: true },
  { slug: 'cart-gift-cards', name: 'Cart Gift Cards', status: 'complete', type: 'standard', withPlan: true },
  { slug: 'cart-tax-rules', name: 'Cart Tax Rules', status: 'executed', type: 'standard', executed: true, withPlan: true },
  { slug: 'cart-wishlist', name: 'Cart Wishlist', status: 'complete', type: 'standard', withPlan: true },
  { slug: 'cart-notes-dev', name: 'Cart Notes (dev)', status: 'dev_frd', type: 'dev_frd', withPlan: false },
  { slug: 'cart-export-dev', name: 'Cart Export (dev)', status: 'executed', type: 'dev_frd', withPlan: false }
]

function planSlug(feature: string): string {
  return `1-${feature}-plan`
}

function rdSlug(feature: string): string {
  return `1-${feature}`
}

function planPathOf(feature: string): string {
  return `${PLAN_ROOT}/${feature}/plans/${planSlug(feature)}.md`
}

function featureDirOf(root: string, feature: string): string {
  return join(root, 'planning', 'epics', EPIC, 'features', feature)
}

function sha256(data: Buffer | string): string {
  return createHash('sha256').update(data).digest('hex')
}

const TRACK_1 = { id: 'track-1', label: 'Staging (shared)', values: { BASE_URL: 'https://atlas.example.test', TENANT: 'demo' } }
const TRACK_2 = { id: 'track-2', label: 'Preview (per branch)', values: { BASE_URL: 'https://preview.atlas.example.test', TENANT: 'qa' } }

function recommendation(action: string, others: string[], by: string, byRole: string, extra: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    action,
    confidence: 'high',
    why: `The fictional ${action} keeps the cart total consistent with the receipt.`,
    alternatives: others.map((other) => ({ action: other, means: `Choosing ${other} leaves the fictional behaviour as it is.` })),
    would_change: 'The promotion total shown at checkout.',
    evidence: [{ ref: 'src/cart/promotions.ts:42', note: 'The discount is applied twice.' }],
    by,
    by_role: byRole,
    source: 'factory',
    ...extra
  }
}

function checkRecord(verdict: string, origin: string, impact: string): Record<string, unknown> {
  return {
    verdict,
    origin,
    impact,
    confidence: 'high',
    evidence: [{ ref: 'src/cart/promotions.ts:42', note: 'Reproduced with a two-item cart.' }],
    checker: 'checker M-1'
  }
}

function finding(fields: Record<string, unknown>): Record<string, unknown> {
  return {
    stage: 'qc',
    kind: 'finding',
    location: { path: 'src/cart/promotions.ts', line: 42, end_line: 48 },
    description: 'A fictional defect in the promotion engine.',
    found_by: ['lens-A'],
    lens_impact_guess: 'high',
    check: checkRecord('real', 'new', 'high'),
    decision_type: null,
    routed_from: null,
    marks: [],
    recommendation: null,
    if_unfixed: null,
    triage: null,
    outcome: null,
    ...fields
  }
}

function findingsDocument(runId: string): Record<string, unknown> {
  return {
    schema_version: 1,
    run_id: runId,
    written_at: T3,
    stages: { qc: T2, contract: T2, triage: T3, testing: T3 },
    qc: {
      qc_status: 'warnings',
      lens_waves: 1,
      sweep: { ran: false, reason: 'no cross_check model configured' },
      agents: [
        { agent: 'lens-A', kind: 'lens', wave: 1, reported: 5, merged: 4, real: 3, rejected: 1 },
        { agent: 'lens-B', kind: 'lens', wave: 1, reported: 3, merged: 2, real: 2, rejected: 0 }
      ],
      checks: [
        { check: 'lint', status: 'pass', command: 'npm run lint', new_failures: [], pre_existing_failures: [], base_rerun: 'not_needed' },
        { check: 'type_check', status: 'fail', command: 'npm run typecheck', new_failures: ['src/cart/promotions.ts:12'], pre_existing_failures: [], base_rerun: 'differs' }
      ],
      traceability: [{ requirement: '1', status: 'met', evidence: 'src/cart/promotions.ts:10', gaps: [] }]
    },
    triage: {
      triage_status: 'partial',
      self_check: { ran: true, reason: null, agents: [{ agent: 'lens-A', kind: 'lens', wave: 1, reported: 1, merged: 1, real: 0, rejected: 1 }] }
    },
    testing: {
      self_checks: [{ round: 1, ran: true, reason: null, agents: [{ agent: 'lens-C', kind: 'lens', wave: 1, reported: 2, merged: 1, real: 1, rejected: 0 }] }],
      rounds: [{ round: 1, cases: [{ case: 'M-2', qc_finding: 'F-1', commits: ['a1b2c3d'] }] }]
    },
    items: [
      finding({
        id: 'F-1', key: 'M-1', title: 'Discount applied twice on bundles', rule: 'R2', route: 'triage',
        if_unfixed: recommendation('fix', ['accept', 'defer'], 'checker M-1', 'checker'),
        triage: { status: 'fixed', commits: ['a1b2c3d'], note: 'Applied the discount once per bundle.' },
        outcome: { value: 'fixed-by-triage', at: T3, by: 'finalize', note: null }
      }),
      finding({
        id: 'F-2', key: 'M-2', title: 'Rounding follows the written rule but loses a cent', rule: 'R8', route: 'triage',
        check: checkRecord('real', 'rd-required', 'high'), marks: ['rd-amendment'],
        if_unfixed: recommendation('fix', ['accept', 'defer'], 'checker M-2', 'checker'),
        triage: { status: 'fixed', commits: ['b2c3d4e'], note: 'Rounds half up at the line total.' },
        outcome: { value: 'fixed-by-triage', at: T3, by: 'finalize', note: null }
      }),
      finding({
        id: 'F-3', key: 'M-3', title: 'Unused import in the promotion list', rule: 'unchecked-low', route: 'minor',
        lens_impact_guess: 'low', check: null, marks: ['unchecked']
      }),
      finding({
        id: 'F-4', key: 'M-4', title: 'Slow promotion lookup', rule: 'R5', route: 'minor',
        check: checkRecord('real', 'pre-existing', 'low'), marks: ['pre-existing']
      }),
      finding({
        id: 'B-1', key: 'M-5', title: 'Promotion cache never expires', rule: 'R4', route: 'backlog', decision_type: 'backlog',
        check: checkRecord('real', 'pre-existing', 'high'),
        recommendation: recommendation('file', ['dismiss'], 'checker M-5', 'checker', { priority: 'P2' })
      }),
      finding({
        id: 'F-5', key: 'M-6', title: 'Stacking rule contradicts the pricing page', rule: 'R6', route: 'decision', decision_type: 'rd-conflict',
        check: checkRecord('real', 'rd-required', 'medium'),
        recommendation: { ...recommendation('accept', ['fix', 'defer'], 'checker M-6', 'checker'), confidence: 'low', would_change: undefined, missing_information: 'Which page wins when they disagree.' },
        outcome: { value: 'accepted', at: T4, by: 'review', note: 'Keep the RD rule.' }
      }),
      {
        id: 'F-6', key: 'S-1', stage: 'qc', kind: 'scope', title: 'Reformatted the shipping module', location: { path: 'src/shipping/index.ts', line: null, end_line: null },
        description: 'Whitespace-only changes outside the plan.', found_by: [], lens_impact_guess: null, check: null,
        rule: 'scope-contested', route: 'decision', decision_type: 'scope', routed_from: null, marks: [], qc_advice: 'remove', touched_by: ['F-1'],
        recommendation: recommendation('remove', ['keep'], 'scope-checker S-1', 'scope-checker'), if_unfixed: null, triage: null, outcome: null
      },
      {
        id: 'F-7', key: 'S-2', stage: 'qc', kind: 'scope', title: 'Added a promotion fixture', location: { path: 'tests/fixtures/promo.json', line: null, end_line: null },
        description: 'A test fixture the plan did not name.', found_by: [], lens_impact_guess: null, check: null,
        rule: 'scope-accepted', route: 'audit', decision_type: null, routed_from: null, marks: ['accepted-automatically'], qc_advice: 'keep', touched_by: [],
        recommendation: null, if_unfixed: null, triage: null, outcome: null
      },
      {
        id: 'F-8', key: 'C-1', stage: 'contract', kind: 'contract', title: 'Dispute on R1-T2', location: { path: 'tests/promotions.test.ts', line: 20, end_line: null },
        description: 'The stub pins a total the RD rounds differently.', found_by: [], lens_impact_guess: null, check: null,
        rule: 'contract', route: 'decision', decision_type: 'contract', routed_from: null, marks: [], contract_ref: { type: 'dispute', stub_id: 'R1-T2' },
        recommendation: recommendation('accept', ['fix', 'defer'], 'contract-checker C-1', 'contract-checker'), if_unfixed: null, triage: null, outcome: null
      },
      {
        id: 'F-9', key: 'K-1', stage: 'qc', kind: 'check_failure', title: 'type_check: src/cart/promotions.ts:12', location: { path: 'src/cart/promotions.ts', line: 12, end_line: null },
        description: 'A new type error.', found_by: [], lens_impact_guess: null, check: null,
        rule: 'check-new', route: 'decision', decision_type: 'unresolved', routed_from: 'triage', marks: [],
        recommendation: recommendation('defer', ['fix', 'accept'], 'unresolved-checker K-1', 'unresolved-checker'), if_unfixed: null,
        triage: { status: 'attempted_unsuccessful', commits: [], note: 'The type comes from a generated client.' },
        outcome: { value: 'superseded', at: T4, by: 'review', note: 'A later run replaced the client.' }
      },
      finding({
        id: 'F-10', key: 'M-7', title: 'Claimed race in the promotion cache', rule: 'R1', route: 'audit',
        check: checkRecord('rejected', 'new', 'medium')
      }),
      finding({
        id: 'F-11', key: 'M-1', stage: 'testing', round: 1, title: 'Gift message lost on promotion change', rule: 'R2', route: 'triage',
        found_by: ['lens-C'], if_unfixed: recommendation('fix', ['accept', 'defer'], 'checker M-1', 'checker'),
        testing: { status: 'fixed', commits: ['c3d4e5f'], note: 'Kept the message across recalculation.', round: 1 },
        outcome: { value: 'fixed-in-testing', at: T3, by: 'finalize', note: null }
      })
    ]
  }
}

interface EvidenceFile {
  caseId: string
  name: string
  kind: 'screenshot' | 'observation' | 'log'
  caption: string
  pass?: number
  rerun?: number
  data: Buffer
}

function evidenceFiles(): EvidenceFile[] {
  const text = (body: string): Buffer => Buffer.from(`${body}\n`, 'utf-8')
  return [
    { caseId: 'M-1', name: 'p1-01-total-wrong.png', kind: 'screenshot', caption: 'total wrong', pass: 1, data: PNG_RED },
    { caseId: 'M-1', name: 'p1-02-observation.txt', kind: 'observation', caption: 'observation', pass: 1, data: text('The total showed 18.00 where 16.00 was expected.') },
    { caseId: 'M-1', name: 'r1-01-total-still-wrong.png', kind: 'screenshot', caption: 'total still wrong', rerun: 1, data: PNG_RED },
    { caseId: 'M-1', name: 'r2-01-total-right.png', kind: 'screenshot', caption: 'total right', rerun: 2, data: PNG_GREEN },
    { caseId: 'M-2', name: 'p1-01-message-lost.png', kind: 'screenshot', caption: 'message lost', pass: 1, data: PNG_RED },
    { caseId: 'M-2', name: 'p2-01-message-kept.png', kind: 'screenshot', caption: 'message kept', pass: 2, data: PNG_GREEN },
    { caseId: 'M-3', name: 'p1-01-badge.png', kind: 'screenshot', caption: 'badge', pass: 1, data: PNG_GREEN },
    { caseId: 'M-4', name: 'p1-01-spinner.png', kind: 'screenshot', caption: 'spinner', pass: 1, data: PNG_BLUE },
    { caseId: 'M-4', name: 'p1-02-console.txt', kind: 'log', caption: 'console', pass: 1, data: text('warn: promotion request retried once') },
    { caseId: 'M-7', name: 'p1-01-printed-receipt.png', kind: 'screenshot', caption: 'printed receipt', pass: 1, data: PNG_BLUE }
  ]
}

async function writeEvidence(folder: string, runId: string): Promise<void> {
  const entries = []
  for (const file of evidenceFiles()) {
    const path = `evidence/${file.caseId}/${file.name}`
    await writeBytes(join(folder, path), file.data)
    entries.push({
      case: file.caseId,
      path,
      kind: file.kind,
      caption: file.caption,
      ...(file.rerun !== undefined ? { rerun: file.rerun } : { pass: file.pass }),
      source: file.rerun !== undefined ? 'review' : 'factory',
      bytes: file.data.length,
      sha256: sha256(file.data)
    })
  }
  // An index entry with no file on disk, so the viewer's "missing" state has a case.
  entries.push({ case: 'M-6', path: 'evidence/M-6/p1-01-not-copied.png', kind: 'screenshot', caption: 'not copied', pass: 1, source: 'factory', bytes: 2048, sha256: sha256('not copied') })
  await writeJson(join(folder, 'evidence', 'index.json'), { schema_version: 1, run_id: runId, written_at: T3, entries })
}

function resultsDocument(runId: string, track: { id: string; label: string; values: Record<string, string> }): Record<string, unknown> {
  return {
    schema_version: 1,
    run_id: runId,
    written_at: T3,
    track,
    status: 'failing',
    status_reason: null,
    lock: { sha256: sha256('fictional e2e.md'), intact: false, violations: [{ case: 'M-6', change: 'changed' }] },
    test_paths: ['e2e/'],
    passes: [
      { pass: 1, stage: 'initial', kind: 'full', cases: ['M-1', 'M-2', 'M-3', 'M-4', 'M-5', 'M-6', 'M-7'], head: 'a1b2c3d', deployed: true, started_at: T2, ended_at: T2 },
      { pass: 2, stage: 'round-1', kind: 'targeted', cases: ['M-1', 'M-2'], head: 'c3d4e5f', deployed: true, started_at: T3, ended_at: T3 }
    ],
    rounds: [{ round: 1, fix_commits: ['c3d4e5f'], targeted: ['M-1', 'M-2'], progress: true, case_findings: { 'M-2': 'F-11' }, commit_violations: [] }],
    cases: [
      {
        id: 'M-1', title: 'Bundle discount totals', requirements: ['R1', 'R2'], priority: 'P0', human_only: null, obsolete: false,
        result: 'fail', failure_class: 'disputed-expectation', fixed_in_round: null, observed: 'The total showed 18.00.',
        evidence: ['evidence/M-1/p1-01-total-wrong.png', 'evidence/M-1/p1-02-observation.txt'], deferred: null,
        test_repair: { note: 'Waited for the recalculation before reading.', commits: ['d4e5f6a'], check: { verdict: 'confirmed', by: 'test-checker M-1', why: 'The read raced the recalculation.' } },
        item: 'T-1',
        history: [{ pass: 1, result: 'fail', failure_class: 'product-bug', observed: 'The total showed 20.00.', evidence: ['evidence/M-1/p1-01-total-wrong.png'] }]
      },
      {
        id: 'M-2', title: 'Gift message survives a promotion change', requirements: ['R3'], priority: 'P1', human_only: null, obsolete: false,
        result: 'pass', failure_class: null, fixed_in_round: 1, observed: 'The message stayed.', evidence: ['evidence/M-2/p2-01-message-kept.png'],
        deferred: null, test_repair: null, item: null,
        history: [{ pass: 1, result: 'fail', failure_class: 'product-bug', observed: 'The message was cleared.', evidence: ['evidence/M-2/p1-01-message-lost.png'] }]
      },
      {
        id: 'M-3', title: 'Promotion badge shows on eligible items', requirements: ['R1'], priority: 'P2', human_only: null, obsolete: false,
        result: 'pass', failure_class: null, fixed_in_round: null, observed: 'The badge showed.', evidence: ['evidence/M-3/p1-01-badge.png'],
        deferred: null, test_repair: null, item: null, history: []
      },
      {
        id: 'M-4', title: 'Promotion list loads on a slow network', requirements: ['R4'], priority: 'P2', human_only: null, obsolete: false,
        result: 'flaky', failure_class: 'flaky', fixed_in_round: null, observed: 'Passed on the second try.', evidence: ['evidence/M-4/p1-01-spinner.png', 'evidence/M-4/p1-02-console.txt'],
        deferred: null, test_repair: null, item: null, history: []
      },
      {
        id: 'M-5', title: 'Promotion applies in the partner store', requirements: ['R5'], priority: 'P1', human_only: null, obsolete: false,
        result: 'deferred', failure_class: 'cannot-run', fixed_in_round: null, observed: null, evidence: [],
        deferred: { reason: 'The partner store is not reachable from the track.', human_action: 'Check it on the partner sandbox.' },
        test_repair: null, item: 'T-2', history: []
      },
      {
        id: 'M-6', title: 'Legacy coupon field', requirements: ['R6'], priority: 'P2', human_only: null, obsolete: true,
        result: 'obsolete', failure_class: null, fixed_in_round: null, observed: null, evidence: [], deferred: null, test_repair: null, item: null, history: []
      },
      {
        id: 'M-7', title: 'Printed receipt lists the promotion', requirements: ['R2'], priority: 'P2', human_only: 'needs a physical printer', obsolete: false,
        result: 'human-only', failure_class: null, fixed_in_round: null, observed: null, evidence: ['evidence/M-7/p1-01-printed-receipt.png'],
        deferred: null, test_repair: null, item: null, history: []
      }
    ],
    items: [
      { id: 'T-1', kind: 'expectation-dispute', case: 'M-1', title: 'The expected total ignores the bundle rule', description: 'The case expects 16.00; the plan says bundles cap at 18.00.', recommendation: recommendation('amend', ['fix', 'defer'], 'dispute-checker M-1', 'dispute-checker'), outcome: null },
      { id: 'T-2', kind: 'failing-case', case: 'M-5', title: 'Partner store not covered', description: 'The case could not run on this track.', recommendation: recommendation('defer', ['fix', 'waive'], 'failing-case-checker M-5', 'failing-case-checker'), outcome: null }
    ],
    counts: { pass: 1, fixed: 1, fail: 1, flaky: 1, deferred: 1, human_only: 1, obsolete: 1 },
    commit_violations: []
  }
}

function rerunsDocument(runId: string): Record<string, unknown> {
  return {
    schema_version: 1,
    run_id: runId,
    reruns: [
      { rerun: 1, at: T4, track: { id: TRACK_1.id, label: TRACK_1.label }, head: 'e5f6a7b', cases: [{ id: 'M-1', result: 'fail', failure_class: 'product-bug', observed: 'Still 18.00.', evidence: ['evidence/M-1/r1-01-total-still-wrong.png'] }] },
      { rerun: 2, at: T5, track: { id: TRACK_1.id, label: TRACK_1.label }, head: 'f6a7b8c', cases: [{ id: 'M-1', result: 'pass', failure_class: null, observed: 'Shows 16.00.', evidence: ['evidence/M-1/r2-01-total-right.png'] }] }
    ]
  }
}

const TEST_REPORT = [
  '# Test Report: RUN_ID',
  '',
  '**Test verdict:** failing',
  '',
  '- **Reason:** none',
  '- **Track:** Staging (shared) (`track-1`)',
  '- **Rounds used:** 1',
  '',
  '| Result | Cases |',
  '|---|---|',
  '| Passed | 1 |',
  '| Passed after fixes | 1 |',
  '| Failing | 1 |',
  '| Flaky | 1 |',
  '| Deferred | 1 |',
  '| Human-only | 1 |',
  '| Obsolete | 1 |',
  '',
  '## Failing cases',
  '',
  '- **M-1** Bundle discount totals (P0; requirements R1, R2)',
  '  - Failure class: disputed-expectation',
  '  - Tried:',
  '    - pass 1 (fail): The total showed 20.00.',
  '    - pass 2 (fail): The total showed 18.00.',
  '  - Evidence: `evidence/M-1/p1-01-total-wrong.png`, `evidence/M-1/p1-02-observation.txt`',
  '  - T-1 expectation-dispute: The expected total ignores the bundle rule — recommendation **amend** (high): The fictional amend keeps the cart total consistent with the receipt.',
  '',
  '## Fixed cases',
  '',
  '- **M-2** Gift message survives a promotion change (P1; requirements R3)',
  '  - Fixed in round 1',
  '  - Before: The message was cleared.',
  '  - After: The message stayed.',
  '  - Evidence: `evidence/M-2/p2-01-message-kept.png`',
  '',
  '## Passed cases',
  '',
  '- **M-3** Promotion badge shows on eligible items (P2; requirements R1)',
  '  - Observed: The badge showed.',
  '  - Evidence: `evidence/M-3/p1-01-badge.png`',
  '',
  '## Flaky cases',
  '',
  '- **M-4** Promotion list loads on a slow network (P2; requirements R4)',
  '  - Observed: Passed on the second try.',
  '  - Evidence: `evidence/M-4/p1-01-spinner.png`, `evidence/M-4/p1-02-console.txt`',
  '',
  '## Deferred and human-only cases',
  '',
  '- **M-5** Promotion applies in the partner store (P1; requirements R5)',
  '  - deferred: The partner store is not reachable from the track.; human action: Check it on the partner sandbox.',
  '- **M-6** Legacy coupon field (P2; requirements R6)',
  '  - obsolete',
  '- **M-7** Printed receipt lists the promotion (P2; requirements R2)',
  '  - human-only: needs a physical printer',
  '  - Evidence: `evidence/M-7/p1-01-printed-receipt.png`',
  '',
  '## Disputed expectations',
  '',
  '- **M-1**',
  '  - T-1 expectation-dispute: The expected total ignores the bundle rule — recommendation **amend** (high): The fictional amend keeps the cart total consistent with the receipt.',
  '',
  '## Fix rounds',
  '',
  '### Round 1',
  '',
  '- **Commits:** `c3d4e5f`',
  '- **Targeted:** M-1, M-2',
  '- **Progress:** yes',
  '- **Self-check:**',
  '',
  '- No finding'
].join('\n')

const REVIEW_CHECKLIST = '# Review Checklist\n\n- [x] Read the test report\n- [x] Checked the waived cases\n- [ ] Filed the backlog proposal'
const BACKLOG_HANDOFF = '# Backlog Hand-off\n\n- B-1 Promotion cache never expires (P2): file against the cart service.'

async function writeTestingArtifacts(folder: string, runId: string): Promise<void> {
  await writeJson(join(folder, 'e2e-results.json'), resultsDocument(runId, TRACK_1))
  await writeJson(join(folder, 'review-reruns.json'), rerunsDocument(runId))
  await writeMd(join(folder, 'test-report.md'), TEST_REPORT.replace('RUN_ID', runId))
  await writeEvidence(folder, runId)
}

function artifactsMap(names: readonly string[]): Record<string, { path: string; kind: string }> {
  const kinds: Record<string, string> = {
    'run-state.json': 'run_state', 'project.json': 'project', 'progress.md': 'progress', 'test-contract.md': 'test_contract',
    'qc-report.md': 'qc_report', 'findings.json': 'findings', 'triage-report.md': 'triage_report', 'e2e.md': 'manual_tests',
    'DIFF.md': 'diff_markdown', 'diff.html': 'diff_html', 'run-metrics.json': 'run_metrics', 'e2e-results.json': 'e2e_results',
    'test-report.md': 'test_report', 'review-checklist.md': 'review_checklist', 'review-reruns.json': 'review_reruns',
    'backlog-handoff.md': 'backlog_handoff', 'evidence/': 'evidence_dir', 'evidence/index.json': 'evidence_index'
  }
  return Object.fromEntries(names.map((name) => [name, { path: name, kind: kinds[name] ?? 'other' }]))
}

interface RunSpec {
  id: string
  status?: string
  phase: string
  feature: string
  slugs: boolean
  startedAt: string
  completedAt: string | null
  extra: Record<string, unknown>
  files: Record<string, string>
}

function runState(spec: RunSpec): Record<string, unknown> {
  const state: Record<string, unknown> = {
    run_id: spec.id,
    ...(spec.status !== undefined ? { status: spec.status } : {}),
    phase: spec.phase,
    model: 'default',
    project_name: 'atlas-portal',
    project_root: '/fictional/repos/atlas-portal',
    worktree_path: `/fictional/trees/atlas-portal-${spec.id.slice(4)}`,
    plan_path: planPathOf(spec.feature),
    base_branch: 'main',
    dev_branch: `dev-${spec.feature}`,
    started_at: spec.startedAt,
    completed_at: spec.completedAt,
    total_cost_usd: 0,
    pid: null,
    last_seq: 0,
    source: 'cli',
    last_heartbeat_at: spec.completedAt ?? spec.startedAt,
    requirements: [
      { id: 1, title: 'Promotion engine', status: 'complete' },
      { id: 2, title: 'Promotion display', status: spec.completedAt ? 'complete' : 'in_progress' }
    ]
  }
  if (spec.slugs) {
    state.pipeline_version = 'v2'
    state.deploy_commit = '0a1b2c3'
    state.epic_slug = EPIC
    state.feature_slug = spec.feature
    state.rd_slug = rdSlug(spec.feature)
  }
  return { ...state, ...spec.extra }
}

const STANDARD_REPORTS: Record<string, string> = {
  'qc-report.md': '# QC Report\n\n**Overall status:** warnings\n\nSee findings.json.',
  'triage-report.md': '# Triage Report\n\n**Overall status:** partial\n\nOne item needs a decision.',
  'e2e.md': '# Manual Test Plan\n\n### Test Case M-1\n\nApply a bundle promotion and read the total.\n\n### Test Case M-2\n\nChange the promotion and check the gift message.',
  'DIFF.md': '# Diff: dev branch vs main\n\n```diff\n+ fictional promotion change\n```'
}

const PHASE_TIMINGS_FOUR = {
  init: { started_at: T0, elapsed_ms: 60000, cost_usd: 0.12 },
  executing: { started_at: T0, elapsed_ms: 1500000, cost_usd: 2.4 },
  qc: { started_at: T0, elapsed_ms: 540000, cost_usd: 1.1 },
  triaging: { started_at: T0, elapsed_ms: 300000, cost_usd: 0.6 }
}

const PHASE_TIMINGS_SIX = {
  init: { started_at: T2, elapsed_ms: 45000, cost_usd: 0.1 },
  stub_author: { started_at: T2, elapsed_ms: 240000, cost_usd: 0.35 },
  executing: { started_at: T2, elapsed_ms: 1800000, cost_usd: 2.75 },
  qc: { started_at: T2, elapsed_ms: 660000, cost_usd: 1.2 },
  triaging: { started_at: T2, elapsed_ms: 420000, cost_usd: 0.8 },
  testing: { started_at: T3, elapsed_ms: 1260000, cost_usd: 1.05 }
}

function runSpecs(): RunSpec[] {
  const pause = {
    step: 'reach', stage: 'initial', reason: 'The staging host does not answer.',
    error: 'GET https://atlas.example.test timed out after 30s', tried: 'Waited one minute and retried the request.',
    check: 'Is the staging VPN connected?', paused_at: T5
  }
  return [
    { id: 'run-0143', status: 'bogus', phase: 'qc', feature: 'cart-promotions', slugs: true, startedAt: T0, completedAt: null, extra: {}, files: {} },
    { id: 'run-0144', phase: 'executing', feature: 'cart-promotions', slugs: true, startedAt: T0, completedAt: null, extra: {}, files: {} },
    { id: 'run-0145', status: 'running', phase: 'executing', feature: 'cart-promotions', slugs: true, startedAt: T4, completedAt: null, extra: {}, files: {} },
    {
      id: 'run-0146', status: 'completed', phase: 'triaging', feature: 'cart-tax-rules', slugs: true, startedAt: T0, completedAt: T1,
      extra: {
        total_cost_usd: 4.22,
        qc_status: 'warnings', triage_status: 'partial', phase_timings: PHASE_TIMINGS_FOUR,
        test_status: 'n/a', test_status_reason: 'disabled in test config',
        test_contract: { status: 'not_applicable', reason: 'no_unit_tests_declared', sha256: null, stub_count: 0, marker_stub_count: null, stub_ids: [], category_counts: {}, duplicate_ids: [], author_attempts: 0, locked_at: null },
        models: { client: 'claude', config: 'default', config_found: true, tiers: { primary: 'default', lens: 'default', verify: 'default', cross_check: null }, lens_waves: 1, cross_check_enabled: false, effort: { init: null, stub_author: null, execute: 'high', qc: 'high', triage: null, contract_checker: null, tester: null, fixer: null } },
        artifacts: artifactsMap(['run-state.json', 'progress.md', 'qc-report.md', 'findings.json', 'triage-report.md', 'e2e.md', 'DIFF.md', 'lens-notes.txt', 'orchestrator.log'])
      },
      files: { ...STANDARD_REPORTS, 'progress.md': '# Implementation Progress\n', 'lens-notes.txt': 'Fictional lens scratch notes.', 'orchestrator.log': 'fictional orchestrator log line' }
    },
    {
      id: 'run-0147', status: 'running', phase: 'testing', feature: 'cart-promotions', slugs: true, startedAt: T5, completedAt: null,
      extra: {
        test_track: TRACK_2,
        testing: { status: 'running', stage: 'round-2', step: 'deploy', rounds_used: 1, last_deploy_head: 'c3d4e5f', placed_files: ['config/test-env.json'], e2e_lock: null, pauses: [], started_at: T5, ended_at: null },
        testing_pause: null
      },
      files: {}
    },
    {
      id: 'run-0148', status: 'running', phase: 'testing', feature: 'cart-promotions', slugs: true, startedAt: T4, completedAt: null,
      extra: {
        test_track: TRACK_1,
        testing: { status: 'running', stage: 'initial', step: 'reach', rounds_used: 0, last_deploy_head: 'a1b2c3d', placed_files: ['config/test-env.json'], e2e_lock: null, pauses: [], started_at: T4, ended_at: null },
        testing_pause: pause
      },
      files: {}
    },
    {
      id: 'run-0149', status: 'completed', phase: 'testing', feature: 'cart-gift-cards', slugs: true, startedAt: T2, completedAt: T3,
      extra: {
        total_cost_usd: 3.5,
        qc_status: 'clean', triage_status: 'clean',
        test_status: 'not_run', test_status_reason: 'skipped at an environment pause', test_track: TRACK_1,
        testing: {
          status: 'done', stage: 'end', step: 'done', rounds_used: 0, last_deploy_head: 'a1b2c3d', placed_files: [], e2e_lock: null,
          pauses: [
            { ...pause, paused_at: T2, cleared_at: '2026-08-04T10:20:00Z', action: 'resume' },
            { ...pause, step: 'deploy', reason: 'The deploy job failed twice.', paused_at: '2026-08-04T11:00:00Z', cleared_at: '2026-08-04T11:30:00Z', action: 'skip' }
          ],
          started_at: T2, ended_at: T3
        },
        testing_pause: null
      },
      files: { 'qc-report.md': STANDARD_REPORTS['qc-report.md'], 'e2e.md': STANDARD_REPORTS['e2e.md'] }
    },
    {
      id: 'run-0150', status: 'completed', phase: 'testing', feature: 'cart-promotions', slugs: true, startedAt: T2, completedAt: T3,
      extra: {
        total_cost_usd: 6.25,
        qc_status: 'warnings', triage_status: 'partial', phase_timings: PHASE_TIMINGS_SIX,
        test_status: 'failing', test_status_reason: null, test_track: TRACK_1,
        test_contract: { status: 'locked', reason: null, sha256: sha256('fictional contract'), stub_count: 4, marker_stub_count: 4, stub_ids: ['R1-T1', 'R1-T2', 'R2-T1', 'R2-T2'], category_counts: { happy_path: 2, edge: 1, error_path: 1 }, duplicate_ids: [], author_attempts: 0, locked_at: T2 },
        testing: { status: 'done', stage: 'end', step: 'done', rounds_used: 1, last_deploy_head: 'c3d4e5f', placed_files: [], e2e_lock: null, pauses: [], started_at: T2, ended_at: T3 },
        testing_pause: null,
        artifacts: artifactsMap(['run-state.json', 'progress.md', 'test-contract.md', 'qc-report.md', 'findings.json', 'triage-report.md', 'e2e.md', 'DIFF.md', 'run-metrics.json', 'e2e-results.json', 'test-report.md', 'review-reruns.json', 'evidence/', 'evidence/index.json'])
      },
      files: { ...STANDARD_REPORTS, 'progress.md': '# Implementation Progress\n', 'test-contract.md': '# Test Contract\n\n## Requirement 1\n\n- R1-T1 applies one discount per bundle' }
    },
    {
      id: 'run-0151', status: 'completed', phase: 'triaging', feature: 'cart-promotions', slugs: false, startedAt: T0, completedAt: T1,
      extra: { pipeline_version: 'v1', qc_status: 'clean', triage_status: 'clean', total_cost_usd: 3.1 },
      files: { 'qc-report.md': STANDARD_REPORTS['qc-report.md'], 'triage-report.md': STANDARD_REPORTS['triage-report.md'] }
    },
    {
      id: 'run-0152', status: 'completed', phase: 'complete', feature: 'cart-promotions', slugs: true, startedAt: T0, completedAt: T1,
      extra: { pipeline_version: 'v9', qc_status: 'clean', triage_status: 'clean', artifacts: artifactsMap(['run-state.json', 'qc-report.md', 'DIFF.md']) },
      files: { 'qc-report.md': STANDARD_REPORTS['qc-report.md'], 'DIFF.md': STANDARD_REPORTS['DIFF.md'] }
    },
    { id: 'run-0153', status: 'failed', phase: 'qc', feature: 'cart-promotions', slugs: true, startedAt: T4, completedAt: T5, extra: {}, files: {} }
  ]
}

async function genClosedLoopRuns(root: string): Promise<void> {
  for (const spec of runSpecs()) {
    const dir = join(root, 'factory', 'runs', spec.id)
    await writeJson(join(dir, 'run-state.json'), runState(spec))
    for (const [name, content] of Object.entries(spec.files)) {
      await writeMd(join(dir, name), content)
    }
  }
  const run0146 = join(root, 'factory', 'runs', 'run-0146')
  await writeJson(join(run0146, 'findings.json'), findingsDocument('run-0146'))
  const run0150 = join(root, 'factory', 'runs', 'run-0150')
  await writeJson(join(run0150, 'findings.json'), findingsDocument('run-0150'))
  await writeJson(join(run0150, 'run-metrics.json'), { test_status: 'failing', test_status_reason: null, testing: { rounds_used: 1, passes: 2, pauses: 0, cost_usd: 1.05 } })
  await writeTestingArtifacts(run0150, 'run-0150')
}

function signOff(outcome: string, signedAt: string, extra: Record<string, unknown> = {}): Record<string, unknown> {
  return { outcome, signed_at: signedAt, waivers: [], run_waiver: null, note: null, by: 'reviewer', ...extra }
}

function entry(runId: string, feature: string, completedAt: string, fields: Record<string, unknown>): Record<string, unknown> {
  return {
    run_id: runId,
    plan_slug: planSlug(feature),
    started_at: T0,
    completed_at: completedAt,
    status: 'completed',
    qc_status: 'clean',
    triage_status: 'clean',
    qc_report_path: '',
    triage_report_path: '',
    manual_test_suite_path: '',
    manual_test_count: 2,
    source: 'cli',
    pipeline_version: 'v2',
    deploy_commit: '0a1b2c3',
    ...fields
  }
}

function mirrorPaths(runId: string, names: readonly string[]): Record<string, string> {
  const fields: Record<string, string> = {
    'qc-report.md': 'qc_report_path', 'triage-report.md': 'triage_report_path', 'e2e.md': 'manual_test_suite_path',
    'DIFF.md': 'diff_path', 'findings.json': 'findings_path', 'e2e-results.json': 'e2e_results_path',
    'test-report.md': 'test_report_path', 'evidence/index.json': 'evidence_index_path'
  }
  return Object.fromEntries(names.filter((name) => name in fields).map((name) => [fields[name], `factory-runs/${runId}/${name}`]))
}

function factoryRunsFor(feature: string): Record<string, unknown>[] {
  const track = { id: TRACK_1.id, label: TRACK_1.label }
  switch (feature) {
    case 'cart-promotions':
      return [
        entry('run-0138', feature, '2026-07-20T10:00:00Z', { test_status: 'pass', test_status_reason: null, test_track: track }),
        entry('run-0150', feature, T3, {
          qc_status: 'warnings', triage_status: 'partial', test_status: 'failing', test_status_reason: null, test_track: track,
          ...mirrorPaths('run-0150', ['qc-report.md', 'triage-report.md', 'e2e.md', 'DIFF.md', 'findings.json', 'e2e-results.json', 'test-report.md', 'evidence/index.json'])
        })
      ]
    case 'cart-gift-cards':
      return [
        entry('run-0149', feature, T3, {
          test_status: 'not_run', test_status_reason: 'skipped at an environment pause', test_track: track,
          ...mirrorPaths('run-0149', ['qc-report.md', 'e2e.md']),
          sign_off: signOff('blocked', T5, { note: 'The staging host has to come back before this can ship.' }),
          sign_off_history: [
            signOff('changes-requested', T4, { note: 'Rerun once the deploy job is fixed.' }),
            signOff('blocked', T5, { note: 'The staging host has to come back before this can ship.' })
          ]
        })
      ]
    case 'cart-tax-rules':
      return [
        entry('run-0139', feature, '2026-07-21T10:00:00Z', { test_status: 'fixed', test_status_reason: null }),
        entry('run-0140', feature, '2026-07-22T10:00:00Z', { qc_status: 'bogus', triage_status: 'bogus', test_status: 'bogus', test_status_reason: 'an unrecognised verdict' }),
        entry('run-0146', feature, T1, { qc_status: 'warnings', triage_status: 'partial', test_status: 'n/a', test_status_reason: 'disabled in test config' }),
        entry('run-0161', feature, '2026-08-06T09:00:00Z', {
          test_status: 'not_run', test_status_reason: 'no runnable case',
          sign_off: signOff('approved', T5, { run_waiver: 'No case could run on the tax sandbox; checked by hand.' }),
          sign_off_history: [signOff('approved', T5, { run_waiver: 'No case could run on the tax sandbox; checked by hand.' })]
        }),
        entry('run-0160', feature, T6, {
          qc_status: 'warnings', triage_status: 'partial', test_status: 'failing', test_status_reason: null, test_track: track,
          ...mirrorPaths('run-0160', ['qc-report.md', 'findings.json', 'e2e-results.json', 'test-report.md', 'evidence/index.json']),
          sign_off: signOff('approved', '2026-08-08T09:00:00Z', {
            note: 'Both failures are known and tracked.',
            waivers: [{ case: 'M-1', note: 'The expected total is being amended.' }, { case: 'M-5', note: 'Checked on the partner sandbox by hand.' }]
          }),
          sign_off_history: [
            signOff('approved', '2026-08-08T09:00:00Z', {
              note: 'Both failures are known and tracked.',
              waivers: [{ case: 'M-1', note: 'The expected total is being amended.' }, { case: 'M-5', note: 'Checked on the partner sandbox by hand.' }]
            })
          ]
        })
      ]
    default:
      return []
  }
}

async function genClosedLoopMirrors(root: string): Promise<void> {
  const promotions = join(featureDirOf(root, 'cart-promotions'), 'factory-runs', 'run-0150')
  for (const name of ['qc-report.md', 'triage-report.md', 'e2e.md', 'DIFF.md']) {
    await writeMd(join(promotions, name), STANDARD_REPORTS[name])
  }
  await writeJson(join(promotions, 'findings.json'), findingsDocument('run-0150'))
  await writeTestingArtifacts(promotions, 'run-0150')

  const giftCards = join(featureDirOf(root, 'cart-gift-cards'), 'factory-runs', 'run-0149')
  await writeMd(join(giftCards, 'qc-report.md'), STANDARD_REPORTS['qc-report.md'])
  await writeMd(join(giftCards, 'e2e.md'), STANDARD_REPORTS['e2e.md'])
  await writeMd(join(giftCards, 'review-checklist.md'), REVIEW_CHECKLIST)

  const taxRules = join(featureDirOf(root, 'cart-tax-rules'), 'factory-runs', 'run-0160')
  await writeMd(join(taxRules, 'qc-report.md'), STANDARD_REPORTS['qc-report.md'])
  await writeJson(join(taxRules, 'findings.json'), findingsDocument('run-0160'))
  await writeTestingArtifacts(taxRules, 'run-0160')
  await writeMd(join(taxRules, 'review-checklist.md'), REVIEW_CHECKLIST)
  await writeMd(join(taxRules, 'backlog-handoff.md'), BACKLOG_HANDOFF)
  await writeJson(join(taxRules, 'run-metrics.json'), { test_status: 'failing', test_status_reason: null })

  const taxRulesNotRun = join(featureDirOf(root, 'cart-tax-rules'), 'factory-runs', 'run-0161')
  await writeMd(join(taxRulesNotRun, 'review-checklist.md'), REVIEW_CHECKLIST)
}

async function genClosedLoopFeatures(root: string): Promise<void> {
  for (const feature of CLOSED_LOOP_FEATURES) {
    const dir = featureDirOf(root, feature.slug)
    const isDev = feature.type === 'dev_frd'
    await writeJson(join(dir, 'feature.json'), {
      slug: feature.slug,
      name: feature.name,
      status: feature.status,
      type: feature.type,
      created_at: T0,
      updated_at: T6,
      ...(feature.status === 'executed' ? { executed_at: T6 } : {}),
      size: 'S',
      size_details: { requirements: 2, codebases: ['atlas-portal'], test_surface: 'e2e-deployed', compared_with: ['cart-sync (M)'] },
      quest_refs: [],
      related_projects: ['atlas-portal'],
      related_systems: [],
      related_integrations: [],
      rds: isDev
        ? []
        : [{ slug: rdSlug(feature.slug), name: `${feature.name} RD`, scope: 'atlas-portal', layer: 'full-stack', status: 'complete', path: `rds/${rdSlug(feature.slug)}.md`, created_at: T0, updated_at: T0 }],
      plans: feature.withPlan
        ? [{ slug: planSlug(feature.slug), name: `${feature.name} Plan`, rd_slug: rdSlug(feature.slug), status: 'complete', path: `plans/${planSlug(feature.slug)}.md`, requirements: 2, executed: feature.executed === true, created_at: T0, updated_at: T0 }]
        : [],
      factory_runs: factoryRunsFor(feature.slug)
    })
    await writeMd(
      join(dir, 'frd.md'),
      `# FRD: ${feature.name}\n\n**Status:** ${feature.status}\n\n## Summary\n\nFictional feature for the run-review fixtures.`
    )
    if (!isDev) {
      await writeMd(join(dir, 'rds', `${rdSlug(feature.slug)}.md`), `# RD: ${feature.name}\n\nFictional requirements document.`)
    }
    if (feature.withPlan) {
      await writeMd(join(dir, 'plans', `${planSlug(feature.slug)}.md`), `# Plan: ${feature.name}\n\n1. Fictional requirement one.\n2. Fictional requirement two.`)
    }
  }
}

function atlasTestConfig(): Record<string, unknown> {
  return {
    lint: { enabled: true, instructions: 'npm run lint' },
    type_check: { enabled: true, instructions: 'npm run typecheck' },
    unit_tests: { enabled: true, instructions: 'npm test -- --maxWorkers=4' },
    deploy: { enabled: true, instructions: 'Deploy the dev branch to {BASE_URL} for tenant {TENANT}.', timeout_minutes: 15 },
    smoke_test: { enabled: false, instructions: '' },
    e2e: { enabled: true, instructions: 'Open {BASE_URL}/cart as the {TENANT} demo user and follow each case.' },
    manual: { enabled: false, instructions: '' },
    tracks: [TRACK_1, TRACK_2],
    files: [{ source: 'secrets/atlas-test.json', dest: 'config/test-env.json' }],
    review_notes: 'Kept by hand; not read by the factory.'
  }
}

async function genTestConfigs(root: string, variant: TestConfigVariant | null): Promise<void> {
  const projects = join(root, 'knowledge', 'projects')
  const atlasPath = join(projects, 'atlas-portal', 'test-config.json')
  const atlas = atlasTestConfig()
  if (variant === 'invalid-json') {
    await writeFile(atlasPath, '{ "lint": { "enabled": true, ', 'utf-8')
  } else if (variant === 'missing-manual') {
    await writeJson(atlasPath, Object.fromEntries(Object.entries(atlas).filter(([key]) => key !== 'manual')))
  } else if (variant === 'e2e-not-object') {
    await writeJson(atlasPath, { ...atlas, e2e: 'x' })
  } else {
    await writeJson(atlasPath, atlas)
  }
  const off = { enabled: false, instructions: '' }
  await writeJson(join(projects, 'meridian-sync', 'test-config.json'), {
    lint: off, type_check: off, unit_tests: off, deploy: off, smoke_test: off, e2e: off, manual: off
  })
}

async function genManifest(root: string, variant: Options['manifest']): Promise<void> {
  if (variant === 'absent') {
    // No manifest.json at all: the app must cope with an unknown store version.
    return
  }
  const storeSchemaVersion = variant === 'unsupported' ? 999 : 1
  await writeJson(join(root, 'manifest.json'), {
    store_schema_version: storeSchemaVersion,
    cli_version: '0.1.0-fictional',
    active_branch: 'main',
    generation: 1
  })
}

/** The `--corrupt` variant: broken files that the readers must survive. */
async function injectCorruption(root: string): Promise<void> {
  await writeFile(
    join(root, 'knowledge', 'projects', 'helios-gateway', 'index.json'),
    '{ "id": "helios-gateway", "name": "Helios Gateway", "components": [',
    'utf-8'
  )
  // Markdown cannot be invalid: this checks that a cut-off file still reads.
  await writeFile(
    join(root, 'planning', 'epics', 'checkout-v2', 'quests', 'payment-research', 'grail.md'),
    '# Grail: Payment Research\n\n**Quest:** payment-research | **Completed:*',
    'utf-8'
  )
  // A roadmap cut mid-write: `list roadmaps` lists it as invalid, and the default fixture stays validate-clean.
  await mkdir(join(root, 'planning', 'epics', 'checkout-v2', 'roadmaps', 'legacy-plan'), { recursive: true })
  await writeFile(
    join(root, 'planning', 'epics', 'checkout-v2', 'roadmaps', 'legacy-plan', 'roadmap.json'),
    '{\n  "schema_version": 1,\n  "slug": "legacy-plan",\n  "name": "Leg',
    'utf-8'
  )
}

interface RoadmapItemSpec {
  id: string
  title: string
  lane: string
  horizon: string
  order: number
  size?: string
  note?: string
  depends_on?: string[]
  soft_depends_on?: string[]
  feature?: string
  stub_status?: string
  status: string
  feature_status?: string
}

const RELEASE_2_ITEMS: readonly RoadmapItemSpec[] = [
  { id: 'C1', title: 'Cart sync', lane: 'cart', horizon: 'now', order: 0, size: 'M', note: 'shipped', feature: 'cart-sync', status: 'landed', feature_status: 'executed' },
  { id: 'P1', title: 'Tax rules', lane: 'payments', horizon: 'now', order: 0, feature: 'cart-tax-rules', status: 'landed', feature_status: 'executed' },
  { id: 'O0', title: 'Checkout hotfix', lane: 'ops', horizon: 'now', order: 0, size: 'S', note: 'Fixed by hand in 4f2a9c1', stub_status: 'done', status: 'landed' },
  { id: 'C2', title: 'Promotions', lane: 'cart', horizon: 'now', order: 1, note: 'plan ready', depends_on: ['C1'], feature: 'cart-promotions', status: 'ready_to_run', feature_status: 'complete' },
  { id: 'C3', title: 'Bundle pricing', lane: 'cart', horizon: 'now', order: 2, size: 'M', soft_depends_on: ['P2'], stub_status: 'startable', status: 'startable' },
  { id: 'C4', title: 'Promotion stacking', lane: 'cart', horizon: 'next', order: 0, size: 'L', depends_on: ['C2'], stub_status: 'waiting', status: 'waiting' },
  { id: 'P2', title: 'Gift cards', lane: 'payments', horizon: 'next', order: 0, note: 'plan ready', depends_on: ['C1'], feature: 'cart-gift-cards', status: 'ready_to_run', feature_status: 'complete' },
  { id: 'O1', title: 'Order notes', lane: 'ops', horizon: 'next', order: 0, note: 'dev FRD', depends_on: ['O2'], feature: 'cart-notes-dev', status: 'in_planning', feature_status: 'dev_frd' },
  { id: 'P3', title: 'Store credit', lane: 'payments', horizon: 'after', order: 0, size: 'L', stub_status: 'parked', status: 'parked' },
  { id: 'O2', title: 'Usage dashboard', lane: 'ops', horizon: 'later', order: 0, size: 'S', stub_status: 'idea', status: 'idea' },
  { id: 'O3', title: 'Export audit', lane: 'ops', horizon: 'later', order: 0, size: 'S', depends_on: ['O2'], stub_status: 'idea', status: 'idea' }
]

function storedItem(spec: RoadmapItemSpec): Record<string, unknown> {
  const item: Record<string, unknown> = { id: spec.id, title: spec.title, lane: spec.lane, horizon: spec.horizon, order: spec.order }
  if (spec.size !== undefined) item.size = spec.size
  if (spec.note !== undefined) item.note = spec.note
  item.depends_on = spec.depends_on ?? []
  item.soft_depends_on = spec.soft_depends_on ?? []
  if (spec.feature !== undefined) item.feature = spec.feature
  if (spec.stub_status !== undefined) item.stub_status = spec.stub_status
  return item
}

function storedAsk(ask: {
  id: string
  title: string
  detail?: string
  recommendation?: string
  items: string[]
  status: string
  answer?: string
  opened_at: string
  closed_at?: string
}): Record<string, unknown> {
  return {
    id: ask.id,
    title: ask.title,
    detail: ask.detail ?? null,
    recommendation: ask.recommendation ?? null,
    items: ask.items,
    status: ask.status,
    answer: ask.answer ?? null,
    opened_at: ask.opened_at,
    closed_at: ask.closed_at ?? null
  }
}

function statusSnapshot(items: readonly RoadmapItemSpec[]): Record<string, unknown> {
  return Object.fromEntries(items.map((item) => [item.id, { status: item.status, feature_status: item.feature_status ?? null }]))
}

function logEntry(seq: number, at: string, summary: string, fields: { items?: string[]; docs?: string[]; absorbed?: { run_id: string; signed_at: string }[] }): Record<string, unknown> {
  return {
    seq,
    at,
    by: 'cfab-planner',
    summary,
    changes: [],
    items: fields.items ?? [],
    docs: fields.docs ?? [],
    absorbed: fields.absorbed ?? [],
    status_snapshot: statusSnapshot(RELEASE_2_ITEMS)
  }
}

/** The stored form the CLI writes, in its key order: an item leaves out an absent size, note and brief. */
async function genRoadmaps(root: string): Promise<void> {
  const roadmapsDir = join(root, 'planning', 'epics', EPIC, 'roadmaps')

  const release2 = join(roadmapsDir, 'release-2')
  await writeJson(join(release2, 'roadmap.json'), {
    schema_version: 1,
    slug: 'release-2',
    name: 'Release 2',
    summary: 'Order of work for the release 2 checkout',
    status: 'active',
    created_at: '2026-08-02T09:00:00Z',
    updated_at: '2026-08-08T10:00:00Z',
    lanes: [
      { id: 'cart', name: 'Cart', subtitle: 'baskets and promotions' },
      { id: 'payments', name: 'Payments', subtitle: 'gift cards and tax' },
      { id: 'ops', name: 'Ops', subtitle: 'notes and tooling' }
    ],
    items: RELEASE_2_ITEMS.map(storedItem),
    asks: [
      storedAsk({
        id: 'Q-1',
        title: 'Can stacking wait for release 3?',
        detail: 'Stacking doubles the promotions test surface.',
        recommendation: 'Yes: ship single promotions first',
        items: ['C4'],
        status: 'open',
        opened_at: '2026-08-08T10:00:00Z'
      }),
      storedAsk({
        id: 'Q-2',
        title: 'Which receipt format for gift cards?',
        recommendation: 'PDF attached to the email',
        items: ['P2'],
        status: 'open',
        opened_at: '2026-08-06T13:00:00Z'
      }),
      storedAsk({
        id: 'Q-3',
        title: 'Keep the current tax engine?',
        items: ['P1'],
        status: 'answered',
        answer: 'Yes, until the Q4 audit',
        opened_at: '2026-08-02T09:00:00Z',
        closed_at: '2026-08-06T13:00:00Z'
      })
    ]
  })
  await writeJson(join(release2, 'log.json'), {
    schema_version: 1,
    entries: [
      logEntry(1, '2026-08-02T09:00:00Z', 'Started the release 2 roadmap from the backlog', { docs: ['backlog', 'decisions', 'findings'] }),
      logEntry(2, '2026-08-06T13:00:00Z', 'Absorbed the tax rules hand-off', {
        items: ['P1'],
        docs: ['decisions'],
        absorbed: [{ run_id: 'run-0161', signed_at: '2026-08-06T12:40:00Z' }]
      }),
      logEntry(3, '2026-08-08T10:00:00Z', 'Opened the stacking question and parked store credit', { items: ['C4', 'P3'] })
    ]
  })
  await writeMd(
    join(release2, 'docs', 'backlog.md'),
    '# Backlog\n\nEverything release 2 might take, before it was ordered into lanes.\n\n- Promotions and stacking\n- Gift cards\n- Store credit'
  )
  await writeMd(
    join(release2, 'docs', 'decisions.md'),
    '# Decisions\n\n- Promotions ship before stacking; see [the backlog](backlog.md).\n- The tax engine stays until the Q4 audit.'
  )
  await writeMd(join(release2, 'docs', 'findings.md'), '# Findings\n\nThe cart sync landed without a change to the order schema.')

  const opsBacklog = join(roadmapsDir, 'ops-backlog')
  await writeJson(join(opsBacklog, 'roadmap.json'), {
    schema_version: 1,
    slug: 'ops-backlog',
    name: 'Ops backlog',
    summary: 'Ops chores parked for later',
    status: 'archived',
    created_at: '2026-07-20T09:00:00Z',
    updated_at: '2026-07-28T09:00:00Z',
    lanes: [{ id: 'ops', name: 'Ops', subtitle: null }],
    items: [
      storedItem({ id: 'B1', title: 'Retire the old export', lane: 'ops', horizon: 'later', order: 0, stub_status: 'idea', status: 'idea' }),
      storedItem({ id: 'B2', title: 'Nightly report', lane: 'ops', horizon: 'after', order: 0, stub_status: 'parked', status: 'parked' })
    ],
    asks: []
  })
  await writeJson(join(opsBacklog, 'log.json'), { schema_version: 1, entries: [] })
}

const HEAD_COMMIT = '3f9c2ab14d075e6680f1a2b3c4d5e6f708192a3b'
const FIX_COMMIT = 'a81c0de94b17355e6680f1a2b3c4d5e6f7081920'

interface BacklogItemSpec {
  number: number
  title: string
  type?: string
  typeSure?: boolean
  impact: string
  description: string
  consequence?: string
  path?: string
  line?: number
  state?: string
  feature?: string
  resolution?: Record<string, unknown>
  maybe?: number[]
  mergedInto?: number
  check?: Record<string, unknown>
  sources?: { at: string; source: Record<string, unknown> }[]
  history?: Record<string, unknown>[]
}

const step = (at: string, action: string, from: string | null, to: string, note: string | null = null): Record<string, unknown> =>
  ({ at, by: 'user', action, from, to, note })

const seenByRun = (at: string, runId: string, found: string): { at: string; source: Record<string, unknown> } =>
  ({ at, source: { kind: 'run', run_id: runId, finding: found, epic: EPIC, feature: 'cart-tax-rules', confidence: 'confirmed' } })

function backlogItem(spec: BacklogItemSpec): Record<string, unknown> {
  const place = { path: spec.path ?? null, line: spec.line ?? null, symbol: null, commit: spec.path ? HEAD_COMMIT : null }
  const sources = spec.sources ?? [{ at: T0, source: { kind: 'person' } }]
  const { at } = sources[0]
  const { title, description, impact } = spec
  return {
    schema_version: 1, number: spec.number, uid: sha256(`atlas-portal-${spec.number}`).slice(0, 32),
    type: spec.type ?? 'bug', type_sure: spec.typeSure ?? true, impact, title, description, consequence: spec.consequence ?? '', place,
    state: spec.state ?? 'open', resolution: spec.resolution ?? null, plan: spec.feature ? { epic: EPIC, feature: spec.feature } : null,
    maybe_same_as: spec.maybe ?? [], merged_into: spec.mergedInto ?? null, last_check: spec.check ?? null,
    sightings: sources.map((each, index) => ({ ...each, how: index === 0 ? 'filed' : 'known', check: null, title, description, impact, place, evidence: [] })),
    history: [step(at, 'filed', null, 'open'), ...(spec.history ?? [])],
    created_at: at, updated_at: T6
  }
}

const ATLAS_BACKLOG: readonly BacklogItemSpec[] = [
  {
    number: 1, title: 'The cart total loses the cents', impact: 'critical', path: 'src/cart/total.ts', line: 42,
    description: 'The sum is rounded before the tax is added.', consequence: 'Customers pay up to one unit too much.',
    sources: [
      seenByRun(T1, 'run-0146', 'F-3'), seenByRun(T3, 'run-0150', 'F-1'),
      { at: T5, source: { kind: 'person', name: 'Lee', their_number: 7, list: 'shop-findings.md' } }
    ],
    check: { at: T5, commit: HEAD_COMMIT, by: 'backlog-checker', result: 'still_there', note: 'The sum is still rounded first.', evidence: [{ ref: 'src/cart/total.ts:42', note: 'Math.round' }] }
  },
  { number: 2, title: 'A coupon can be used twice', impact: 'high', path: 'src/cart/coupon.ts', line: 33, description: 'Two open tabs send the same coupon.' },
  {
    number: 3, title: 'The export stops after 1000 orders', impact: 'high', path: 'src/orders/export.ts', line: 88, state: 'planned', feature: 'cart-promotions',
    description: 'The list is cut with a fixed limit.', history: [step(T4, 'planned', 'open', 'planned', `${EPIC}/cart-promotions`)]
  },
  {
    number: 4, title: 'The gift message is cut after 80 characters', type: 'fix', impact: 'low', path: 'src/cart/gift.ts', line: 12, state: 'planned',
    feature: 'cart-promotions', description: 'The field takes 200.', history: [step(T4, 'planned', 'open', 'planned', `${EPIC}/cart-promotions`)]
  },
  {
    number: 5, title: 'The address is saved without its country', impact: 'medium', path: 'src/account/address.ts', line: 20, state: 'fixed',
    description: 'The form drops the field.', history: [step(T5, 'closed', 'open', 'fixed', 'Fixed with the new form')],
    resolution: { kind: 'fixed', at: T5, by: 'user', commit: FIX_COMMIT, feature: null, note: 'Fixed with the new form', impact: 'medium' }
  },
  {
    number: 6, title: 'Search ignores upper case', impact: 'low', state: 'dismissed', description: 'It finds both spellings.',
    history: [step(T5, 'dismissed', 'open', 'dismissed', 'It is meant to be like this. See the manual')],
    resolution: { kind: 'dismissed', at: T5, by: 'user', reason: 'It is meant to be like this. See the manual', impact: 'low' }
  },
  {
    number: 7, title: 'Coupons can be used again in a second window', typeSure: false, impact: 'medium', path: 'src/cart/coupon.ts', line: 35, maybe: [2],
    description: 'The same coupon goes through a second time.'
  },
  {
    number: 8, title: 'Totals are rounded too early', impact: 'medium', path: 'src/cart/total.ts', line: 44, mergedInto: 1,
    description: 'Rounding happens for each row.', history: [step(T5, 'merged', 'open', 'open', 'atlas-portal-1')]
  }
]

const LEES_LIST = '# Findings of Lee\n\n1. [x] The address is saved without its country\n2. [ ] Coupons can be used twice when two tabs are open\n3. [ ] The menu flickers on small screens\n\nGreetings, Lee\n'

function comparison(): Record<string, unknown> {
  const entry = (n: number, ticked: boolean, here: Record<string, string> | null): Record<string, unknown> => ({
    n, from: n + 2, to: n + 2, ticked, their_number: n, their_item: null, their_uid: null, own_uid: null, here, maybe: [], differs: []
  })
  return {
    schema_version: 1, id: 'p-4be19c27', project_id: 'atlas-portal', kind: 'compare', revision: 2, created_at: T5, updated_at: T6, by: 'desktop', read_by: [],
    sender: 'Lee', source: { name: 'shop-findings.md', form: 'free', text: LEES_LIST, sha256: sha256(LEES_LIST), removed_characters: 0 },
    entries: [entry(1, true, null), entry(2, false, { item: 'atlas-portal-2', by: 'like' }), entry(3, false, null)],
    other_lines: [[1, 1], [7, 7]], last_number: 8, commit: HEAD_COMMIT,
    verdicts: {
      1: { match: { is: 'same', item: 'atlas-portal-5', why: 'Both name the missing country.' }, by: 'backlog-checker', at: T6 },
      2: { match: { is: 'maybe', item: 'atlas-portal-2', why: 'Both are about using a coupon twice.' }, by: 'backlog-checker', at: T6 },
      3: {
        match: { is: 'none' }, draft: { title: 'The menu flickers on small screens', type: 'bug', impact: 'low', consequence: '' },
        check: { result: 'still_there', commit: HEAD_COMMIT, place: { path: 'src/ui/menu.ts', line: 9 }, note: 'The menu is drawn twice.', evidence: [] },
        by: 'backlog-checker', at: T6
      }
    },
    decisions: {}, done: {}, skipped: {}
  }
}

function firstFill(): Record<string, unknown> {
  const group = (name: string, title: string, runs: readonly string[]): Record<string, unknown> => {
    const problem = {
      title, description: `${title}.`, consequence: '', type: 'bug', impact: 'medium', check: null,
      place: { path: 'src/gateway/retry.ts', line: 5, symbol: null, commit: null }
    }
    return {
      group: name, proposed: problem, reviews: { filed: runs.length, dismissed: 0, notes: [] }, suggested_decision: 'open', maybe: [], backlog_matches: [],
      members: runs.map((runId) => ({
        run_id: runId, epic: EPIC, feature: 'cart-tax-rules', finding: name.replace('G', 'F'), recorded_at: T1, ...problem, evidence: [], outcome: null, review_note: null
      }))
    }
  }
  const check = (result: string, note: string): Record<string, unknown> => ({ result, commit: HEAD_COMMIT, note, evidence: [{ ref: 'src/gateway/retry.ts:5', note: 'seen' }] })
  const checked = { type: 'bug', by: 'backlog-checker', at: T6 }
  return {
    schema_version: 1, id: 'p-91d0a3ce', project_id: 'helios-gateway', kind: 'fill', revision: 2, created_at: T5, updated_at: T6, by: 'desktop', read_by: [],
    gathered: {
      schema_version: 1, project_id: 'helios-gateway', already_there: 0, left_out: [],
      groups: [
        group('G-1', 'A retry waits forever', ['run-0146', 'run-0150']), group('G-2', 'The log names a wrong host', ['run-0146']),
        group('G-3', 'The gateway answers without a header', ['run-0150']), group('G-4', 'A second retry may be lost', ['run-0150'])
      ]
    },
    verdicts: {
      'G-1': { decision: 'open', check: check('still_there', 'There is still no limit.'), ...checked },
      'G-2': { decision: 'fixed', check: { ...check('gone', 'The host is read from the settings now.'), fixed_in: FIX_COMMIT }, ...checked },
      'G-3': { decision: 'dismissed', reason: 'The header is optional', ...checked },
      'G-4': { decision: 'open', check: check('unclear', 'It depends on the other side.'), ...checked }
    },
    decisions: {}, done: {}, skipped: {}
  }
}

/** A backlog with every state and a comparison, one with only a first fill that waits, and a project without any. */
async function genBacklogs(root: string): Promise<void> {
  const atlas = join(root, 'backlogs', 'atlas-portal')
  await writeJson(join(atlas, 'backlog.json'), { schema_version: 1, project_id: 'atlas-portal', next_number: 9, updated_at: T6 })
  for (const spec of ATLAS_BACKLOG) await writeJson(join(atlas, 'items', `${spec.number}.json`), backlogItem(spec))
  await writeJson(join(atlas, 'proposals', 'p-4be19c27.json'), comparison())
  await writeJson(join(root, 'backlogs', 'helios-gateway', 'proposals', 'p-91d0a3ce.json'), firstFill())
}

async function main(): Promise<void> {
  const options = parseArgs(process.argv.slice(2))
  const root = resolve(process.cwd(), options.out)

  await rm(root, { recursive: true, force: true })
  await mkdir(root, { recursive: true })

  await genPlanning(root)
  await genClosedLoopFeatures(root)
  await genClosedLoopMirrors(root)
  await genKnowledge(root)
  await genTestConfigs(root, options.testConfig)
  await genFactory(root)
  await genClosedLoopRuns(root)
  await genRoadmaps(root)
  await genBacklogs(root)
  await genManifest(root, options.manifest)

  if (options.corrupt) {
    await injectCorruption(root)
  }

  // eslint-disable-next-line no-console
  console.log(
    `Fixture store written to ${root} (manifest: ${options.manifest}${options.corrupt ? ', corrupted' : ''}` +
      `${options.testConfig ? `, test config: ${options.testConfig}` : ''})`
  )
}

main().catch((err: unknown) => {
  // eslint-disable-next-line no-console
  console.error('gen-fixture-store failed:', err)
  process.exitCode = 1
})
