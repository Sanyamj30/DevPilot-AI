import React, { useState, useEffect, useMemo } from 'react';

export default function BugHunter() {
  const [repositories, setRepositories] = useState([]);
  const [selectedRepo, setSelectedRepo] = useState(() => {
    return sessionStorage.getItem('devpilot_active_repo') || localStorage.getItem('devpilot_active_repo') || 'legalaid-legal-research-workspace-main (3)';
  });
  const [scanData, setScanData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const [severityFilter, setSeverityFilter] = useState('ALL'); // ALL, CRITICAL, HIGH, MEDIUM, LOW
  const [viewMode, setViewMode] = useState('grouped'); // 'grouped' or 'flat'
  const [expandedGroups, setExpandedGroups] = useState({}); // { [groupKey]: boolean }
  
  // Fix generation & application state
  const [activeFix, setActiveFix] = useState({}); // { [bug_id]: { loading, diff, explanation, fixed_content, applied } }

  const fetchRepositories = async () => {
    try {
      const res = await fetch('/api/repositories');
      if (res.ok) {
        const data = await res.json();
        setRepositories(data.repositories || []);
      }
    } catch (e) {
      console.error('Failed to load repositories:', e);
    }
  };

  const runScan = async (repoId) => {
    const target = repoId || selectedRepo;
    setLoading(true);
    try {
      const res = await fetch(`/api/bugs/scan?repo_id=${encodeURIComponent(target)}`);
      if (res.ok) {
        const data = await res.json();
        setScanData(data);
        // Auto-expand all groups by default
        const initExpanded = {};
        (data.bugs || []).forEach(b => {
          initExpanded[b.title] = true;
        });
        setExpandedGroups(initExpanded);
      } else {
        console.error('Scan request failed:', res.status);
      }
    } catch (e) {
      console.error('Error running bug scan:', e);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchRepositories();
    runScan(selectedRepo);
  }, []);

  const handleRepoChange = (newRepo) => {
    setSelectedRepo(newRepo);
    sessionStorage.setItem('devpilot_active_repo', newRepo);
    localStorage.setItem('devpilot_active_repo', newRepo);
    setActiveFix({});
    runScan(newRepo);
  };

  const handleGenerateFix = async (bug) => {
    const bId = bug.bug_id;
    setActiveFix(prev => ({ ...prev, [bId]: { loading: true } }));
    try {
      const res = await fetch('/api/bugs/generate-fix', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ bug, repo_id: selectedRepo })
      });
      const data = await res.json();
      if (res.ok && data.success) {
        setActiveFix(prev => ({
          ...prev,
          [bId]: {
            loading: false,
            diff: data.diff,
            explanation: data.explanation,
            fixed_content: data.fixed_content,
            fixed_code: data.fixed_code,
            applied: false
          }
        }));
      } else {
        setActiveFix(prev => ({
          ...prev,
          [bId]: { loading: false, error: data.error || 'Failed to generate fix' }
        }));
      }
    } catch (e) {
      setActiveFix(prev => ({
        ...prev,
        [bId]: { loading: false, error: e.message }
      }));
    }
  };

  const handleApplyFix = async (bug, fixedContent) => {
    const bId = bug.bug_id;
    try {
      const res = await fetch('/api/bugs/apply-fix', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          file: bug.file,
          fixed_content: fixedContent,
          repo_id: selectedRepo
        })
      });
      const data = await res.json();
      if (res.ok && data.success) {
        setActiveFix(prev => ({
          ...prev,
          [bId]: { ...prev[bId], applied: true }
        }));
        setTimeout(() => runScan(selectedRepo), 1500);
      } else {
        alert(`Failed to apply fix: ${data.error || 'Unknown error'}`);
      }
    } catch (e) {
      alert(`Error applying fix: ${e.message}`);
    }
  };

  const formatFilePath = (path) => {
    if (!path) return '';
    const parts = path.split('/');
    // If redundant nested root folder exists (e.g. repo (2)/repo/...)
    if (parts.length > 2 && parts[0].includes('(') && parts[1].includes(parts[0].split(' ')[0])) {
      return parts.slice(2).join('/');
    }
    return path;
  };

  const bugs = scanData?.bugs || [];
  const summary = scanData?.summary || { total: 0, critical: 0, high: 0, medium: 0, low: 0 };
  const healthScore = scanData?.health_score ?? 100;

  // Filtered bug list
  const filteredBugs = useMemo(() => {
    return bugs.filter(b => {
      const matchesSev = severityFilter === 'ALL' || b.severity === severityFilter;
      const q = searchQuery.toLowerCase();
      const matchesSearch = !q ||
        b.title.toLowerCase().includes(q) ||
        b.file.toLowerCase().includes(q) ||
        (b.cwe && b.cwe.toLowerCase().includes(q)) ||
        b.description.toLowerCase().includes(q);
      return matchesSev && matchesSearch;
    });
  }, [bugs, severityFilter, searchQuery]);

  // Grouped bugs by defect type (prevents duplicate cards when same defect happens across files)
  const groupedBugs = useMemo(() => {
    const groups = {};
    filteredBugs.forEach(b => {
      const key = b.title;
      if (!groups[key]) {
        groups[key] = {
          title: b.title,
          severity: b.severity,
          category: b.category,
          cwe: b.cwe,
          description: b.description,
          suggested_fix: b.suggested_fix,
          occurrences: []
        };
      }
      groups[key].occurrences.push(b);
    });
    return Object.values(groups);
  }, [filteredBugs]);

  const toggleGroup = (title) => {
    setExpandedGroups(prev => ({
      ...prev,
      [title]: !prev[title]
    }));
  };

  const getSeverityBadgeClass = (sev) => {
    switch (sev) {
      case 'CRITICAL': return 'badge-rose';
      case 'HIGH': return 'badge-amber';
      case 'MEDIUM': return 'badge-info';
      case 'LOW': return 'badge-slate';
      default: return 'badge-info';
    }
  };

  const getScoreColor = (score) => {
    if (score >= 85) return '#10b981';
    if (score >= 65) return '#f59e0b';
    return '#f43f5e';
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '1.25rem', paddingBottom: '3.5rem', width: '100%' }}>
      {/* Top Header Card */}
      <div className="card-pro" style={{ padding: '1.25rem', flexShrink: 0 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '1rem' }}>
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '0.65rem' }}>
              <div style={{
                width: '32px',
                height: '32px',
                borderRadius: 'var(--radius-sm)',
                background: 'rgba(239, 68, 68, 0.15)',
                border: '1px solid rgba(239, 68, 68, 0.35)',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                color: '#f87171'
              }}>
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="m8 2 1.88 1.88" />
                  <path d="M14.12 3.88 16 2" />
                  <path d="M9 7.13v-1a3.003 3.003 0 1 1 6 0v1" />
                  <path d="M12 20c-3.3 0-6-2.7-6-6v-3a4 4 0 0 1 4-4h4a4 4 0 0 1 4 4v3c0 3.3-2.7 6-6 6" />
                  <path d="M12 20v-9" />
                  <path d="M6.53 9C4.6 8.8 3 7.1 3 5" />
                  <path d="M6 13H2" />
                  <path d="M3 21c0-2.1 1.7-3.9 3.8-4" />
                  <path d="M20.97 5c0 2.1-1.6 3.8-3.5 4" />
                  <path d="M22 13h-4" />
                  <path d="M17.2 17c2.1.1 3.8 1.9 3.8 4" />
                </svg>
              </div>
              <div>
                <h2 style={{ fontSize: '1.2rem', fontWeight: 700, color: 'var(--text-primary)', letterSpacing: '-0.02em', margin: 0 }}>
                  Bug Hunter & Code Quality Inspector
                </h2>
                <div style={{ fontSize: '0.78rem', color: 'var(--text-secondary)', marginTop: '0.15rem' }}>
                  Authentic AST-level parsing, security vulnerability detection, and secret leak auditing.
                </div>
              </div>
            </div>
          </div>

          {/* Action & Repository Selector */}
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.65rem' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', background: 'var(--bg-dark)', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-sm)', padding: '0.2rem 0.5rem' }}>
              <span style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>Target Repo:</span>
              <select
                value={selectedRepo}
                onChange={(e) => handleRepoChange(e.target.value)}
                style={{
                  background: 'transparent',
                  border: 'none',
                  color: 'var(--accent-cyan)',
                  fontSize: '0.78rem',
                  fontWeight: 600,
                  cursor: 'pointer',
                  outline: 'none'
                }}
              >
                {repositories.map((r, idx) => (
                  <option key={idx} value={r.repo_id} style={{ background: 'var(--bg-dark)', color: 'var(--text-primary)' }}>
                    {r.repo_id} ({r.total_files} files)
                  </option>
                ))}
              </select>
            </div>

            <button
              onClick={() => runScan(selectedRepo)}
              disabled={loading}
              className="btn btn-primary"
              style={{ fontSize: '0.78rem', padding: '0.45rem 0.85rem', display: 'flex', alignItems: 'center', gap: '0.35rem' }}
            >
              {loading ? (
                <>
                  <span className="badge-dot badge-dot-amber" style={{ animation: 'pulse-dot 1s infinite' }}></span>
                  Scanning AST...
                </>
              ) : (
                <>
                  <span>🔍 Re-Scan Codebase</span>
                </>
              )}
            </button>
          </div>
        </div>

        {/* Telemetry Bar */}
        <div style={{ display: 'flex', alignItems: 'center', gap: '1.5rem', marginTop: '1rem', paddingTop: '0.75rem', borderTop: '1px solid var(--border-subtle)', fontSize: '0.75rem', color: 'var(--text-secondary)', fontFamily: 'var(--font-mono)' }}>
          <div>
            <span style={{ color: 'var(--text-muted)' }}>Files Inspected: </span>
            <span style={{ color: 'var(--text-primary)', fontWeight: 600 }}>{scanData?.files_scanned || 0}</span>
          </div>
          <div>
            <span style={{ color: 'var(--text-muted)' }}>Lines of Code: </span>
            <span style={{ color: 'var(--text-primary)', fontWeight: 600 }}>{scanData?.lines_scanned?.toLocaleString() || 0}</span>
          </div>
          <div>
            <span style={{ color: 'var(--text-muted)' }}>Distinct Defect Types: </span>
            <span style={{ color: 'var(--accent-cyan)', fontWeight: 600 }}>{groupedBugs.length}</span>
          </div>
          <div>
            <span style={{ color: 'var(--text-muted)' }}>Security Model: </span>
            <span style={{ color: '#34d399', fontWeight: 600 }}>OWASP / CWE Mapped</span>
          </div>
        </div>
      </div>

      {/* KPI Summary Grid */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '1rem', flexShrink: 0 }}>
        {/* Health Score Card */}
        <div className="card-pro" style={{ padding: '1rem', display: 'flex', alignItems: 'center', gap: '1rem' }}>
          <div style={{
            width: '56px',
            height: '56px',
            borderRadius: 'var(--radius-full)',
            border: `3px solid ${getScoreColor(healthScore)}`,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            fontSize: '1.25rem',
            fontWeight: 800,
            fontFamily: 'var(--font-mono)',
            color: getScoreColor(healthScore),
            background: 'rgba(0,0,0,0.2)'
          }}>
            {healthScore}
          </div>
          <div>
            <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>
              Repository Health
            </div>
            <div style={{ fontSize: '1rem', fontWeight: 700, color: 'var(--text-primary)', marginTop: '0.15rem' }}>
              {healthScore >= 85 ? 'Healthy & Robust' : healthScore >= 60 ? 'Needs Attention' : 'Vulnerable'}
            </div>
            <div style={{ fontSize: '0.68rem', color: 'var(--text-muted)', marginTop: '0.1rem' }}>
              Weighted defect penalty score
            </div>
          </div>
        </div>

        {/* Critical Vulnerabilities */}
        <div className="card-pro" style={{ padding: '1rem', borderLeft: '3px solid #f43f5e' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <span style={{ fontSize: '0.72rem', color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>
              CRITICAL VULNS
            </span>
            <span className="badge badge-rose" style={{ fontSize: '0.62rem' }}>P0 Blocker</span>
          </div>
          <div style={{ fontSize: '1.75rem', fontWeight: 800, color: '#f43f5e', fontFamily: 'var(--font-mono)', marginTop: '0.25rem' }}>
            {summary.critical}
          </div>
          <div style={{ fontSize: '0.68rem', color: 'var(--text-muted)', marginTop: '0.2rem' }}>
            RCE, SQLi, Secret leaks
          </div>
        </div>

        {/* High Severity */}
        <div className="card-pro" style={{ padding: '1rem', borderLeft: '3px solid #f59e0b' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <span style={{ fontSize: '0.72rem', color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>
              HIGH SEVERITY
            </span>
            <span className="badge badge-amber" style={{ fontSize: '0.62rem' }}>P1 Priority</span>
          </div>
          <div style={{ fontSize: '1.75rem', fontWeight: 800, color: '#f59e0b', fontFamily: 'var(--font-mono)', marginTop: '0.25rem' }}>
            {summary.high}
          </div>
          <div style={{ fontSize: '0.68rem', color: 'var(--text-muted)', marginTop: '0.2rem' }}>
            Mutable defaults, bare except, XSS
          </div>
        </div>

        {/* Total Defects */}
        <div className="card-pro" style={{ padding: '1rem', borderLeft: '3px solid var(--accent-cyan)' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <span style={{ fontSize: '0.72rem', color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>
              TOTAL DEFECTS
            </span>
            <span className="badge badge-info" style={{ fontSize: '0.62rem' }}>All Findings</span>
          </div>
          <div style={{ fontSize: '1.75rem', fontWeight: 800, color: 'var(--accent-cyan)', fontFamily: 'var(--font-mono)', marginTop: '0.25rem' }}>
            {summary.total}
          </div>
          <div style={{ fontSize: '0.68rem', color: 'var(--text-muted)', marginTop: '0.2rem' }}>
            {summary.medium} Medium • {summary.low} Low smells
          </div>
        </div>
      </div>

      {/* Filter and View Mode Dock */}
      <div className="card-pro" style={{ padding: '1rem', display: 'flex', flexDirection: 'column', gap: '0.85rem', flexShrink: 0 }}>
        {/* Row 1: Search & View Mode Switcher */}
        <div style={{ display: 'flex', gap: '0.75rem', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between' }}>
          {/* Search Input */}
          <div style={{ flex: 1, minWidth: '260px' }}>
            <input
              type="text"
              placeholder="Search by defect name, file, CWE ID, or description..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              style={{
                width: '100%',
                background: 'var(--bg-dark)',
                border: '1px solid var(--border-subtle)',
                borderRadius: 'var(--radius-sm)',
                padding: '0.5rem 0.75rem',
                color: 'var(--text-primary)',
                fontSize: '0.82rem'
              }}
            />
          </div>

          {/* View Mode Switcher */}
          <div style={{ display: 'flex', background: 'rgba(0,0,0,0.3)', padding: '3px', borderRadius: 'var(--radius-sm)', border: '1px solid var(--border-subtle)' }}>
            <button
              type="button"
              onClick={() => setViewMode('grouped')}
              style={{
                fontSize: '0.74rem',
                fontWeight: viewMode === 'grouped' ? 700 : 500,
                padding: '0.4rem 0.75rem',
                borderRadius: 'var(--radius-sm)',
                background: viewMode === 'grouped' ? 'rgba(99, 102, 241, 0.25)' : 'transparent',
                border: viewMode === 'grouped' ? '1px solid rgba(99, 102, 241, 0.4)' : '1px solid transparent',
                color: viewMode === 'grouped' ? '#ffffff' : 'var(--text-muted)',
                cursor: 'pointer',
                display: 'flex',
                alignItems: 'center',
                gap: '0.35rem'
              }}
            >
              <span>📑 Group by Defect</span>
              <span className="badge badge-info" style={{ fontSize: '0.62rem' }}>{groupedBugs.length}</span>
            </button>
            <button
              type="button"
              onClick={() => setViewMode('flat')}
              style={{
                fontSize: '0.74rem',
                fontWeight: viewMode === 'flat' ? 700 : 500,
                padding: '0.4rem 0.75rem',
                borderRadius: 'var(--radius-sm)',
                background: viewMode === 'flat' ? 'rgba(99, 102, 241, 0.25)' : 'transparent',
                border: viewMode === 'flat' ? '1px solid rgba(99, 102, 241, 0.4)' : '1px solid transparent',
                color: viewMode === 'flat' ? '#ffffff' : 'var(--text-muted)',
                cursor: 'pointer',
                display: 'flex',
                alignItems: 'center',
                gap: '0.35rem'
              }}
            >
              <span>📋 Flat List</span>
              <span className="badge badge-slate" style={{ fontSize: '0.62rem' }}>{filteredBugs.length}</span>
            </button>
          </div>
        </div>

        {/* Row 2: Severity Filters */}
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', flexWrap: 'wrap', paddingTop: '0.5rem', borderTop: '1px solid rgba(255,255,255,0.04)' }}>
          <span style={{ fontSize: '0.7rem', color: 'var(--text-muted)', fontWeight: 600, textTransform: 'uppercase', letterSpacing: '0.04em' }}>
            Severity Filter:
          </span>
          <div style={{ display: 'flex', gap: '0.35rem', flexWrap: 'wrap' }}>
            {[
              { id: 'ALL', label: 'All Defects', count: summary.total },
              { id: 'CRITICAL', label: 'Critical', count: summary.critical, color: '#f43f5e' },
              { id: 'HIGH', label: 'High', count: summary.high, color: '#f59e0b' },
              { id: 'MEDIUM', label: 'Medium', count: summary.medium, color: 'var(--accent-cyan)' },
              { id: 'LOW', label: 'Low', count: summary.low, color: 'var(--text-muted)' }
            ].map(f => {
              const isSel = severityFilter === f.id;
              return (
                <button
                  key={f.id}
                  type="button"
                  onClick={() => setSeverityFilter(f.id)}
                  style={{
                    fontSize: '0.72rem',
                    fontWeight: isSel ? 700 : 500,
                    padding: '0.3rem 0.65rem',
                    borderRadius: 'var(--radius-sm)',
                    border: isSel ? '1px solid var(--accent-cyan)' : '1px solid var(--border-subtle)',
                    background: isSel ? 'rgba(6, 182, 212, 0.15)' : 'rgba(255,255,255,0.02)',
                    color: isSel ? '#ffffff' : 'var(--text-secondary)',
                    cursor: 'pointer',
                    display: 'flex',
                    alignItems: 'center',
                    gap: '0.35rem'
                  }}
                >
                  <span>{f.label}</span>
                  <span style={{
                    fontSize: '0.62rem',
                    padding: '0.1rem 0.35rem',
                    borderRadius: 'var(--radius-full)',
                    background: isSel ? 'rgba(255,255,255,0.2)' : 'rgba(0,0,0,0.3)',
                    color: isSel ? '#ffffff' : 'var(--text-muted)'
                  }}>
                    {f.count}
                  </span>
                </button>
              );
            })}
          </div>
        </div>
      </div>

      {/* Main Defects View */}
      {filteredBugs.length === 0 ? (
        <div className="card-pro" style={{ padding: '3rem 1.5rem', textAlign: 'center' }}>
          <div style={{ fontSize: '2.5rem', marginBottom: '0.5rem' }}>
            {bugs.length === 0 ? '🛡️' : '🔍'}
          </div>
          <div style={{ fontSize: '1.05rem', fontWeight: 700, color: 'var(--text-primary)' }}>
            {bugs.length === 0 ? 'Clean Codebase — Zero Defects Detected!' : 'No matching defects found'}
          </div>
          <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)', marginTop: '0.35rem', maxWidth: '420px', margin: '0.35rem auto 0' }}>
            {bugs.length === 0
              ? 'No syntax errors, secret leaks, bare exceptions, or dangerous calls were identified in the scanned source files.'
              : 'Try adjusting your search query or severity filters above to view other findings.'}
          </div>
        </div>
      ) : viewMode === 'grouped' ? (
        /* ================= GROUPED CONSOLIDATED VIEW ================= */
        <div style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
          {groupedBugs.map((grp) => {
            const isExpanded = expandedGroups[grp.title] !== false;

            return (
              <div
                key={grp.title}
                className="card-pro"
                style={{
                  padding: '1.15rem',
                  display: 'flex',
                  flexDirection: 'column',
                  gap: '0.85rem',
                  borderLeft: `4px solid ${
                    grp.severity === 'CRITICAL' ? '#f43f5e' :
                    grp.severity === 'HIGH' ? '#f59e0b' :
                    grp.severity === 'MEDIUM' ? 'var(--accent-cyan)' : 'var(--text-muted)'
                  }`
                }}
              >
                {/* Group Header */}
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.75rem' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.65rem', flexWrap: 'wrap' }}>
                    <span className={`badge ${getSeverityBadgeClass(grp.severity)}`} style={{ fontWeight: 800, fontSize: '0.7rem' }}>
                      {grp.severity}
                    </span>
                    <h3 style={{ fontSize: '1.02rem', fontWeight: 700, color: 'var(--text-primary)', margin: 0 }}>
                      {grp.title}
                    </h3>
                    <span className="badge badge-info" style={{ fontSize: '0.68rem', fontWeight: 600 }}>
                      {grp.occurrences.length} {grp.occurrences.length === 1 ? 'occurrence' : 'occurrences'}
                    </span>
                  </div>

                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                    {grp.cwe && (
                      <span className="badge badge-slate" style={{ fontSize: '0.65rem', fontFamily: 'var(--font-mono)' }}>
                        {grp.cwe}
                      </span>
                    )}
                    <button
                      onClick={() => toggleGroup(grp.title)}
                      style={{
                        background: 'rgba(255,255,255,0.05)',
                        border: '1px solid var(--border-subtle)',
                        borderRadius: 'var(--radius-sm)',
                        padding: '0.25rem 0.55rem',
                        color: 'var(--text-secondary)',
                        fontSize: '0.72rem',
                        cursor: 'pointer'
                      }}
                    >
                      {isExpanded ? '▲ Collapse' : `▼ View ${grp.occurrences.length} Locations`}
                    </button>
                  </div>
                </div>

                {/* Description & Fix Recommendation */}
                <div style={{ fontSize: '0.82rem', color: 'var(--text-secondary)', lineHeight: 1.45 }}>
                  {grp.description}
                </div>

                <div style={{ display: 'flex', alignItems: 'flex-start', gap: '0.45rem', background: 'rgba(255,255,255,0.02)', padding: '0.55rem 0.75rem', borderRadius: 'var(--radius-sm)', border: '1px solid var(--border-subtle)' }}>
                  <span style={{ fontSize: '0.85rem' }}>💡</span>
                  <div style={{ fontSize: '0.78rem', color: 'var(--text-secondary)', lineHeight: 1.4 }}>
                    <strong style={{ color: 'var(--text-primary)' }}>Recommended Fix: </strong>
                    {grp.suggested_fix}
                  </div>
                </div>

                {/* Expanded Occurrences List */}
                {isExpanded && (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem', marginTop: '0.25rem' }}>
                    <div style={{ fontSize: '0.72rem', fontWeight: 700, color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>
                      Affected Files & Code Locations ({grp.occurrences.length}):
                    </div>

                    {grp.occurrences.map((bug) => {
                      const bId = bug.bug_id;
                      const fixState = activeFix[bId] || {};

                      return (
                        <div
                          key={bId}
                          style={{
                            background: 'rgba(0,0,0,0.35)',
                            border: '1px solid rgba(255,255,255,0.07)',
                            borderRadius: 'var(--radius-sm)',
                            padding: '0.85rem',
                            display: 'flex',
                            flexDirection: 'column',
                            gap: '0.65rem'
                          }}
                        >
                          {/* File Path & Line Header */}
                          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.5rem' }}>
                            <div style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', fontSize: '0.78rem', fontFamily: 'var(--font-mono)' }}>
                              <span style={{ color: 'var(--text-muted)' }}>📄</span>
                              <span style={{ color: 'var(--accent-cyan)', fontWeight: 600 }}>
                                {formatFilePath(bug.file)}
                              </span>
                              <span style={{ color: 'var(--text-muted)' }}>: Line {bug.line}</span>
                              <span style={{ fontSize: '0.68rem', color: 'var(--text-muted)', opacity: 0.7 }}>
                                ({bug.bug_id})
                              </span>
                            </div>

                            {!fixState.diff && (
                              <button
                                onClick={() => handleGenerateFix(bug)}
                                disabled={fixState.loading}
                                className="btn btn-secondary"
                                style={{ fontSize: '0.72rem', padding: '0.25rem 0.6rem', display: 'flex', alignItems: 'center', gap: '0.3rem' }}
                              >
                                {fixState.loading ? (
                                  <>
                                    <span className="badge-dot badge-dot-amber" style={{ animation: 'pulse-dot 1s infinite' }}></span>
                                    Generating Fix...
                                  </>
                                ) : (
                                  <span>⚡ Generate Fix & Diff</span>
                                )}
                              </button>
                            )}
                          </div>

                          {/* Code Snippet */}
                          {bug.code_snippet && (
                            <div className="terminal-window" style={{ background: '#05070c', borderRadius: 'var(--radius-sm)', border: '1px solid rgba(255,255,255,0.05)' }}>
                              <pre style={{ margin: 0, padding: '0.55rem 0.75rem', fontSize: '0.75rem', fontFamily: 'var(--font-mono)', lineHeight: 1.45, color: '#e2e8f0', overflowX: 'auto' }}>
                                {bug.code_snippet}
                              </pre>
                            </div>
                          )}

                          {/* Diff & Apply Box */}
                          {fixState.diff && (
                            <div style={{ background: 'rgba(0,0,0,0.4)', borderRadius: 'var(--radius-sm)', border: '1px solid rgba(16, 185, 129, 0.3)', padding: '0.65rem' }}>
                              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.4rem' }}>
                                <span style={{ fontSize: '0.72rem', fontWeight: 700, color: '#34d399' }}>
                                  Unified Patch
                                </span>
                                {fixState.applied && (
                                  <span className="badge badge-success" style={{ fontSize: '0.6rem' }}>APPLIED TO FILE</span>
                                )}
                              </div>
                              <pre style={{ margin: 0, padding: '0.5rem', background: '#030508', borderRadius: 'var(--radius-sm)', fontSize: '0.72rem', fontFamily: 'var(--font-mono)', color: '#34d399', lineHeight: 1.4, overflowX: 'auto' }}>
                                {fixState.diff}
                              </pre>
                              <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: '0.5rem' }}>
                                <button
                                  onClick={() => handleApplyFix(bug, fixState.fixed_content)}
                                  disabled={fixState.applied}
                                  className="btn btn-primary"
                                  style={{ fontSize: '0.72rem', padding: '0.3rem 0.65rem' }}
                                >
                                  {fixState.applied ? '✓ Patch Applied' : '✅ Apply Fix to Codebase'}
                                </button>
                              </div>
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      ) : (
        /* ================= FLAT LIST VIEW ================= */
        <div style={{ display: 'flex', flexDirection: 'column', gap: '0.85rem' }}>
          {filteredBugs.map((bug) => {
            const bId = bug.bug_id;
            const fixState = activeFix[bId] || {};

            return (
              <div
                key={bId}
                className="card-pro"
                style={{
                  padding: '1.15rem',
                  display: 'flex',
                  flexDirection: 'column',
                  gap: '0.85rem',
                  borderLeft: `4px solid ${
                    bug.severity === 'CRITICAL' ? '#f43f5e' :
                    bug.severity === 'HIGH' ? '#f59e0b' :
                    bug.severity === 'MEDIUM' ? 'var(--accent-cyan)' : 'var(--text-muted)'
                  }`
                }}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: '0.75rem', flexWrap: 'wrap' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', flexWrap: 'wrap' }}>
                    <span className={`badge ${getSeverityBadgeClass(bug.severity)}`} style={{ fontWeight: 800, fontSize: '0.68rem' }}>
                      {bug.severity}
                    </span>
                    <span style={{ fontSize: '0.75rem', fontFamily: 'var(--font-mono)', color: 'var(--text-muted)' }}>
                      {bug.bug_id}
                    </span>
                    <h3 style={{ fontSize: '0.95rem', fontWeight: 700, color: 'var(--text-primary)', margin: 0 }}>
                      {bug.title}
                    </h3>
                  </div>

                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.45rem' }}>
                    {bug.cwe && (
                      <span className="badge badge-info" style={{ fontSize: '0.65rem', fontFamily: 'var(--font-mono)' }}>
                        {bug.cwe}
                      </span>
                    )}
                  </div>
                </div>

                <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', fontSize: '0.78rem', fontFamily: 'var(--font-mono)' }}>
                  <span style={{ color: 'var(--text-muted)' }}>📄 File:</span>
                  <span style={{ color: 'var(--accent-cyan)', fontWeight: 600 }}>
                    {formatFilePath(bug.file)}:{bug.line}
                  </span>
                </div>

                <div style={{ fontSize: '0.82rem', color: 'var(--text-secondary)', lineHeight: 1.45 }}>
                  {bug.description}
                </div>

                {bug.code_snippet && (
                  <div className="terminal-window" style={{ background: '#05070c', borderRadius: 'var(--radius-sm)', border: '1px solid rgba(255,255,255,0.06)' }}>
                    <pre style={{ margin: 0, padding: '0.65rem 0.85rem', fontSize: '0.78rem', fontFamily: 'var(--font-mono)', lineHeight: 1.5, color: '#e2e8f0', overflowX: 'auto' }}>
                      {bug.code_snippet}
                    </pre>
                  </div>
                )}

                {fixState.diff && (
                  <div style={{ background: 'rgba(0,0,0,0.35)', borderRadius: 'var(--radius-sm)', border: '1px solid rgba(16, 185, 129, 0.3)', padding: '0.75rem' }}>
                    <pre style={{ margin: 0, padding: '0.65rem', background: '#030508', borderRadius: 'var(--radius-sm)', fontSize: '0.75rem', fontFamily: 'var(--font-mono)', color: '#34d399', lineHeight: 1.45, overflowX: 'auto' }}>
                      {fixState.diff}
                    </pre>
                    <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: '0.65rem' }}>
                      <button
                        onClick={() => handleApplyFix(bug, fixState.fixed_content)}
                        disabled={fixState.applied}
                        className="btn btn-primary"
                        style={{ fontSize: '0.75rem', padding: '0.35rem 0.75rem' }}
                      >
                        {fixState.applied ? '✓ Patch Applied' : '✅ Apply Fix to Codebase'}
                      </button>
                    </div>
                  </div>
                )}

                <div style={{ display: 'flex', justifyContent: 'flex-end', alignItems: 'center', gap: '0.5rem' }}>
                  {!fixState.diff && (
                    <button
                      onClick={() => handleGenerateFix(bug)}
                      disabled={fixState.loading}
                      className="btn btn-secondary"
                      style={{ fontSize: '0.75rem', padding: '0.35rem 0.75rem' }}
                    >
                      {fixState.loading ? 'Generating Fix...' : '⚡ Generate AI Patch & Diff'}
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
