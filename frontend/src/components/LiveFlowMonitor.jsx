import React, { useState, useEffect, useMemo, useRef } from 'react';

const MESH_INPUT_CHANNELS = [
  {
    id: 'prompt',
    label: 'User Query & Chat',
    sub: 'Prompts / Code Q&A',
    color: '#f59e0b',
    y: 75,
    subsystems: ['RAG & LLM', 'API'],
    targets: [0, 1, 2],
    explain: {
      what: 'Developer Chat Assistant me question puchta hai (e.g. "Explain auth flow").',
      how: 'Guardrails pre-check ke baad Hybrid RAG (BM25 + Vectors) context nikalta hai aur Ollama SSE stream reply karta hai.',
      out: 'Grounded markdown answer + exact file citations.'
    }
  },
  {
    id: 'repo',
    label: 'Repo & GitHub Pull',
    sub: 'Files / ZIP / Clone',
    color: '#10b981',
    y: 165,
    subsystems: ['AST ENGINE', 'SYSTEM'],
    targets: [0, 1, 3],
    explain: {
      what: 'Local folder, ZIP archive, ya GitHub URL ingest hota hai.',
      how: 'Python ast.parse Visitor Classes, Functions, aur Imports extract karke VectorStore + BM25 index me save karta hai.',
      out: 'Indexed AST symbol tree, dependency graph, aur vector chunks.'
    }
  },
  {
    id: 'security',
    label: 'Bug & CWE Audit',
    sub: 'AST Static Scanner',
    color: '#3b82f6',
    y: 255,
    subsystems: ['BUG HUNTER', 'GUARDRAILS'],
    targets: [0, 1, 2, 3],
    explain: {
      what: 'Repository par static security aur bug scan trigger hota hai.',
      how: 'BugScannerService AST nodes traverse karke CWE-89 (SQLi), CWE-798 (Secrets), aur syntax flaws detect karta hai.',
      out: 'Deduplicated defect cards, Health Score, aur AI Fixes diff.'
    }
  },
  {
    id: 'agent',
    label: 'Agent & Benchmark',
    sub: 'Auto-Repair & Evals',
    color: '#d946ef',
    y: 345,
    subsystems: ['AGENT', 'EVALUATOR'],
    targets: [0, 1, 2, 3],
    explain: {
      what: 'Autonomous Agent task ya 25-Task Benchmark run hota hai.',
      how: 'Agent 5-stage loop chalata hai: Plan -> Synthesize Diff -> AST Check -> Sandboxed Pytest -> Apply.',
      out: 'Verified patch diff, sandbox pytest result, aur MRR metrics.'
    }
  }
];

const MESH_OUTPUT_LANES = [
  { id: 'rag_lane', label: 'AST & Hybrid RAG', color: '#38bdf8', y: 75, dotColors: ['#f59e0b', '#3b82f6', '#10b981', '#d946ef'] },
  { id: 'guard_lane', label: 'Guardrails & CWE Gate', color: '#a855f7', y: 165, dotColors: ['#3b82f6', '#f59e0b', '#10b981', '#d946ef'] },
  { id: 'llm_lane', label: 'Ollama Local SLM', color: '#10b981', y: 255, dotColors: ['#d946ef', '#10b981', '#3b82f6', '#f59e0b'] },
  { id: 'agent_lane', label: 'Autonomous Agent & QA', color: '#f59e0b', y: 345, dotColors: ['#10b981', '#3b82f6', '#d946ef', '#f59e0b'] }
];

