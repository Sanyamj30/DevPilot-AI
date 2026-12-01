import React, { useState, useEffect, useMemo } from 'react';

const LAYERS = [
  { key: 'Entrypoints & Routes', color: '#38bdf8', icon: '🚀' },
  { key: 'Core Services', color: '#818cf8', icon: '⚙️' },
  { key: 'Models & Config', color: '#f59e0b', icon: '🗄️' },
  { key: 'Tests & QA', color: '#10b981', icon: '🧪' }
];

export default function AIDebugger({ models = [] }) {
  const availableModels = models.length > 0 ? models : ['qwen2.5-coder:1.5b', 'starcoder2:3b', 'codellama:latest'];
  const [selectedModel, setSelectedModel] = useState(
    availableModels.includes('qwen2.5-coder:1.5b') ? 'qwen2.5-coder:1.5b' : availableModels[0]
  );

  const [repositories, setRepositories] = useState([]);
  const [selectedRepo, setSelectedRepo] = useState(() => {
    return sessionStorage.getItem('devpilot_active_repo') || localStorage.getItem('devpilot_active_repo') || 'sample_project';
  });

  const [workflow, setWorkflow] = useState(null);
  const [loading, setLoading] = useState(false);
  const [selectedFile, setSelectedFile] = useState(null);

  // On-demand LLM file deep scan (zero tokens used until clicked)
  const [aiScanLoading, setAiScanLoading] = useState(false);
  const [aiDiscoveredBugs, setAiDiscoveredBugs] = useState([]);

  // On-demand "AI Fixes" diff state (zero tokens used until clicked)
  const [fixingBugId, setFixingBugId] = useState(null);
  const [activeFix, setActiveFix] = useState(null);
  const [applyingFix, setApplyingFix] = useState(false);
  const [errorMsg, setErrorMsg] = useState(null);

  const fetchRepositories = async () => {
    try {
      const res = await fetch('/api/repositories');
      if (res.ok) {
        const data = await res.json();
        const repos = data.repositories || [];
        setRepositories(repos);
        if (repos.length > 0 && !repos.some((r) => r.repo_id === selectedRepo)) {
          const fallback = repos[0].repo_id;
          setSelectedRepo(fallback);
        }
      }
    } catch (e) {
      console.error('Failed to load repo catalog:', e);
    }
  };

  const loadRepoWorkflow = async (repoId) => {
    const target = repoId || selectedRepo;
    setLoading(true);
    setErrorMsg(null);
    setSelectedFile(null);
    setAiDiscoveredBugs([]);
    setActiveFix(null);
    try {
      const res = await fetch(`/api/debugger/repo-workflow?repo_id=${encodeURIComponent(target)}`);
      const data = await res.json();
      if (res.ok) {
        setWorkflow(data);
      } else {
        setErrorMsg(data.error || 'Failed to load repository workflow');
      }
    } catch (e) {
      setErrorMsg(e.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchRepositories();
    loadRepoWorkflow(selectedRepo);
  }, []);

  const handleSelectRepo = (repoId) => {
    setSelectedRepo(repoId);
    sessionStorage.setItem('devpilot_active_repo', repoId);
    localStorage.setItem('devpilot_active_repo', repoId);
    loadRepoWorkflow(repoId);
  };

  const handleDeepAiScanFile = async () => {
    const targetFile = selectedFile || workflow?.nodes?.[0]?.path;
    if (!targetFile || aiScanLoading) return;
    setAiScanLoading(true);
    setErrorMsg(null);
    try {
      const res = await fetch('/api/debugger/ai-scan-file', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          repo_id: selectedRepo,
          file: targetFile,
          model: selectedModel
        })
      });
      const data = await res.json();
      if (res.ok && data.success) {
        setAiDiscoveredBugs(data.ai_bugs || []);
      } else {
        setErrorMsg(data.error || 'AI file scan failed');
      }
    } catch (e) {
      setErrorMsg(e.message);
    } finally {
      setAiScanLoading(false);
    }
  };

  const handleRunAiFix = async (bug) => {
    setFixingBugId(bug.bug_id);
    setErrorMsg(null);
    try {
      const res = await fetch('/api/debugger/ai-fix', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          repo_id: selectedRepo,
          bug,
          model: selectedModel
        })
      });
      const data = await res.json();
      if (res.ok && data.success) {
        setActiveFix(data);
        // Refresh workflow changes list for this repo only
        const wfRes = await fetch(`/api/debugger/repo-workflow?repo_id=${encodeURIComponent(selectedRepo)}`);
        if (wfRes.ok) {
          setWorkflow(await wfRes.json());
        }
      } else {
        setErrorMsg(data.error || 'Failed to generate AI fix');
      }
    } catch (e) {
      setErrorMsg(e.message);
    } finally {
      setFixingBugId(null);
    }
  };

  const handleApplyFix = async (fixObj) => {
    if (!fixObj || applyingFix) return;
    setApplyingFix(true);
    setErrorMsg(null);
    try {
      const res = await fetch('/api/debugger/apply-fix', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          repo_id: selectedRepo,
          fix_id: fixObj.fix_id,
          file: fixObj.file,
          fixed_content: fixObj.fixed_content
        })
      });
      const data = await res.json();
      if (res.ok && data.success) {
        setActiveFix((prev) => (prev ? { ...prev, applied: true } : prev));
        await loadRepoWorkflow(selectedRepo);
      } else {
        setErrorMsg(data.error || 'Failed to apply fix to disk');
      }
    } catch (e) {
      setErrorMsg(e.message);
    } finally {
      setApplyingFix(false);
    }
  };

  const nodesByLayer = useMemo(() => {
    const grouped = {};
    LAYERS.forEach((l) => { grouped[l.key] = []; });
    const edgeCounts = {};
    (workflow?.edges || []).forEach((e) => {
      edgeCounts[e.from] = (edgeCounts[e.from] || 0) + 1;
      edgeCounts[e.to] = (edgeCounts[e.to] || 0) + 1;
    });

    (workflow?.nodes || []).forEach((n) => {
      if (n.label === '__init__.py' && n.lines <= 3 && n.bug_count === 0) return;
      if (!grouped[n.layer]) grouped[n.layer] = [];
      grouped[n.layer].push({ ...n, degree: edgeCounts[n.path] || 0 });
    });

    // Prioritize modules with bugs, high connectivity, or more code
    LAYERS.forEach((l) => {
      grouped[l.key].sort((a, b) => (b.bug_count * 10 + b.degree * 2 + b.lines * 0.01) - (a.bug_count * 10 + a.degree * 2 + a.lines * 0.01));
    });
    return grouped;
  }, [workflow]);

  // Precompute clean SVG Flowchart positions (4 columns x up to 4 top nodes per column)
  const flowchartLayout = useMemo(() => {
    const colXs = [30, 290, 550, 810];
    const nodeW = 205;
    const nodeH = 56;
    const positioned = [];
    const posMap = {};

    LAYERS.forEach((layer, cIdx) => {
      const topNodes = (nodesByLayer[layer.key] || []).slice(0, 4);
      topNodes.forEach((n, rIdx) => {
        const x = colXs[cIdx];
        const y = 66 + rIdx * 74;
        const item = { ...n, x, y, w: nodeW, h: nodeH, color: layer.color };
        positioned.push(item);
        posMap[n.path] = item;
      });
    });

    const visibleEdges = [];
    (workflow?.edges || []).forEach((ed) => {
      const src = posMap[ed.from];
      const dst = posMap[ed.to];
      if (src && dst && src.path !== dst.path) {
        visibleEdges.push({ from: src, to: dst });
      }
    });

    return { positioned, visibleEdges, colXs, nodeW, nodeH };
  }, [nodesByLayer, workflow]);

  const combinedBugs = useMemo(() => {
    const base = workflow?.bugs || [];
    const merged = [...aiDiscoveredBugs, ...base];
    if (!selectedFile) return merged;
    return merged.filter((b) => b.file === selectedFile);
  }, [workflow, aiDiscoveredBugs, selectedFile]);

  const repoChanges = workflow?.changes || [];

  const getSeverityColor = (sev) => {
    if (sev === 'CRITICAL') return '#f43f5e';
    if (sev === 'HIGH') return '#f59e0b';
    if (sev === 'MEDIUM') return '#38bdf8';
    return '#94a3b8';
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '1.25rem', paddingBottom: '3.5rem', width: '100%' }}>
      {/* Top Header + Model Selector */}
      <div className="card-pro" style={{ padding: '1.25rem', flexShrink: 0 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '1rem' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem' }}>
            <div style={{
              width: '34px',
              height: '34px',
              borderRadius: 'var(--radius-sm)',
              background: 'rgba(16, 185, 129, 0.14)',
              border: '1px solid rgba(16, 185, 129, 0.35)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              color: '#34d399'
            }}>
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <path d="M12 20h9" />
                <path d="M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z" />
              </svg>
            </div>
            <div>
              <h2 style={{ fontSize: '1.18rem', fontWeight: 700, color: '#fff', margin: 0 }}>
                AI Debugger, Repo Workflow & Scoped Diff Engine
              </h2>
              <div style={{ fontSize: '0.76rem', color: 'var(--text-secondary)', marginTop: '0.15rem' }}>
                Select a repository from the catalog below. LLM runs on-demand when you click "AI Fixes" to save tokens.
              </div>
            </div>
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: '0.6rem', flexWrap: 'wrap' }}>
            <select
              value={selectedModel}
              onChange={(e) => setSelectedModel(e.target.value)}
              style={{
                background: 'var(--bg-surface)',
                border: '1px solid var(--border-subtle)',
                borderRadius: 'var(--radius-sm)',
                padding: '0.38rem 0.65rem',
                color: '#fff',
                fontSize: '0.78rem',
                fontFamily: 'var(--font-mono)'
              }}
            >
              {availableModels.map((m) => (
                <option key={m} value={m}>{m}</option>
              ))}
            </select>
            <button onClick={() => loadRepoWorkflow(selectedRepo)} disabled={loading} className="btn btn-secondary" style={{ fontSize: '0.76rem', padding: '0.38rem 0.75rem' }}>
              {loading ? 'Scanning...' : '🔄 Refresh Repo'}
            </button>
          </div>
        </div>

        {/* Repository Catalog Strip */}
        <div style={{ marginTop: '1rem', paddingTop: '0.9rem', borderTop: '1px solid var(--border-subtle)' }}>
          <div style={{ fontSize: '0.68rem', fontWeight: 700, color: 'var(--text-muted)', letterSpacing: '0.05em', marginBottom: '0.5rem' }}>
            REPOSITORY CATALOG ({repositories.length} INDEXED REPOS — CHANGES ISOLATED PER REPO)
          </div>
          <div style={{ display: 'flex', gap: '0.55rem', flexWrap: 'wrap' }}>
            {repositories.map((repo) => {
              const isSelected = repo.repo_id === selectedRepo;
              return (
                <button
                  key={repo.repo_id}
                  onClick={() => handleSelectRepo(repo.repo_id)}
                  style={{
                    padding: '0.45rem 0.8rem',
                    borderRadius: 'var(--radius-sm)',
                    cursor: 'pointer',
                    textAlign: 'left',
                    background: isSelected ? 'rgba(6, 182, 212, 0.16)' : 'rgba(15, 23, 42, 0.7)',
                    border: `1px solid ${isSelected ? '#06b6d4' : 'var(--border-subtle)'}`,
                    color: isSelected ? '#fff' : 'var(--text-secondary)',
                    display: 'flex',
                    alignItems: 'center',
                    gap: '0.45rem',
                    fontSize: '0.76rem'
                  }}
                >
                  <span>📁</span>
                  <span style={{ fontWeight: isSelected ? 700 : 500 }}>{repo.repo_id}</span>
                  <span style={{ fontSize: '0.66rem', fontFamily: 'var(--font-mono)', color: isSelected ? '#22d3ee' : 'var(--text-muted)' }}>
                    ({repo.total_files}f)
                  </span>
                </button>
              );
            })}
          </div>
        </div>

        {errorMsg && (
          <div style={{ marginTop: '0.75rem', padding: '0.55rem 0.75rem', background: 'rgba(244,63,94,0.12)', border: '1px solid rgba(244,63,94,0.35)', borderRadius: '6px', color: '#fb7185', fontSize: '0.78rem' }}>
            ⚠️ {errorMsg}
          </div>
        )}
      </div>

      {/* Repo Workflow Flowchart (100% Built from Selected Repo's AST & Imports) */}
      <div className="card-pro" style={{ padding: '1.25rem', flexShrink: 0 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.75rem', marginBottom: '1rem' }}>
          <div>
            <h3 style={{ margin: 0, fontSize: '0.96rem', fontWeight: 700, color: '#fff' }}>
              🗺️ Workflow Flowchart — <span style={{ color: 'var(--accent-cyan)' }}>{workflow?.repo_id || selectedRepo}</span>
            </h3>
            <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)', marginTop: '0.15rem' }}>
              Dynamically generated from AST imports & symbols • {workflow?.nodes?.length || 0} code modules • {workflow?.edges?.length || 0} dependency edges • Health: {workflow?.health_score ?? 100}/100
            </div>
          </div>

          <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'center' }}>
            {selectedFile && (
              <button onClick={() => setSelectedFile(null)} className="btn btn-secondary" style={{ fontSize: '0.72rem', padding: '0.3rem 0.65rem' }}>
                Clear File Filter ({selectedFile.split('/').pop()})
              </button>
            )}
            <button
              onClick={handleDeepAiScanFile}
              disabled={aiScanLoading || !(selectedFile || workflow?.nodes?.[0]?.path)}
              className="btn btn-primary"
              style={{ fontSize: '0.74rem', padding: '0.35rem 0.8rem' }}
            >
              {aiScanLoading
                ? `🧠 LLM Reading ${(selectedFile || workflow?.nodes?.[0]?.label || 'file')}...`
                : `🧠 Deep LLM Scan (${selectedFile ? selectedFile.split('/').pop() : 'Top File'})`}
            </button>
          </div>
        </div>

        {/* Plain-English 1-Line Summary */}
        <div style={{
          padding: '0.65rem 0.9rem',
          marginBottom: '0.9rem',
          borderRadius: 'var(--radius-sm)',
          background: 'rgba(56, 189, 248, 0.07)',
          border: '1px solid rgba(56, 189, 248, 0.22)',
          fontSize: '0.8rem',
          color: '#e2e8f0',
          lineHeight: 1.5
        }}>
          💡 <strong style={{ color: '#38bdf8' }}>How this repo works:</strong>{' '}
          {(nodesByLayer['Entrypoints & Routes']?.length || 0) > 0
            ? `Execution starts at ${nodesByLayer['Entrypoints & Routes'].slice(0, 2).map((n) => n.label).join(' / ')}, `
            : 'Execution flows '}
          {(nodesByLayer['Core Services']?.length || 0) > 0
            ? `processes through ${nodesByLayer['Core Services'].length} core service modules (e.g. ${nodesByLayer['Core Services'].slice(0, 2).map((n) => n.label).join(', ')}), `
            : ''}
          {(nodesByLayer['Models & Config']?.length || 0) > 0
            ? `uses ${nodesByLayer['Models & Config'].slice(0, 2).map((n) => n.label).join(', ')} for models/config, `
            : ''}
          and currently has <strong style={{ color: (workflow?.bugs?.length || 0) > 0 ? '#fb7185' : '#34d399' }}>{workflow?.bugs?.length || 0} detected bug(s)</strong>. Click any box below to inspect its bugs!
        </div>

        {/* Clean Visual SVG Flowchart (Zero Clutter) */}
        <div style={{ width: '100%', overflowX: 'auto', background: 'rgba(6, 9, 17, 0.9)', borderRadius: 'var(--radius-sm)', border: '1px solid var(--border-subtle)', padding: '0.75rem' }}>
          {flowchartLayout.positioned.length === 0 ? (
            <div style={{ padding: '2rem', textAlign: 'center', color: 'var(--text-muted)', fontSize: '0.82rem' }}>
              No Python/JS code modules found in "{workflow?.repo_id || selectedRepo}" to build a flowchart.
            </div>
          ) : (
            <svg viewBox="0 0 1045 375" style={{ width: '100%', minWidth: '780px', height: 'auto', display: 'block' }}>
              <defs>
                <marker id="arrowHead" markerWidth="8" markerHeight="8" refX="7" refY="3.5" orient="auto">
                  <polygon points="0 0, 8 3.5, 0 7" fill="#64748b" />
                </marker>
                <marker id="arrowHeadActive" markerWidth="8" markerHeight="8" refX="7" refY="3.5" orient="auto">
                  <polygon points="0 0, 8 3.5, 0 7" fill="#22d3ee" />
                </marker>
              </defs>

              {/* Column Headers + Stage Connector Arrows */}
              {LAYERS.map((layer, idx) => {
                const x = flowchartLayout.colXs[idx];
                const totalInLayer = nodesByLayer[layer.key]?.length || 0;
                return (
                  <g key={layer.key}>
                    <rect x={x} y={10} width={flowchartLayout.nodeW} height={36} rx="7" fill="rgba(15, 23, 42, 0.9)" stroke={`${layer.color}66`} strokeWidth="1" />
                    <text x={x + 12} y={32} fill={layer.color} fontSize="11.5" fontWeight="700" fontFamily="Plus Jakarta Sans, sans-serif">
                      {layer.icon} {layer.key} ({totalInLayer})
                    </text>
                    {idx < LAYERS.length - 1 && (
                      <line
                        x1={x + flowchartLayout.nodeW + 8}
                        y1={28}
                        x2={flowchartLayout.colXs[idx + 1] - 8}
                        y2={28}
                        stroke="#475569"
                        strokeWidth="1.5"
                        markerEnd="url(#arrowHead)"
                      />
                    )}
                  </g>
                );
              })}

              {/* Real Import Dependency Arrows */}
              {flowchartLayout.visibleEdges.map((ed, i) => {
                const isConnected = selectedFile && (ed.from.path === selectedFile || ed.to.path === selectedFile);
                const dimmed = selectedFile && !isConnected;
                const x1 = ed.from.x + ed.from.w;
                const y1 = ed.from.y + ed.from.h / 2;
                const x2 = ed.to.x;
                const y2 = ed.to.y + ed.to.h / 2;
                const sameCol = ed.from.x === ed.to.x;
                const d = sameCol
                  ? `M ${ed.from.x + ed.from.w / 2} ${ed.from.y + ed.from.h} C ${ed.from.x - 28} ${(y1 + y2) / 2}, ${ed.to.x - 28} ${(y1 + y2) / 2}, ${ed.to.x + ed.to.w / 2} ${ed.to.y}`
                  : `M ${x1} ${y1} C ${(x1 + x2) / 2} ${y1}, ${(x1 + x2) / 2} ${y2}, ${x2} ${y2}`;
                return (
                  <path
                    key={i}
                    d={d}
                    fill="none"
                    stroke={isConnected ? '#22d3ee' : '#475569'}
                    strokeWidth={isConnected ? 2.2 : 1.2}
                    strokeOpacity={dimmed ? 0.12 : isConnected ? 0.95 : 0.45}
                    markerEnd={isConnected ? 'url(#arrowHeadActive)' : 'url(#arrowHead)'}
                  />
                );
              })}

              {/* Module Nodes */}
              {flowchartLayout.positioned.map((node) => {
                const isSel = selectedFile === node.path;
                return (
                  <g
                    key={node.path}
                    onClick={() => setSelectedFile(isSel ? null : node.path)}
                    style={{ cursor: 'pointer' }}
                  >
                    <rect
                      x={node.x}
                      y={node.y}
                      width={node.w}
                      height={node.h}
                      rx="8"
                      fill={isSel ? 'rgba(6, 182, 212, 0.16)' : '#0f172a'}
                      stroke={isSel ? '#22d3ee' : node.bug_count > 0 ? '#f43f5e' : 'rgba(148,163,184,0.28)'}
                      strokeWidth={isSel ? '2' : node.bug_count > 0 ? '1.5' : '1'}
                    />
                    <text x={node.x + 11} y={node.y + 22} fill="#ffffff" fontSize="11.5" fontWeight="700" fontFamily="JetBrains Mono, monospace">
                      {node.label.length > 20 ? `${node.label.slice(0, 18)}..` : node.label}
                    </text>
                    <text x={node.x + 11} y={node.y + 41} fill="#94a3b8" fontSize="9.5" fontFamily="JetBrains Mono, monospace">
                      {node.symbols.length > 0 ? node.symbols.slice(0, 2).join(', ').slice(0, 25) : `${node.lines} lines`}
                    </text>
                    {node.bug_count > 0 && (
                      <g>
                        <rect x={node.x + node.w - 52} y={node.y + 8} width="44" height="18" rx="9" fill="rgba(244,63,94,0.22)" stroke="#f43f5e" strokeWidth="0.8" />
                        <text x={node.x + node.w - 30} y={node.y + 20} textAnchor="middle" fill="#fda4af" fontSize="9" fontWeight="700" fontFamily="Plus Jakarta Sans, sans-serif">
                          {node.bug_count} bug{node.bug_count > 1 ? 's' : ''}
                        </text>
                      </g>
                    )}
                  </g>
                );
              })}
            </svg>
          )}
        </div>
      </div>

      {/* Main Debugger Split: Detected Bugs + On-Demand AI Fixes Diff Viewer */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(380px, 1fr))', gap: '1.25rem', flexShrink: 0 }}>
        {/* Left: Real Bugs & Mistakes with "AI Fixes" button */}
        <div className="card-pro" style={{ padding: '1.25rem', display: 'flex', flexDirection: 'column', gap: '0.75rem' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <h3 style={{ margin: 0, fontSize: '0.95rem', fontWeight: 700, color: '#fff' }}>
              🐛 Real Bugs Found ({combinedBugs.length})
            </h3>
            <span style={{ fontSize: '0.7rem', color: 'var(--text-muted)', fontFamily: 'var(--font-mono)' }}>
              {selectedFile ? selectedFile.split('/').pop() : 'All files in repo'}
            </span>
          </div>

          <div style={{ display: 'flex', flexDirection: 'column', gap: '0.6rem', maxHeight: '440px', overflowY: 'auto' }}>
            {combinedBugs.length === 0 ? (
              <div style={{ padding: '1.25rem', textAlign: 'center', color: 'var(--text-muted)', fontSize: '0.8rem', background: 'rgba(15,23,42,0.5)', borderRadius: '6px' }}>
                ✅ No static bugs found {selectedFile ? `in ${selectedFile}` : 'in this repo'}. Click "🧠 Deep LLM Scan" above to have the LLM inspect logic edge cases!
              </div>
            ) : (
              combinedBugs.map((bug) => (
                <div key={`${bug.bug_id}-${bug.file}-${bug.line}`} style={{
                  padding: '0.85rem',
                  borderRadius: 'var(--radius-sm)',
                  background: 'rgba(15, 23, 42, 0.75)',
                  border: `1px solid ${getSeverityColor(bug.severity)}44`,
                  display: 'flex',
                  flexDirection: 'column',
                  gap: '0.45rem'
                }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '0.5rem' }}>
                    <span style={{ fontSize: '0.68rem', fontWeight: 700, padding: '0.1rem 0.45rem', borderRadius: '4px', background: `${getSeverityColor(bug.severity)}22`, color: getSeverityColor(bug.severity) }}>
                      {bug.severity} • {bug.source === 'llm' ? 'LLM AUDIT' : bug.cwe || 'AST'}
                    </span>
                    <button
                      onClick={() => handleRunAiFix(bug)}
                      disabled={fixingBugId === bug.bug_id}
                      className="btn btn-primary"
                      style={{ fontSize: '0.72rem', padding: '0.28rem 0.7rem' }}
                    >
                      {fixingBugId === bug.bug_id ? '⏳ Generating Fix...' : '⚡ AI Fixes'}
                    </button>
                  </div>
                  <div style={{ fontSize: '0.84rem', fontWeight: 700, color: '#fff' }}>{bug.title}</div>
                  <div style={{ fontSize: '0.72rem', fontFamily: 'var(--font-mono)', color: 'var(--accent-cyan)' }}>
                    📄 {bug.file}:{bug.line}
                  </div>
                  <div style={{ fontSize: '0.76rem', color: 'var(--text-secondary)', lineHeight: 1.45 }}>
                    {bug.description}
                  </div>
                </div>
              ))
            )}
          </div>
        </div>

        {/* Right: Code Diff & What Was Wrong vs What Fix Given */}
        <div className="card-pro" style={{ padding: '1.25rem', display: 'flex', flexDirection: 'column', gap: '0.85rem' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.5rem' }}>
            <h3 style={{ margin: 0, fontSize: '0.95rem', fontWeight: 700, color: '#fff' }}>
              🔍 Code Diff: Bug vs AI Fix
            </h3>
            {activeFix && !activeFix.applied && (
              <button
                onClick={() => handleApplyFix(activeFix)}
                disabled={applyingFix}
                className="btn"
                style={{
                  fontSize: '0.74rem',
                  padding: '0.32rem 0.8rem',
                  background: 'rgba(16, 185, 129, 0.18)',
                  border: '1px solid rgba(16, 185, 129, 0.45)',
                  color: '#34d399',
                  fontWeight: 700
                }}
              >
                {applyingFix ? 'Applying...' : '✅ Apply Fix to Repo'}
              </button>
            )}
            {activeFix?.applied && (
              <span className="badge badge-success" style={{ fontSize: '0.72rem' }}>
                ✅ Applied to {activeFix.repo_id}
              </span>
            )}
          </div>

          {!activeFix ? (
            <div style={{ padding: '2rem 1rem', textAlign: 'center', color: 'var(--text-muted)', fontSize: '0.82rem', background: 'rgba(15,23,42,0.5)', borderRadius: '6px' }}>
              Press <strong style={{ color: '#fff' }}>"⚡ AI Fixes"</strong> on any bug on the left to inspect what was wrong in the old code, generate a syntax-verified fix, and view the exact code diff.
            </div>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem' }}>
              <div style={{ padding: '0.65rem 0.8rem', borderRadius: '6px', background: 'rgba(244,63,94,0.08)', border: '1px solid rgba(244,63,94,0.28)' }}>
                <div style={{ fontSize: '0.68rem', fontWeight: 700, color: '#fb7185', marginBottom: '0.2rem' }}>
                  🔴 WHAT WAS WRONG (OLD CODE)
                </div>
                <div style={{ fontSize: '0.78rem', color: '#e2e8f0', lineHeight: 1.45 }}>{activeFix.what_was_wrong}</div>
              </div>

              <div style={{ padding: '0.65rem 0.8rem', borderRadius: '6px', background: 'rgba(16,185,129,0.08)', border: '1px solid rgba(16,185,129,0.28)' }}>
                <div style={{ fontSize: '0.68rem', fontWeight: 700, color: '#34d399', marginBottom: '0.2rem' }}>
                  🟢 WHAT FIX DEVPILOT GAVE (DIFFERENCE)
                </div>
                <div style={{ fontSize: '0.78rem', color: '#e2e8f0', lineHeight: 1.45 }}>{activeFix.what_fix_given}</div>
              </div>

              <div style={{
                background: '#05070d',
                border: '1px solid var(--border-subtle)',
                borderRadius: '6px',
                padding: '0.7rem',
                maxHeight: '270px',
                overflowY: 'auto',
                fontFamily: 'var(--font-mono)',
                fontSize: '0.73rem',
                lineHeight: 1.5
              }}>
                {(activeFix.diff_lines || []).length === 0 ? (
                  <div style={{ color: 'var(--text-muted)' }}>No textual diff lines generated.</div>
                ) : (
                  activeFix.diff_lines.map((ln, idx) => {
                    const isAdd = ln.startsWith('+') && !ln.startsWith('+++');
                    const isDel = ln.startsWith('-') && !ln.startsWith('---');
                    const isHdr = ln.startsWith('@@') || ln.startsWith('---') || ln.startsWith('+++');
                    return (
                      <div key={idx} style={{
                        whiteSpace: 'pre-wrap',
                        padding: '0 0.35rem',
                        background: isAdd ? 'rgba(16,185,129,0.14)' : isDel ? 'rgba(244,63,94,0.14)' : 'transparent',
                        color: isAdd ? '#6ee7b7' : isDel ? '#fda4af' : isHdr ? '#38bdf8' : '#94a3b8'
                      }}>
                        {ln}
                      </div>
                    );
                  })
                )}
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Repo-Scoped Change History (Strictly isolated to selectedRepo) */}
      <div className="card-pro" style={{ padding: '1.25rem', flexShrink: 0 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.75rem' }}>
          <h3 style={{ margin: 0, fontSize: '0.95rem', fontWeight: 700, color: '#fff' }}>
            📜 Changes & Fixes for <span style={{ color: 'var(--accent-cyan)' }}>{selectedRepo}</span> ({repoChanges.length})
          </h3>
          <span style={{ fontSize: '0.7rem', color: 'var(--text-muted)', fontFamily: 'var(--font-mono)' }}>
            Strictly isolated per repository
          </span>
        </div>

        {repoChanges.length === 0 ? (
          <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>
            No AI fixes recorded yet for "{selectedRepo}". Click "⚡ AI Fixes" on any bug above to generate & view diffs for this repo.
          </div>
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '0.5rem' }}>
            {repoChanges.map((ch) => (
              <div
                key={ch.fix_id}
                onClick={() => setActiveFix(ch)}
                style={{
                  padding: '0.65rem 0.85rem',
                  borderRadius: '6px',
                  background: 'rgba(15, 23, 42, 0.7)',
                  border: `1px solid ${activeFix?.fix_id === ch.fix_id ? '#06b6d4' : 'var(--border-subtle)'}`,
                  cursor: 'pointer',
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  flexWrap: 'wrap',
                  gap: '0.5rem'
                }}
              >
                <div>
                  <div style={{ fontSize: '0.8rem', fontWeight: 700, color: '#fff' }}>
                    {ch.bug_title} <span style={{ color: 'var(--accent-cyan)', fontFamily: 'var(--font-mono)', fontSize: '0.72rem' }}>({ch.file}:{ch.line})</span>
                  </div>
                  <div style={{ fontSize: '0.72rem', color: 'var(--text-secondary)', marginTop: '0.15rem' }}>
                    {ch.what_fix_given}
                  </div>
                </div>
                <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                  <span className={`badge ${ch.applied ? 'badge-success' : 'badge-info'}`} style={{ fontSize: '0.68rem' }}>
                    {ch.applied ? '✅ Applied' : 'Diff Ready'}
                  </span>
                  <span style={{ fontSize: '0.68rem', color: 'var(--text-muted)', fontFamily: 'var(--font-mono)' }}>
                    {ch.timestamp}
                  </span>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