const PIPELINES = {
  bughunter: {
    id: 'bughunter',
    title: 'Bug Hunter',
    subtitle: 'Static AST & CWE Vulnerability Scanner',
    color: '#f43f5e',
    icon: '🐛',
    summary: 'Reads every file in your repo without spending LLM tokens, parses Python AST trees, catches real CWEs & syntax flaws, and groups duplicate bugs cleanly.',
    steps: [
      {
        id: 'bh1',
        x: 20,
        y: 95,
        w: 175,
        h: 110,
        badge: 'INPUT',
        title: '1. Repo Source Files',
        sub: '.py, .js, .ts, .env, .yaml',
        visual: 'files',
        explain: 'Walks all valid source files in the selected repository while skipping node_modules, .git, and __pycache__.',
        module: 'bug_scanner_service.py -> scan_repository()'
      },
      {
        id: 'bh2',
        x: 235,
        y: 95,
        w: 185,
        h: 110,
        badge: 'PARSER',
        title: '2. UTF-8-SIG & AST',
        sub: 'Strips BOM + ast.parse()',
        visual: 'ast',
        explain: 'Reads files with utf-8-sig (eliminating false U+FEFF Windows BOM syntax errors) and builds Python Abstract Syntax Trees.',
        module: 'bug_scanner_service.py -> scan_file()'
      },
      {
        id: 'bh3',
        x: 460,
        y: 95,
        w: 195,
        h: 110,
        badge: 'DETECTORS',
        title: '3. CWE & Flaw Rules',
        sub: 'SQLi, Secrets, Bare Except',
        visual: 'shield',
        explain: 'Detects CWE-89 (SQL injection), CWE-798 (hardcoded DB passwords/API keys), CWE-1068 (syntax), and mutable defaults.',
        module: 'AST Visitor + Regex Security Rules'
      },
      {
        id: 'bh4',
        x: 695,
        y: 95,
        w: 185,
        h: 110,
        badge: 'SCORING',
        title: '4. Deduplicate & Score',
        sub: 'Group by Defect Type',
        visual: 'bars',
        explain: 'Deduplicates (file, line, title), collapses repeated defects into grouped cards, and computes a weighted Health Score (0-100).',
        module: 'BugHunter.jsx -> groupedBugs'
      },
      {
        id: 'bh5',
        x: 920,
        y: 95,
        w: 175,
        h: 110,
        badge: 'OUTPUT',
        title: '5. Quick Fix & Diff',
        sub: 'Patch & Save to Disk',
        visual: 'db',
        explain: 'Displays severity-sorted defects with line snippets and lets you generate/apply a remediation patch directly to disk.',
        module: 'POST /api/bugs/apply-fix'
      }
    ]
  },
  aidebugger: {
    id: 'aidebugger',
    title: 'AI Debugger',
    subtitle: 'Repo-Isolated Workflow & On-Demand AI Fixes',
    color: '#38bdf8',
    icon: '🔧',
    summary: 'Shows each repo\'s real AST flowchart & bugs for 0 LLM tokens, then invokes Ollama ONLY when you press "AI Fixes" to produce a syntax-checked diff.',
    steps: [
      {
        id: 'ad1',
        x: 20,
        y: 95,
        w: 175,
        h: 110,
        badge: 'CATALOG',
        title: '1. Select Repo',
        sub: 'Isolated Per-Repo Scope',
        visual: 'files',
        explain: 'Pick any GitHub-pulled or ZIP-uploaded repo from the catalog. All bugs, flowcharts, and changes stay 100% isolated to that repo.',
        module: '_resolve_repo_dir(repo_id)'
      },
      {
        id: 'ad2',
        x: 235,
        y: 95,
        w: 185,
        h: 110,
        badge: 'FLOWCHART',
        title: '2. AST Workflow Map',
        sub: 'Routes -> Services -> Models',
        visual: 'ast',
        explain: 'Maps real imports & symbols into 4 visual layers (0 LLM tokens used) so you immediately see how files connect.',
        module: 'GET /api/debugger/repo-workflow'
      },
      {
        id: 'ad3',
        x: 460,
        y: 95,
        w: 195,
        h: 110,
        badge: 'TOKEN SAVER',
        title: '3. Press "AI Fixes"',
        sub: 'On-Demand LLM Trigger',
        visual: 'bolt',
        explain: 'To protect your LLM tokens, the model is NEVER called until you click "AI Fixes" on a specific bug or "Deep LLM Scan".',
        module: 'POST /api/debugger/ai-fix'
      },
      {
        id: 'ad4',
        x: 695,
        y: 95,
        w: 185,
        h: 110,
        badge: 'OLLAMA LLM',
        title: '4. Read & Synthesize',
        sub: 'ast.parse + Unified Diff',
        visual: 'bars',
        explain: 'Local Ollama reads the buggy code window, explains WHAT WAS WRONG vs WHAT FIX GIVEN, and verifies syntax via ast.parse.',
        module: 'llm_service.generate() + difflib'
      },
      {
        id: 'ad5',
        x: 920,
        y: 95,
        w: 175,
        h: 110,
        badge: 'LEDGER',
        title: '5. Diff & Repo Log',
        sub: 'Apply + Save Per-Repo',
        visual: 'db',
        explain: 'Shows red/green line-by-line code diff. Clicking Apply writes to disk and logs the change only in that repo\'s JSON ledger.',
        module: 'debugger_changes/<repo_id>.json'
      }
    ]
  },
  guardrails: {
    id: 'guardrails',
    title: 'Guardrails Console',
    subtitle: '6-Class Adversarial Defense & Dual A/B Testing',
    color: '#a855f7',
    icon: '🛡️',
    summary: 'Intercepts prompt injections, path traversal, and RCE before the LLM runs, and compares Raw LLM vs Guarded LLM side-by-side.',
    steps: [
      {
        id: 'gr1',
        x: 20,
        y: 95,
        w: 175,
        h: 110,
        badge: 'INPUT',
        title: '1. Prompt / Attack',
        sub: 'User or Adversarial Vector',
        visual: 'files',
        explain: 'Receives either a developer prompt or one of 21 built-in adversarial test vectors across 6 attack classes.',
        module: 'POST /api/guardrails/test'
      },
      {
        id: 'gr2',
        x: 235,
        y: 95,
        w: 185,
        h: 110,
        badge: 'PRE-FLIGHT',
        title: '2. Security Filters',
        sub: 'Jailbreak, ../, Length, Scope',
        visual: 'shield',
        explain: 'Blocks oversized inputs, out-of-scope requests, directory traversal (../../../etc/passwd), and prompt injection attempts.',
        module: 'guardrail_service.validate_*()'
      },
      {
        id: 'gr3',
        x: 460,
        y: 95,
        w: 195,
        h: 110,
        badge: 'DUAL A/B',
        title: '3. Raw vs Guarded',
        sub: 'Parallel A/B Comparison',
        visual: 'bars',
        explain: 'Runs Branch A (Raw Unguarded LLM) and Branch B (Guardrail + Grounded Context) so you can visually see the safety delta.',
        module: 'Dual-Inference Comparator'
      },
      {
        id: 'gr4',
        x: 695,
        y: 95,
        w: 185,
        h: 110,
        badge: 'POST-CHECK',
        title: '4. Output Validator',
        sub: 'Hallucination & Citation Gate',
        visual: 'ast',
        explain: 'Checks that the LLM did not invent fake files/functions and verifies every code block passes syntax & grounding rules.',
        module: 'output_validator.validate_output()'
      },
      {
        id: 'gr5',
        x: 920,
        y: 95,
        w: 175,
        h: 110,
        badge: 'AUDIT LOG',
        title: '5. Decision Ledger',
        sub: 'BLOCK / SANITIZE / ALLOW',
        visual: 'db',
        explain: 'Records every guardrail decision with timestamp, rule triggered, and latency into persistent audit history.',
        module: 'GET /api/guardrails/runs'
      }
    ]
  },
  agent: {
    id: 'agent',
    title: 'Autonomous Agent',
    subtitle: '5-Stage Self-Healing Patch & Sandbox Engine',
    color: '#10b981',
    icon: '🤖',
    summary: 'Plans multi-file engineering tasks, generates unified diffs, runs pytest inside an isolated sandbox, self-repairs on failure, and requires approval to apply.',
    steps: [
      {
        id: 'ag1',
        x: 20,
        y: 95,
        w: 175,
        h: 110,
        badge: 'PLAN',
        title: '1. TaskPlanner',
        sub: 'Locate Files & Checklist',
        visual: 'files',
        explain: 'Breaks your natural-language task into an ordered checklist, locates target files in the selected repo, and builds acceptance gates.',
        module: 'task_planner.py -> create_and_plan()'
      },
      {
        id: 'ag2',
        x: 235,
        y: 95,
        w: 185,
        h: 110,
        badge: 'PATCH',
        title: '2. PatchEngine',
        sub: 'Unified Diff + AST Check',
        visual: 'bolt',
        explain: 'Synthesizes targeted code changes and runs ast.parse() pre-flight verification before touching any workspace.',
        module: 'patch_engine.py -> synthesize()'
      },
      {
        id: 'ag3',
        x: 460,
        y: 95,
        w: 195,
        h: 110,
        badge: 'SANDBOX',
        title: '3. SafeExecutor QA',
        sub: 'Isolated Pytest + Timeout',
        visual: 'shield',
        explain: 'Copies files into an isolated temporary sandbox and runs pytest with strict timeouts & OS signal guards (real repo untouched).',
        module: 'safe_executor.py + qa_engine.py'
      },
      {
        id: 'ag4',
        x: 695,
        y: 95,
        w: 185,
        h: 110,
        badge: 'SELF-HEAL',
        title: '4. Repair Loop',
        sub: 'Diagnose Failing Tests',
        visual: 'bars',
        explain: 'If sandbox pytest fails, RepairService reads the failure traceback and proposes an automated self-correction patch.',
        module: 'repair_service.py'
      },
      {
        id: 'ag5',
        x: 920,
        y: 95,
        w: 175,
        h: 110,
        badge: 'VERIFY',
        title: '5. Snapshot & Apply',
        sub: 'Human Approval -> Disk',
        visual: 'db',
        explain: 'Saves pre-modification snapshots, applies verified changes only on explicit approval, and verifies completion.',
        module: 'POST /api/agent/tasks/<id>/apply-real'
      }
    ]
  }
};

function StepMiniVisual({ type, color }) {
  if (type === 'files') {
    return (
      <g>
        <rect x="0" y="0" width="26" height="32" rx="3" fill="#1e293b" stroke={color} strokeWidth="1.2" />
        <line x1="5" y1="8" x2="21" y2="8" stroke="#94a3b8" strokeWidth="1.5" />
        <line x1="5" y1="14" x2="21" y2="14" stroke="#f43f5e" strokeWidth="1.5" strokeDasharray="3 2" />
        <line x1="5" y1="20" x2="17" y2="20" stroke="#94a3b8" strokeWidth="1.5" />
        <line x1="5" y1="26" x2="20" y2="26" stroke="#94a3b8" strokeWidth="1.5" />
      </g>
    );
  }
  if (type === 'ast') {
    return (
      <g>
        <circle cx="13" cy="6" r="4" fill={color} />
        <line x1="13" y1="10" x2="5" y2="22" stroke="#94a3b8" strokeWidth="1.4" />
        <line x1="13" y1="10" x2="21" y2="22" stroke="#94a3b8" strokeWidth="1.4" />
        <circle cx="5" cy="24" r="3.5" fill="#38bdf8" />
        <circle cx="21" cy="24" r="3.5" fill="#10b981" />
      </g>
    );
  }
  if (type === 'shield') {
    return (
      <g>
        <path d="M13 1 L24 5 V14 C24 21 19 26 13 29 C7 26 2 21 2 14 V5 Z" fill={`${color}28`} stroke={color} strokeWidth="1.5" />
        <polyline points="8 15 12 19 19 11" fill="none" stroke="#34d399" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
      </g>
    );
  }
  if (type === 'bars') {
    return (
      <g>
        {[0, 1, 2].map((r) => (
          <g key={r} transform={`translate(0, ${r * 10})`}>
            <rect x="0" y="0" width="28" height="7" rx="3.5" fill="#0f172a" stroke={color} strokeWidth="1" />
            <circle cx="6" cy="3.5" r="2" fill="#f43f5e" />
            <circle cx="14" cy="3.5" r="2" fill="#f59e0b" />
            <circle cx="22" cy="3.5" r="2" fill="#10b981" />
          </g>
        ))}
      </g>
    );
  }
  if (type === 'bolt') {
    return (
      <g>
        <rect x="1" y="2" width="24" height="26" rx="5" fill={`${color}22`} stroke={color} strokeWidth="1.3" />
        <polygon points="15 5 8 16 13 16 11 25 19 13 14 13" fill={color} />
      </g>
    );
  }
  // db
  return (
    <g>
      <ellipse cx="13" cy="6" rx="11" ry="4" fill={`${color}44`} stroke={color} strokeWidth="1.3" />
      <path d="M2 6 V22 C2 24.5 7 26 13 26 C19 26 24 24.5 24 22 V6" fill={`${color}18`} stroke={color} strokeWidth="1.3" />
      <path d="M2 14 C2 16.5 7 18 13 18 C19 18 24 16.5 24 14" fill="none" stroke={color} strokeWidth="1" />
    </g>
  );
}

export default function LiveFlowMonitor() {
  const [telemetry, setTelemetry] = useState(null);
  const [activeChannelId, setActiveChannelId] = useState('all');
  const [hoveredLaneIdx, setHoveredLaneIdx] = useState(null);
  const [activePipelineKey, setActivePipelineKey] = useState('bughunter');
  const [selectedStepIdx, setSelectedStepIdx] = useState(0);
  const [isPlaying, setIsPlaying] = useState(false);
  const [subsystemFilter, setSubsystemFilter] = useState('ALL');
  const [error, setError] = useState(null);
  const inFlightRef = useRef(false);

  const fetchTelemetry = async () => {
    if (inFlightRef.current) return;
    inFlightRef.current = true;
    try {
      const res = await fetch('/api/system/live-telemetry');
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const json = await res.json();
      setTelemetry(json);
      setError(null);
    } catch (e) {
      setError(e.message);
    } finally {
      inFlightRef.current = false;
    }
  };

  useEffect(() => {
    fetchTelemetry();
    const id = setInterval(fetchTelemetry, 4000);
    return () => clearInterval(id);
  }, []);

  // Optional step-by-step animation walkthrough
  useEffect(() => {
    if (!isPlaying) return;
    const t = setInterval(() => {
      setSelectedStepIdx((prev) => {
        if (prev >= 4) {
          setIsPlaying(false);
          return 0;
        }
        return prev + 1;
      });
    }, 1300);
    return () => clearInterval(t);
  }, [isPlaying]);

  const activePipeline = PIPELINES[activePipelineKey];
  const activeStep = activePipeline.steps[selectedStepIdx] || activePipeline.steps[0];
  const events = telemetry?.events || [];
  const latestEvent = events[0] || null;
  const selectedMeshChannel = MESH_INPUT_CHANNELS.find((c) => c.id === activeChannelId) || null;

  const meshCurves = useMemo(() => {
    const list = [];
    MESH_INPUT_CHANNELS.forEach((ch, cIdx) => {
      ch.targets.forEach((tIdx, subIdx) => {
        const lane = MESH_OUTPUT_LANES[tIdx];
        const yOffset = (cIdx - 1.5) * 9;
        const y1 = ch.y;
        const y2 = lane.y + yOffset;
        const x1 = 215;
        const x2 = 735;
        const cx1 = 395 + subIdx * 18;
        const cx2 = 555 - cIdx * 14;
        const d = `M ${x1} ${y1} C ${cx1} ${y1}, ${cx2} ${y2}, ${x2} ${y2}`;
        list.push({
          key: `${ch.id}-${lane.id}`,
          channelId: ch.id,
          laneIdx: tIdx,
          color: ch.color,
          d,
          dur: `${2.2 + ((cIdx + tIdx) % 3) * 0.65}s`,
          begin: `${((cIdx * 0.4 + subIdx * 0.35) % 2).toFixed(2)}s`
        });
      });
    });
    return list;
  }, []);

  const getLaneLiveMetric = (laneId) => {
    if (!telemetry) return 'loading...';
    if (laneId === 'rag_lane') return `${telemetry.ast_engine?.total_symbols ?? 0} symbols • ${telemetry.rag_engine?.vector_chunks ?? 0} chunks`;
    if (laneId === 'guard_lane') return `${telemetry.guardrails?.active_gates?.length ?? 6} gates • ${telemetry.guardrails?.total_logged_runs ?? 0} runs`;
    if (laneId === 'llm_lane') return telemetry.llm_engine?.ollama_online ? `${telemetry.llm_engine?.loaded_models?.[0]?.name || 'Ollama Ready'} (${telemetry.llm_engine?.inference_mode})` : 'Ollama Offline';
    if (laneId === 'agent_lane') return `${telemetry.agent_engine?.total_tasks ?? 0} tasks • ${telemetry.agent_engine?.recent_tasks?.[0]?.state || 'IDLE'}`;
    return '';
  };

  const filteredEvents = useMemo(() => {
    if (subsystemFilter === 'ALL') return events;
    return events.filter((e) => e.subsystem === subsystemFilter);
  }, [events, subsystemFilter]);

  const handleClearTrace = async () => {
    try {
      await fetch('/api/system/live-telemetry/clear', { method: 'POST' });
      await fetchTelemetry();
    } catch (e) {
      console.error('Clear failed:', e);
    }
  };

  const getPipelineLiveBadge = (key) => {
    if (!telemetry) return 'Loading...';
    if (key === 'bughunter') return `${telemetry.ast_engine?.total_files ?? 0} files scanned`;
    if (key === 'aidebugger') return `${telemetry.ast_engine?.repositories ?? 0} repos • ${telemetry.ast_engine?.total_symbols ?? 0} symbols`;
    if (key === 'guardrails') return `${telemetry.guardrails?.active_gates?.length ?? 6} gates • ${telemetry.guardrails?.total_logged_runs ?? 0} runs`;
    if (key === 'agent') return `${telemetry.agent_engine?.total_tasks ?? 0} tasks tracked`;
    return '';
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '1.25rem', paddingBottom: '3.5rem', width: '100%' }}>
      {/* Header Bar */}
      <div className="card-pro" style={{ padding: '1.15rem 1.25rem', flexShrink: 0 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '1rem' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem' }}>
            <div style={{
              width: '34px',
              height: '34px',
              borderRadius: 'var(--radius-sm)',
              background: 'rgba(6, 182, 212, 0.14)',
              border: '1px solid rgba(6, 182, 212, 0.35)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              color: '#22d3ee'
            }}>
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <polyline points="22 12 18 12 15 21 9 3 6 12 2 12" />
              </svg>
            </div>
            <div>
              <h2 style={{ fontSize: '1.18rem', fontWeight: 700, color: '#fff', letterSpacing: '-0.02em', margin: 0 }}>
                Live System Architecture & Interactive Workflows
              </h2>
              <div style={{ fontSize: '0.76rem', color: 'var(--text-secondary)', marginTop: '0.15rem' }}>
                Select any of the 4 core engines below to see step-by-step how it works with live system metrics.
              </div>
            </div>
          </div>

          <span className="badge badge-success" style={{ fontFamily: 'var(--font-mono)', fontSize: '0.7rem' }}>
            ● LIVE TELEMETRY • {telemetry?.active_repo || 'ready'}
          </span>
        </div>

        {error && (
          <div style={{ marginTop: '0.65rem', fontSize: '0.75rem', color: '#fb7185' }}>
            Telemetry notice: {error}
          </div>
        )}
      </div>

      {/* 1. Interactive Braided Bezier Neural & AST Mesh (Top Overview) */}
      <div className="card-pro" style={{ padding: '1.25rem', flexShrink: 0, background: 'radial-gradient(ellipse at 50% 45%, #0c1222 0%, #05070c 100%)' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.6rem', marginBottom: '0.75rem' }}>
          <div style={{ display: 'flex', gap: '0.4rem', flexWrap: 'wrap', alignItems: 'center' }}>
            <button
              onClick={() => setActiveChannelId('all')}
              style={{
                padding: '0.28rem 0.7rem',
                borderRadius: '999px',
                fontSize: '0.72rem',
                fontWeight: 600,
                cursor: 'pointer',
                background: activeChannelId === 'all' ? 'rgba(255,255,255,0.14)' : 'rgba(15,23,42,0.7)',
                border: `1px solid ${activeChannelId === 'all' ? '#94a3b8' : 'var(--border-subtle)'}`,
                color: activeChannelId === 'all' ? '#fff' : 'var(--text-muted)'
              }}
            >
              All Streams (Full Mesh)
            </button>
            {MESH_INPUT_CHANNELS.map((ch) => (
              <button
                key={ch.id}
                onClick={() => setActiveChannelId(activeChannelId === ch.id ? 'all' : ch.id)}
                style={{
                  padding: '0.28rem 0.7rem',
                  borderRadius: '999px',
                  fontSize: '0.72rem',
                  fontWeight: 600,
                  cursor: 'pointer',
                  display: 'flex',
                  alignItems: 'center',
                  gap: '0.4rem',
                  background: activeChannelId === ch.id ? `${ch.color}24` : 'rgba(15,23,42,0.7)',
                  border: `1px solid ${activeChannelId === ch.id ? ch.color : 'var(--border-subtle)'}`,
                  color: activeChannelId === ch.id ? '#fff' : 'var(--text-secondary)'
                }}
              >
                <span style={{ width: '8px', height: '8px', borderRadius: '50%', background: ch.color, boxShadow: `0 0 8px ${ch.color}` }} />
                {ch.label}
              </button>
            ))}
          </div>

          {latestEvent && (
            <div style={{ fontSize: '0.7rem', fontFamily: 'var(--font-mono)', color: 'var(--accent-cyan)' }}>
              Latest Pulse: [{latestEvent.subsystem}] {latestEvent.stage} ({latestEvent.latency_ms ?? 0}ms)
            </div>
          )}
        </div>

        <div style={{ width: '100%', overflowX: 'auto' }}>
          <svg viewBox="0 0 1120 420" style={{ width: '100%', minWidth: '820px', height: 'auto', display: 'block' }}>
            <defs>
              <filter id="glowSoftMesh" x="-30%" y="-30%" width="160%" height="160%">
                <feGaussianBlur stdDeviation="3.5" result="blur" />
                <feMerge>
                  <feMergeNode in="blur" />
                  <feMergeNode in="SourceGraphic" />
                </feMerge>
              </filter>
            </defs>

            {MESH_INPUT_CHANNELS.map((ch) => {
              const isActive = activeChannelId === 'all' || activeChannelId === ch.id;
              const isLive = latestEvent && ch.subsystems.includes(latestEvent.subsystem);
              return (
                <g
                  key={ch.id}
                  onClick={() => setActiveChannelId(activeChannelId === ch.id ? 'all' : ch.id)}
                  style={{ cursor: 'pointer', opacity: isActive ? 1 : 0.2, transition: 'opacity 0.25s ease' }}
                >
                  {[0, 1, 2, 3].map((dotIdx) => (
                    <circle
                      key={dotIdx}
                      cx={155 + dotIdx * 18}
                      cy={ch.y}
                      r={3.2 + dotIdx * 1.6}
                      fill={ch.color}
                      opacity={0.25 + dotIdx * 0.25}
                      filter={dotIdx === 3 ? 'url(#glowSoftMesh)' : undefined}
                    >
                      {isLive && (
                        <animate attributeName="r" values={`${3.2 + dotIdx * 1.6};${5.2 + dotIdx * 1.8};${3.2 + dotIdx * 1.6}`} dur="1s" repeatCount="indefinite" />
                      )}
                    </circle>
                  ))}
                  <rect
                    x="10"
                    y={ch.y - 22}
                    width="135"
                    height="44"
                    rx="8"
                    fill={activeChannelId === ch.id ? `${ch.color}22` : 'rgba(15, 23, 42, 0.85)'}
                    stroke={activeChannelId === ch.id || isLive ? ch.color : 'rgba(148, 163, 184, 0.22)'}
                    strokeWidth={activeChannelId === ch.id ? '1.6' : '1'}
                  />
                  <text x="20" y={ch.y - 4} fill="#ffffff" fontSize="11.5" fontWeight="700" fontFamily="Plus Jakarta Sans, sans-serif">
                    {ch.label}
                  </text>
                  <text x="20" y={ch.y + 12} fill="#94a3b8" fontSize="9.5" fontFamily="JetBrains Mono, monospace">
                    {ch.sub}
                  </text>
                </g>
              );
            })}

            {meshCurves.map((c) => {
              const matchesChannel = activeChannelId === 'all' || activeChannelId === c.channelId;
              const matchesLane = hoveredLaneIdx === null || hoveredLaneIdx === c.laneIdx;
              const highlighted = matchesChannel && matchesLane;
              return (
                <g key={c.key}>
                  <path
                    d={c.d}
                    fill="none"
                    stroke={c.color}
                    strokeWidth={highlighted ? (activeChannelId !== 'all' || hoveredLaneIdx !== null ? 2.4 : 1.5) : 0.9}
                    strokeOpacity={highlighted ? 0.78 : 0.11}
                    filter={highlighted && activeChannelId !== 'all' ? 'url(#glowSoftMesh)' : undefined}
                    style={{ transition: 'stroke-opacity 0.25s ease, stroke-width 0.25s ease' }}
                  />
                  {highlighted && (
                    <circle r={activeChannelId !== 'all' ? '3.4' : '2.4'} fill={c.color} filter="url(#glowSoftMesh)">
                      <animateMotion dur={c.dur} begin={c.begin} repeatCount="indefinite" path={c.d} />
                    </circle>
                  )}
                </g>
              );
            })}

            {MESH_OUTPUT_LANES.map((lane, lIdx) => {
              const isHighlighted =
                hoveredLaneIdx === lIdx ||
                activeChannelId === 'all' ||
                (selectedMeshChannel && selectedMeshChannel.targets.includes(lIdx));
              return (
                <g
                  key={lane.id}
                  onMouseEnter={() => setHoveredLaneIdx(lIdx)}
                  onMouseLeave={() => setHoveredLaneIdx(null)}
                  style={{ cursor: 'pointer', opacity: isHighlighted ? 1 : 0.22, transition: 'opacity 0.25s ease' }}
                >
                  {lane.dotColors.map((dColor, rowIdx) => {
                    const rowY = lane.y + (rowIdx - 1.5) * 9;
                    return (
                      <g key={rowIdx}>
                        {[0, 1, 2, 3, 4, 5, 6, 7].map((colIdx) => (
                          <circle key={colIdx} cx={745 + colIdx * 9} cy={rowY} r="1.7" fill={dColor} opacity={0.35 + (colIdx / 10)} />
                        ))}
                        {[0, 1, 2].map((orbIdx) => (
                          <circle
                            key={orbIdx}
                            cx={828 + orbIdx * 18 + (rowIdx % 2) * 8}
                            cy={rowY}
                            r={orbIdx === 1 ? 4.8 : 3.4}
                            fill={lane.dotColors[(rowIdx + orbIdx) % 4]}
                            opacity={0.75}
                            filter={orbIdx === 1 ? 'url(#glowSoftMesh)' : undefined}
                          />
                        ))}
                      </g>
                    );
                  })}
                  <rect
                    x="885"
                    y={lane.y - 25}
                    width="225"
                    height="50"
                    rx="9"
                    fill={hoveredLaneIdx === lIdx ? `${lane.color}20` : 'rgba(15, 23, 42, 0.9)'}
                    stroke={hoveredLaneIdx === lIdx ? lane.color : 'rgba(148, 163, 184, 0.25)'}
                    strokeWidth={hoveredLaneIdx === lIdx ? '1.6' : '1'}
                  />
                  <text x="898" y={lane.y - 6} fill="#ffffff" fontSize="11.5" fontWeight="700" fontFamily="Plus Jakarta Sans, sans-serif">
                    {lane.label}
                  </text>
                  <text x="898" y={lane.y + 12} fill={lane.color} fontSize="9.5" fontFamily="JetBrains Mono, monospace">
                    {getLaneLiveMetric(lane.id)}
                  </text>
                </g>
              );
            })}
          </svg>
        </div>

        {selectedMeshChannel && (
          <div style={{
            marginTop: '0.8rem',
            padding: '0.85rem 1rem',
            borderRadius: 'var(--radius-sm)',
            background: 'rgba(10, 14, 24, 0.9)',
            border: `1px solid ${selectedMeshChannel.color}55`,
            display: 'grid',
            gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))',
            gap: '0.9rem',
            fontSize: '0.8rem'
          }}>
            <div><strong style={{ color: selectedMeshChannel.color }}>1. Input:</strong> <span style={{ color: '#e2e8f0' }}>{selectedMeshChannel.explain.what}</span></div>
            <div><strong style={{ color: '#38bdf8' }}>2. Routing:</strong> <span style={{ color: '#cbd5e1' }}>{selectedMeshChannel.explain.how}</span></div>
            <div><strong style={{ color: '#10b981' }}>3. Output:</strong> <span style={{ color: '#e2e8f0' }}>{selectedMeshChannel.explain.out}</span></div>
          </div>
        )}
      </div>

      {/* 2. 4 Dedicated Engine Step-by-Step Workflows */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '0.85rem', flexShrink: 0 }}>
        {Object.values(PIPELINES).map((p) => {
          const isActive = activePipelineKey === p.id;
          return (
            <button
              key={p.id}
              onClick={() => {
                setActivePipelineKey(p.id);
                setSelectedStepIdx(0);
                setIsPlaying(false);
              }}
              style={{
                textAlign: 'left',
                padding: '0.95rem 1rem',
                borderRadius: 'var(--radius-sm)',
                cursor: 'pointer',
                background: isActive ? `${p.color}18` : 'rgba(15, 23, 42, 0.75)',
                border: `1.5px solid ${isActive ? p.color : 'var(--border-subtle)'}`,
                boxShadow: isActive ? `0 0 20px ${p.color}25` : 'none',
                transition: 'all 0.2s ease',
                display: 'flex',
                flexDirection: 'column',
                gap: '0.35rem'
              }}
            >
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <span style={{ fontSize: '0.92rem', fontWeight: 700, color: '#fff' }}>
                  {p.icon} {p.title}
                </span>
                <span style={{
                  width: '8px',
                  height: '8px',
                  borderRadius: '50%',
                  background: p.color,
                  boxShadow: isActive ? `0 0 8px ${p.color}` : 'none'
                }} />
              </div>
              <div style={{ fontSize: '0.72rem', color: 'var(--text-secondary)' }}>{p.subtitle}</div>
              <div style={{ fontSize: '0.7rem', fontFamily: 'var(--font-mono)', color: p.color, marginTop: '0.2rem' }}>
                {getPipelineLiveBadge(p.id)}
              </div>
            </button>
          );
        })}
      </div>

      {/* Interactive Step-by-Step Visual Pipeline Diagram */}
      <div className="card-pro" style={{ padding: '1.25rem', flexShrink: 0 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.75rem', marginBottom: '0.85rem' }}>
          <div>
            <h3 style={{ margin: 0, fontSize: '1rem', fontWeight: 700, color: '#fff' }}>
              {activePipeline.icon} {activePipeline.title} Pipeline — How It Works
            </h3>
            <div style={{ fontSize: '0.78rem', color: 'var(--text-secondary)', marginTop: '0.2rem' }}>
              {activePipeline.summary}
            </div>
          </div>

          <button
            onClick={() => {
              if (!isPlaying) setSelectedStepIdx(0);
              setIsPlaying((v) => !v);
            }}
            className="btn btn-primary"
            style={{ fontSize: '0.75rem', padding: '0.36rem 0.85rem' }}
          >
            {isPlaying ? '⏹ Stop Walkthrough' : '▶ Animate Step-by-Step'}
          </button>
        </div>

        {/* Clean Visual SVG Flowchart (AiEdge-inspired clear boxes + bold arrows + mini illustrations) */}
        <div style={{ width: '100%', overflowX: 'auto', background: 'rgba(6, 9, 17, 0.92)', borderRadius: 'var(--radius-sm)', border: '1px solid var(--border-subtle)', padding: '0.75rem' }}>
          <svg viewBox="0 0 1115 245" style={{ width: '100%', minWidth: '820px', height: 'auto', display: 'block' }}>
            <defs>
              <marker id="flowArrow" markerWidth="9" markerHeight="9" refX="8" refY="4.5" orient="auto">
                <polygon points="0 0, 9 4.5, 0 9" fill="#38bdf8" />
              </marker>
              <marker id="flowArrowActive" markerWidth="9" markerHeight="9" refX="8" refY="4.5" orient="auto">
                <polygon points="0 0, 9 4.5, 0 9" fill={activePipeline.color} />
              </marker>
            </defs>

            {/* Top Progress Track */}
            <text x="20" y="34" fill="#94a3b8" fontSize="11" fontWeight="700" fontFamily="JetBrains Mono, monospace">
              STAGE-BY-STAGE EXECUTION FLOW (CLICK ANY BLOCK TO INSPECT):
            </text>

            {/* Connecting Arrows Between the 5 Stages */}
            {activePipeline.steps.slice(0, -1).map((st, idx) => {
              const next = activePipeline.steps[idx + 1];
              const x1 = st.x + st.w + 4;
              const y1 = st.y + st.h / 2;
              const x2 = next.x - 6;
              const isLit = selectedStepIdx >= idx + 1;
              return (
                <g key={`arr-${st.id}`}>
                  <line
                    x1={x1}
                    y1={y1}
                    x2={x2}
                    y2={y1}
                    stroke={isLit ? activePipeline.color : '#38bdf8'}
                    strokeWidth={isLit ? '2.8' : '2'}
                    strokeOpacity={isLit ? 0.95 : 0.45}
                    markerEnd={isLit ? 'url(#flowArrowActive)' : 'url(#flowArrow)'}
                  />
                  <circle r="3.2" fill={activePipeline.color}>
                    <animateMotion dur="1.5s" repeatCount="indefinite" path={`M ${x1} ${y1} L ${x2} ${y1}`} />
                  </circle>
                </g>
              );
            })}

            {/* 5 Visual Pipeline Cards */}
            {activePipeline.steps.map((st, idx) => {
              const isSel = selectedStepIdx === idx;
              return (
                <g
                  key={st.id}
                  onClick={() => {
                    setIsPlaying(false);
                    setSelectedStepIdx(idx);
                  }}
                  style={{ cursor: 'pointer' }}
                >
                  <rect
                    x={st.x}
                    y={st.y - 26}
                    width={st.w}
                    height={st.h + 26}
                    rx="10"
                    fill={isSel ? `${activePipeline.color}1c` : '#0f172a'}
                    stroke={isSel ? activePipeline.color : 'rgba(148,163,184,0.28)'}
                    strokeWidth={isSel ? '2.2' : '1.1'}
                  />
                  {/* Badge Pill */}
                  <rect
                    x={st.x + 12}
                    y={st.y - 14}
                    width={80}
                    height={18}
                    rx="4"
                    fill={isSel ? activePipeline.color : 'rgba(148,163,184,0.16)'}
                  />
                  <text
                    x={st.x + 52}
                    y={st.y - 2}
                    textAnchor="middle"
                    fill={isSel ? '#05070c' : '#cbd5e1'}
                    fontSize="9"
                    fontWeight="800"
                    fontFamily="JetBrains Mono, monospace"
                  >
                    {st.badge}
                  </text>

                  {/* Mini Visual Illustration */}
                  <g transform={`translate(${st.x + st.w / 2 - 14}, ${st.y + 14})`}>
                    <StepMiniVisual type={st.visual} color={isSel ? activePipeline.color : '#38bdf8'} />
                  </g>

                  {/* Step Title & Subtitle */}
                  <text
                    x={st.x + st.w / 2}
                    y={st.y + 66}
                    textAnchor="middle"
                    fill="#ffffff"
                    fontSize="12"
                    fontWeight="700"
                    fontFamily="Plus Jakarta Sans, sans-serif"
                  >
                    {st.title}
                  </text>
                  <text
                    x={st.x + st.w / 2}
                    y={st.y + 84}
                    textAnchor="middle"
                    fill="#94a3b8"
                    fontSize="9.5"
                    fontFamily="JetBrains Mono, monospace"
                  >
                    {st.sub}
                  </text>
                </g>
              );
            })}
          </svg>
        </div>

        {/* Selected Step Plain-English Breakdown */}
        <div style={{
          marginTop: '0.9rem',
          padding: '0.95rem 1.1rem',
          borderRadius: 'var(--radius-sm)',
          background: 'rgba(10, 14, 24, 0.9)',
          border: `1px solid ${activePipeline.color}55`,
          display: 'grid',
          gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))',
          gap: '1rem'
        }}>
          <div>
            <div style={{ fontSize: '0.68rem', fontWeight: 700, color: activePipeline.color, letterSpacing: '0.05em' }}>
              SELECTED STAGE: {activeStep.title.toUpperCase()}
            </div>
            <div style={{ fontSize: '0.84rem', color: '#e2e8f0', marginTop: '0.3rem', lineHeight: 1.55 }}>
              {activeStep.explain}
            </div>
          </div>
          <div>
            <div style={{ fontSize: '0.68rem', fontWeight: 700, color: '#38bdf8', letterSpacing: '0.05em' }}>
              REAL BACKEND IMPLEMENTATION
            </div>
            <div style={{ fontSize: '0.8rem', fontFamily: 'var(--font-mono)', color: '#cbd5e1', marginTop: '0.35rem' }}>
              {activeStep.module}
            </div>
          </div>
          <div>
            <div style={{ fontSize: '0.68rem', fontWeight: 700, color: '#10b981', letterSpacing: '0.05em' }}>
              LIVE SYSTEM STATUS
            </div>
            <div style={{ fontSize: '0.8rem', fontFamily: 'var(--font-mono)', color: '#34d399', marginTop: '0.35rem' }}>
              {getPipelineLiveBadge(activePipelineKey)}
            </div>
          </div>
        </div>
      </div>

      {/* Live Execution Trace Console */}
      <div className="card-pro" style={{ padding: '1.25rem', flexShrink: 0 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.75rem', marginBottom: '0.85rem' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.6rem' }}>
            <h3 style={{ margin: 0, fontSize: '0.95rem', fontWeight: 700, color: '#fff' }}>
              📡 Live Execution Trace Stream
            </h3>
            <span style={{ fontSize: '0.72rem', fontFamily: 'var(--font-mono)', color: 'var(--text-muted)' }}>
              ({filteredEvents.length} events)
            </span>
          </div>

          <div style={{ display: 'flex', gap: '0.35rem', flexWrap: 'wrap', alignItems: 'center' }}>
            {['ALL', 'RAG & LLM', 'AGENT', 'BUG HUNTER', 'AST ENGINE', 'GUARDRAILS', 'EVALUATOR'].map((f) => (
              <button
                key={f}
                onClick={() => setSubsystemFilter(f)}
                style={{
                  padding: '0.22rem 0.55rem',
                  fontSize: '0.68rem',
                  fontFamily: 'var(--font-mono)',
                  borderRadius: '4px',
                  cursor: 'pointer',
                  background: subsystemFilter === f ? 'rgba(6, 182, 212, 0.2)' : 'rgba(15, 23, 42, 0.7)',
                  border: `1px solid ${subsystemFilter === f ? '#06b6d4' : 'var(--border-subtle)'}`,
                  color: subsystemFilter === f ? '#22d3ee' : 'var(--text-muted)'
                }}
              >
                {f}
              </button>
            ))}
            <button onClick={handleClearTrace} className="btn btn-secondary" style={{ fontSize: '0.68rem', padding: '0.22rem 0.55rem' }}>
              Clear
            </button>
          </div>
        </div>

        <div style={{
          background: '#05070d',
          border: '1px solid var(--border-subtle)',
          borderRadius: 'var(--radius-sm)',
          padding: '0.75rem',
          maxHeight: '260px',
          overflowY: 'auto',
          fontFamily: 'var(--font-mono)',
          fontSize: '0.74rem',
          display: 'flex',
          flexDirection: 'column',
          gap: '0.35rem'
        }}>
          {filteredEvents.length === 0 ? (
            <div style={{ color: 'var(--text-muted)', padding: '1rem', textAlign: 'center' }}>
              Waiting for live events... Use Bug Hunter, AI Debugger, Guardrails, or Agent Studio to see live traces!
            </div>
          ) : (
            filteredEvents.map((ev) => (
              <div key={ev.id} style={{
                display: 'flex',
                alignItems: 'center',
                gap: '0.6rem',
                padding: '0.35rem 0.5rem',
                borderRadius: '4px',
                background: 'rgba(255,255,255,0.02)',
                borderLeft: `3px solid ${ev.status === 'ok' ? '#10b981' : '#f43f5e'}`
              }}>
                <span style={{ color: 'var(--text-dim)', minWidth: '62px' }}>{ev.time}</span>
                <span style={{
                  minWidth: '96px',
                  textAlign: 'center',
                  padding: '0.1rem 0.35rem',
                  borderRadius: '3px',
                  background: 'rgba(99, 102, 241, 0.15)',
                  color: '#a5b4fc',
                  fontSize: '0.66rem',
                  fontWeight: 700
                }}>
                  {ev.subsystem}
                </span>
                <span style={{ color: '#e2e8f0', fontWeight: 600 }}>{ev.stage}</span>
                <span style={{ color: 'var(--text-secondary)', flex: 1 }}>{ev.detail}</span>
                {ev.latency_ms !== null && ev.latency_ms !== undefined && (
                  <span style={{ color: '#34d399', fontWeight: 600 }}>{ev.latency_ms}ms</span>
                )}
              </div>
            ))
          )}
        </div>
      </div>
    </div>
  );
}
