import React, { useState, useEffect, useRef } from 'react';

export default function CodebaseExplorer({ onCodebaseUpdated }) {
  const [treeData, setTreeData] = useState({ files: [], dependencies: {}, total_chunks: 0 });
  const [dirInput, setDirInput] = useState('');
  const [loading, setLoading] = useState(false);
  const [fileSearch, setFileSearch] = useState('');
  const [selectedFile, setSelectedFile] = useState(null);
  const [fileDetails, setFileDetails] = useState(null);
  const [loadingFile, setLoadingFile] = useState(false);
  const [copied, setCopied] = useState(false);
  const fileInputRef = useRef(null);

  // GitHub Pull State
  const [ingestTab, setIngestTab] = useState('github'); // 'github', 'zip', 'local'
  const [githubUrl, setGithubUrl] = useState('');
  const [githubBranch, setGithubBranch] = useState('');
  const [githubToken, setGithubToken] = useState('');
  const [showAdvancedGithub, setShowAdvancedGithub] = useState(false);
  const [githubStatus, setGithubStatus] = useState(null);
  const [indexingStatus, setIndexingStatus] = useState({ state: 'idle', message: '', detail: '' });
  const [indexingElapsed, setIndexingElapsed] = useState(0);

  useEffect(() => {
    if (!loading) {
      setIndexingElapsed(0);
      return;
    }
    const timer = setInterval(() => setIndexingElapsed((s) => s + 1), 1000);
    return () => clearInterval(timer);
  }, [loading]);

  const fetchTree = async (overrideRepo = null) => {
    try {
      const targetRepo = overrideRepo || sessionStorage.getItem('devpilot_active_repo') || localStorage.getItem('devpilot_active_repo');
      const url = targetRepo && targetRepo !== 'all' ? `/api/codebase/tree?repo=${encodeURIComponent(targetRepo)}` : '/api/codebase/tree';
      const res = await fetch(url);
      const data = await res.json();
      setTreeData(data);
      const nextFiles = data.files || [];
      if (nextFiles.length > 0) {
        if (overrideRepo || !selectedFile || !nextFiles.includes(selectedFile)) {
          handleSelectFile(nextFiles[0]);
        }
      } else {
        setSelectedFile(null);
        setFileDetails(null);
      }
      if (data.active_project) {
        const activeName = data.active_project.split(/[\\/]/).pop();
        if (!targetRepo) {
          setSelectedRepo(activeName);
          fetchSymbols(activeName);
        }
      }
    } catch (e) {
      console.error('Failed to fetch codebase tree:', e);
    }
  };

  const handleZipUpload = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setLoading(true);
    setIndexingStatus({
      state: 'indexing',
      message: `Indexing "${file.name}"...`,
      detail: 'Uploading archive, parsing AST symbols & building vector chunks'
    });
    try {
      const formData = new FormData();
      formData.append('file', file);
      const res = await fetch('/api/upload', {
        method: 'POST',
        body: formData
      });
      const data = await res.json();
      if (res.ok) {
        if (data.repo_id) {
          sessionStorage.setItem('devpilot_active_repo', data.repo_id);
          localStorage.setItem('devpilot_active_repo', data.repo_id);
          setSelectedRepo(data.repo_id);
        }
        await fetchTree(data.repo_id || null);
        await fetchRepositories();
        if (data.repo_id) {
          fetchSymbols(data.repo_id);
          fetchSourcegraphStatus(data.repo_id);
          handleRunChangeImpact(null, data.repo_id);
        }
        setIndexingStatus({
          state: 'success',
          message: `Indexed "${data.repo_id || file.name}"`,
          detail: `${data.data?.total_files ?? 0} files • ${data.data?.total_chunks ?? 0} chunks indexed`
        });
        if (onCodebaseUpdated) onCodebaseUpdated(data);
      } else {
        const errMsg = data.error || 'Failed to index ZIP repository';
        setIndexingStatus({ state: 'error', message: 'ZIP Indexing Failed', detail: errMsg });
      }
    } catch (err) {
      setIndexingStatus({ state: 'error', message: 'ZIP Upload Error', detail: err.message });
    } finally {
      setLoading(false);
      if (fileInputRef.current) fileInputRef.current.value = '';
    }
  };

  const handleGithubPull = async () => {
    if (!githubUrl.trim()) return;
    setLoading(true);
    setGithubStatus({ type: 'info', message: 'Pulling and indexing repository from GitHub...' });
    setIndexingStatus({
      state: 'indexing',
      message: `Pulling "${githubUrl.trim()}"...`,
      detail: 'Cloning repository, extracting AST symbols & indexing vectors'
    });
    try {
      const res = await fetch('/api/repositories/github-pull', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          repo_url: githubUrl.trim(),
          branch: githubBranch.trim() || undefined,
          auth_token: githubToken.trim() || undefined
        })
      });
      const data = await res.json();
      if (res.ok && data.status === 'success') {
        const msg = `Indexed "${data.repo_id}" • ${data.total_files} files • ${data.total_symbols} symbols (${data.method || 'git'})`;
        setGithubStatus({ type: 'success', message: msg });
        setIndexingStatus({
          state: 'success',
          message: `Indexed "${data.repo_id}"`,
          detail: `${data.total_files} files • ${data.total_chunks ?? 0} chunks • ${data.total_symbols} AST symbols`
        });
        if (data.repo_id) {
          sessionStorage.setItem('devpilot_active_repo', data.repo_id);
          localStorage.setItem('devpilot_active_repo', data.repo_id);
          setSelectedRepo(data.repo_id);
        }
        await fetchTree(data.repo_id || null);
        await fetchRepositories();
        if (data.repo_id) {
          fetchSymbols(data.repo_id);
          fetchSourcegraphStatus(data.repo_id);
          handleRunChangeImpact(null, data.repo_id);
        }
        if (onCodebaseUpdated) onCodebaseUpdated(data);
      } else {
        const errMsg = data.error || 'Failed to pull repository from GitHub';
        setGithubStatus({ type: 'error', message: errMsg });
        setIndexingStatus({ state: 'error', message: 'GitHub Pull Failed', detail: errMsg });
      }
    } catch (err) {
      const errMsg = err.message || 'Network error while pulling GitHub repository';
      setGithubStatus({ type: 'error', message: errMsg });
      setIndexingStatus({ state: 'error', message: 'GitHub Pull Error', detail: errMsg });
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchTree();
  }, []);

  const handleSelectFile = async (filePath) => {
    setSelectedFile(filePath);
    setLoadingFile(true);
    try {
      const res = await fetch(`/api/codebase/file?path=${encodeURIComponent(filePath)}`);
      if (res.ok) {
        const data = await res.json();
        setFileDetails(data);
      } else {
        setFileDetails(null);
      }
    } catch (e) {
      console.error('Error fetching file content:', e);
      setFileDetails(null);
    } finally {
      setLoadingFile(false);
    }
  };

  const handleIngest = async (overridePath) => {
    const targetPath = overridePath !== undefined ? overridePath : dirInput;
    setLoading(true);
    setIndexingStatus({
      state: 'indexing',
      message: targetPath ? `Indexing "${targetPath}"...` : 'Resetting & Indexing Sample Project...',
      detail: 'Scanning files, parsing AST & updating VectorStore'
    });
    try {
      const res = await fetch('/api/upload', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ dir_path: targetPath || undefined })
      });
      const data = await res.json();
      if (res.ok) {
        if (data.repo_id) {
          sessionStorage.setItem('devpilot_active_repo', data.repo_id);
          localStorage.setItem('devpilot_active_repo', data.repo_id);
          setSelectedRepo(data.repo_id);
        }
        await fetchTree(data.repo_id || null);
        await fetchRepositories();
        if (data.repo_id) {
          fetchSymbols(data.repo_id);
          fetchSourcegraphStatus(data.repo_id);
          handleRunChangeImpact(null, data.repo_id);
        }
        setIndexingStatus({
          state: 'success',
          message: `Indexed "${data.repo_id || 'repository'}"`,
          detail: `${data.data?.total_files ?? 0} files • ${data.data?.total_chunks ?? 0} chunks indexed`
        });
        if (onCodebaseUpdated) onCodebaseUpdated(data);
      } else {
        setIndexingStatus({ state: 'error', message: 'Indexing Failed', detail: data.error || 'Invalid directory' });
      }
    } catch (e) {
      setIndexingStatus({ state: 'error', message: 'Ingestion Error', detail: e.message });
    } finally {
      setLoading(false);
    }
  };

  const [activeView, setActiveView] = useState('code'); // 'code', 'sourcegraph', 'symbols', 'impact'
  const [symbols, setSymbols] = useState([]);
  const [symbolSearch, setSymbolSearch] = useState('');
  const [sgStatus, setSgStatus] = useState(null);
  const [sgQuery, setSgQuery] = useState('');
  const [sgResults, setSgResults] = useState(null);
  const [sgLoading, setSgLoading] = useState(false);
  const [impactTarget, setImpactTarget] = useState('models/user.py');
  const [impactData, setImpactData] = useState(null);
  const [impactLoading, setImpactLoading] = useState(false);
  const [repositories, setRepositories] = useState([]);
  const [selectedRepo, setSelectedRepo] = useState(() => {
    return sessionStorage.getItem('devpilot_active_repo') || localStorage.getItem('devpilot_active_repo') || 'sample_project';
  });

  useEffect(() => {
    fetchTree();
    fetchSourcegraphStatus();
    fetchRepositories();
    fetchSymbols(selectedRepo);
  }, []);

  const fetchRepositories = async () => {
    try {
      const res = await fetch('/api/repositories');
      if (res.ok) {
        const data = await res.json();
        const repos = data.repositories || [];
        setRepositories(repos);
        if (repos.length > 0) {
          const saved = sessionStorage.getItem('devpilot_active_repo') || localStorage.getItem('devpilot_active_repo');
          const customRepo = repos.find(r => r.repo_id !== 'sample_project' && r.repo_id !== 'secondary_project');
          const target = (saved && repos.some(r => r.repo_id === saved)) ? saved : (customRepo ? customRepo.repo_id : repos[0].repo_id);
          setSelectedRepo(target);
          sessionStorage.setItem('devpilot_active_repo', target);
          localStorage.setItem('devpilot_active_repo', target);
          fetchSymbols(target);
          fetchSourcegraphStatus(target);
        }
      }
    } catch (e) {
      console.error('Failed to fetch repositories:', e);
    }
  };

  const fetchSourcegraphStatus = async (targetRepo = selectedRepo) => {
    try {
      const url = targetRepo && targetRepo !== 'all'
        ? `/api/sourcegraph/status?repo=${encodeURIComponent(targetRepo)}`
        : '/api/sourcegraph/status';
      const res = await fetch(url);
      if (res.ok) {
        const data = await res.json();
        setSgStatus(data);
      }
    } catch (e) {
      setSgStatus({ status: 'OFFLINE', message: e.message, connected: false });
    }
  };

  const fetchSymbols = async (repoId) => {
    try {
      const targetRepo = repoId !== undefined ? repoId : selectedRepo;
      const url = targetRepo && targetRepo !== 'all'
        ? `/api/code-intelligence/symbols?repo_id=${encodeURIComponent(targetRepo)}`
        : '/api/code-intelligence/symbols';
      const res = await fetch(url);
      if (res.ok) {
        const data = await res.json();
        setSymbols(data.symbols || []);
      }
    } catch (e) {
      console.error('Failed to fetch symbols:', e);
    }
  };

  const handleSourcegraphSearch = async () => {
    if (!sgQuery.trim()) return;
    setSgLoading(true);
    setSgResults(null);
    try {
      const res = await fetch('/api/sourcegraph/search', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          query: sgQuery,
          repo: selectedRepo && selectedRepo !== 'all' ? selectedRepo : undefined,
          max_results: 10
        })
      });
      const data = await res.json();
      setSgResults(data);
    } catch (e) {
      setSgResults({ success: false, error: e.message, results: [] });
    } finally {
      setSgLoading(false);
    }
  };

  const handleRunChangeImpact = async (target, repoId) => {
    const fileToAnalyze = target || impactTarget || selectedFile || 'models/user.py';
    const targetRepo = repoId !== undefined ? repoId : selectedRepo;
    setImpactLoading(true);
    try {
      const res = await fetch('/api/code-intelligence/change-impact', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          target_file: fileToAnalyze,
          repo_id: targetRepo && targetRepo !== 'all' ? targetRepo : undefined,
          max_depth: 3
        })
      });
      if (res.ok) {
        const data = await res.json();
        setImpactData(data);
      }
    } catch (e) {
      console.error('Failed to run change impact:', e);
    } finally {
      setImpactLoading(false);
    }
  };

  const handleCopyCode = () => {
    if (fileDetails?.content) {
      navigator.clipboard.writeText(fileDetails.content);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    }
  };

  const files = treeData.files || [];
  const filteredFiles = files.filter((f) => f.toLowerCase().includes(fileSearch.toLowerCase()));
  const filteredSymbols = symbols.filter((s) => 
    s.name.toLowerCase().includes(symbolSearch.toLowerCase()) || 
    s.symbol_id.toLowerCase().includes(symbolSearch.toLowerCase())
  );

  return (
    <div style={{ display: 'grid', gridTemplateColumns: '360px 1fr', gap: '1.5rem', height: '100%', overflow: 'hidden' }}>
      {/* Left Pane: Ingestion & File Tree */}
      <div className="card" style={{ display: 'flex', flexDirection: 'column', gap: '1rem', overflowY: 'auto' }}>
        <div>
          <h3 style={{ fontSize: '1.1rem', color: 'var(--text-primary)', display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
            <span>📂 Repository Architecture</span>
            <span className="badge badge-info">{files.length} Files</span>
          </h3>
          <div style={{ fontSize: '0.78rem', color: 'var(--text-secondary)', marginTop: '0.35rem', display: 'flex', flexDirection: 'column', gap: '0.2rem' }}>
            <div>
              <span style={{ color: 'var(--text-muted)' }}>Active: </span>
              <span style={{ color: 'var(--accent-cyan)', fontWeight: 600, wordBreak: 'break-all' }}>
                {treeData.active_project ? treeData.active_project.split(/[\\/]/).pop() : 'sample_project'}
              </span>
            </div>
            <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>
              Indexed Chunks: {treeData.total_chunks || 0}
            </div>
          </div>
        </div>

        {/* Multi-Repository Scope Selector */}
        {repositories.length > 0 && (
          <div style={{ background: 'rgba(99, 102, 241, 0.08)', padding: '0.65rem', borderRadius: 'var(--radius-sm)', border: '1px solid rgba(99, 102, 241, 0.25)' }}>
            <div style={{ fontSize: '0.72rem', fontWeight: 700, color: 'var(--accent-cyan)', marginBottom: '0.35rem', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <span>📦 MULTI-REPO CATALOG</span>
              <span className="badge badge-info" style={{ fontSize: '0.62rem' }}>{repositories.length} Repos</span>
            </div>
            <select
              value={selectedRepo}
              onChange={async (e) => {
                const newRepo = e.target.value;
                setSelectedRepo(newRepo);
                setSelectedFile(null);
                setFileDetails(null);
                sessionStorage.setItem('devpilot_active_repo', newRepo);
                localStorage.setItem('devpilot_active_repo', newRepo);
                fetchSymbols(newRepo);
                fetchSourcegraphStatus(newRepo);
                handleRunChangeImpact(null, newRepo);
                try {
                  await fetch('/api/repositories/select', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ repo_id: newRepo })
                  });
                  await fetchTree(newRepo);
                  if (onCodebaseUpdated) onCodebaseUpdated({ repo_id: newRepo });
                } catch (err) {
                  console.warn('Failed to switch backend repo:', err);
                }
              }}
              style={{
                width: '100%',
                background: 'var(--bg-dark)',
                border: '1px solid var(--border-subtle)',
                borderRadius: 'var(--radius-sm)',
                padding: '0.35rem 0.5rem',
                color: 'var(--text-primary)',
                fontSize: '0.78rem',
                cursor: 'pointer'
              }}
            >
              <option value="all">🌐 All Indexed Repositories ({repositories.length})</option>
              {repositories.map((r, rIdx) => (
                <option key={rIdx} value={r.repo_id}>
                  📁 {r.repo_id} ({r.total_files} files, {r.total_symbols} symbols)
                </option>
              ))}
            </select>
          </div>
        )}

        {/* Repository Switching & Ingestion */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: '0.65rem', background: 'rgba(255,255,255,0.02)', padding: '0.75rem', borderRadius: 'var(--radius-sm)', border: '1px solid var(--border-subtle)' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '0.4rem' }}>
            <span style={{ fontSize: '0.75rem', fontWeight: 700, color: 'var(--text-secondary)' }}>
              INGEST REPOSITORY
            </span>
            <span
              style={{
                fontSize: '0.66rem',
                fontFamily: 'var(--font-mono)',
                fontWeight: 700,
                padding: '0.12rem 0.45rem',
                borderRadius: '999px',
                background: loading
                  ? 'rgba(245, 158, 11, 0.18)'
                  : indexingStatus.state === 'error'
                  ? 'rgba(244, 63, 94, 0.16)'
                  : (treeData.files?.length || 0) > 0
                  ? 'rgba(16, 185, 129, 0.15)'
                  : 'rgba(148, 163, 184, 0.15)',
                color: loading
                  ? '#fbbf24'
                  : indexingStatus.state === 'error'
                  ? '#fb7185'
                  : (treeData.files?.length || 0) > 0
                  ? '#34d399'
                  : 'var(--text-muted)',
                border: `1px solid ${
                  loading
                    ? 'rgba(245, 158, 11, 0.4)'
                    : indexingStatus.state === 'error'
                    ? 'rgba(244, 63, 94, 0.4)'
                    : (treeData.files?.length || 0) > 0
                    ? 'rgba(16, 185, 129, 0.35)'
                    : 'rgba(148, 163, 184, 0.25)'
                }`
              }}
            >
              {loading
                ? `⏳ Indexing (${indexingElapsed}s)`
                : indexingStatus.state === 'error'
                ? '⚠ Index Error'
                : (treeData.files?.length || 0) > 0
                ? `● Indexed (${treeData.files.length})`
                : '○ Not Indexed'}
            </span>
          </div>

          {/* Source Tabs */}
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: '4px', background: 'rgba(0,0,0,0.3)', padding: '3px', borderRadius: 'var(--radius-sm)', border: '1px solid var(--border-subtle)' }}>
            <button
              type="button"
              onClick={() => { setIngestTab('github'); setGithubStatus(null); }}
              style={{
                padding: '0.35rem 0.2rem',
                fontSize: '0.72rem',
                fontWeight: ingestTab === 'github' ? 700 : 500,
                color: ingestTab === 'github' ? '#ffffff' : 'var(--text-muted)',
                background: ingestTab === 'github' ? 'rgba(99, 102, 241, 0.25)' : 'transparent',
                border: ingestTab === 'github' ? '1px solid rgba(99, 102, 241, 0.4)' : '1px solid transparent',
                borderRadius: 'var(--radius-sm)',
                cursor: 'pointer',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                gap: '0.25rem'
              }}
            >
              🐙 GitHub
            </button>
            <button
              type="button"
              onClick={() => { setIngestTab('zip'); setGithubStatus(null); }}
              style={{
                padding: '0.35rem 0.2rem',
                fontSize: '0.72rem',
                fontWeight: ingestTab === 'zip' ? 700 : 500,
                color: ingestTab === 'zip' ? '#ffffff' : 'var(--text-muted)',
                background: ingestTab === 'zip' ? 'rgba(99, 102, 241, 0.25)' : 'transparent',
                border: ingestTab === 'zip' ? '1px solid rgba(99, 102, 241, 0.4)' : '1px solid transparent',
                borderRadius: 'var(--radius-sm)',
                cursor: 'pointer',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                gap: '0.25rem'
              }}
            >
              📦 ZIP
            </button>
            <button
              type="button"
              onClick={() => { setIngestTab('local'); setGithubStatus(null); }}
              style={{
                padding: '0.35rem 0.2rem',
                fontSize: '0.72rem',
                fontWeight: ingestTab === 'local' ? 700 : 500,
                color: ingestTab === 'local' ? '#ffffff' : 'var(--text-muted)',
                background: ingestTab === 'local' ? 'rgba(99, 102, 241, 0.25)' : 'transparent',
                border: ingestTab === 'local' ? '1px solid rgba(99, 102, 241, 0.4)' : '1px solid transparent',
                borderRadius: 'var(--radius-sm)',
                cursor: 'pointer',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                gap: '0.25rem'
              }}
            >
              📁 Local
            </button>
          </div>

          {/* GitHub Tab Content */}
          {ingestTab === 'github' && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '0.45rem' }}>
              <div style={{ display: 'flex', gap: '0.4rem' }}>
                <input
                  type="text"
                  placeholder="owner/repo or https://github.com/..."
                  value={githubUrl}
                  onChange={(e) => setGithubUrl(e.target.value)}
                  onKeyDown={(e) => { if (e.key === 'Enter') handleGithubPull(); }}
                  style={{
                    flex: 1,
                    background: 'var(--bg-surface)',
                    border: '1px solid var(--border-subtle)',
                    borderRadius: 'var(--radius-sm)',
                    padding: '0.4rem 0.6rem',
                    color: 'var(--text-primary)',
                    fontSize: '0.78rem'
                  }}
                />
                <button
                  onClick={handleGithubPull}
                  disabled={loading || !githubUrl.trim()}
                  className="btn btn-primary"
                  style={{ padding: '0.4rem 0.75rem', fontSize: '0.78rem', whiteSpace: 'nowrap', display: 'flex', alignItems: 'center', gap: '0.3rem' }}
                >
                  {loading ? 'Pulling...' : '⬇️ Pull & Index'}
                </button>
              </div>

              {/* Preset chips for quick testing */}
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.35rem', flexWrap: 'wrap' }}>
                <span style={{ fontSize: '0.65rem', color: 'var(--text-muted)' }}>Quick Presets:</span>
                {[
                  'octocat/Spoon-Knife',
                  'pallets/flask',
                  'expressjs/express'
                ].map((sample) => (
                  <button
                    key={sample}
                    type="button"
                    onClick={() => setGithubUrl(sample)}
                    style={{
                      fontSize: '0.65rem',
                      background: 'rgba(255,255,255,0.05)',
                      border: '1px solid var(--border-subtle)',
                      borderRadius: 'var(--radius-full)',
                      padding: '0.1rem 0.4rem',
                      color: 'var(--text-secondary)',
                      cursor: 'pointer'
                    }}
                  >
                    {sample}
                  </button>
                ))}
              </div>

              {/* Advanced Toggle (Branch, Token) */}
              <div style={{ marginTop: '0.1rem' }}>
                <button
                  type="button"
                  onClick={() => setShowAdvancedGithub(!showAdvancedGithub)}
                  style={{
                    background: 'none',
                    border: 'none',
                    color: 'var(--accent-cyan)',
                    fontSize: '0.68rem',
                    cursor: 'pointer',
                    padding: 0,
                    textDecoration: 'underline'
                  }}
                >
                  {showAdvancedGithub ? '▲ Hide branch & token settings' : '▼ Branch / Private token (optional)'}
                </button>

                {showAdvancedGithub && (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '0.35rem', marginTop: '0.35rem', padding: '0.4rem', background: 'rgba(0,0,0,0.2)', borderRadius: 'var(--radius-sm)' }}>
                    <input
                      type="text"
                      placeholder="Branch (optional, e.g. main)"
                      value={githubBranch}
                      onChange={(e) => setGithubBranch(e.target.value)}
                      style={{
                        background: 'var(--bg-surface)',
                        border: '1px solid var(--border-subtle)',
                        borderRadius: 'var(--radius-sm)',
                        padding: '0.3rem 0.5rem',
                        color: 'var(--text-primary)',
                        fontSize: '0.72rem'
                      }}
                    />
                    <input
                      type="password"
                      placeholder="Personal Access Token (for private repos)"
                      value={githubToken}
                      onChange={(e) => setGithubToken(e.target.value)}
                      style={{
                        background: 'var(--bg-surface)',
                        border: '1px solid var(--border-subtle)',
                        borderRadius: 'var(--radius-sm)',
                        padding: '0.3rem 0.5rem',
                        color: 'var(--text-primary)',
                        fontSize: '0.72rem'
                      }}
                    />
                  </div>
                )}
              </div>

              {/* Status Message */}
              {githubStatus && (
                <div style={{
                  fontSize: '0.72rem',
                  padding: '0.4rem 0.55rem',
                  borderRadius: 'var(--radius-sm)',
                  lineHeight: 1.35,
                  background: githubStatus.type === 'success' ? 'rgba(16, 185, 129, 0.12)' : githubStatus.type === 'error' ? 'rgba(239, 68, 68, 0.12)' : 'rgba(99, 102, 241, 0.12)',
                  border: `1px solid ${githubStatus.type === 'success' ? 'rgba(16, 185, 129, 0.3)' : githubStatus.type === 'error' ? 'rgba(239, 68, 68, 0.3)' : 'rgba(99, 102, 241, 0.3)'}`,
                  color: githubStatus.type === 'success' ? '#34d399' : githubStatus.type === 'error' ? '#f87171' : 'var(--accent-cyan)'
                }}>
                  {githubStatus.message}
                </div>
              )}
            </div>
          )}

          {/* ZIP Tab Content */}
          {ingestTab === 'zip' && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '0.4rem' }}>
              <input 
                type="file" 
                ref={fileInputRef} 
                accept=".zip" 
                onChange={handleZipUpload} 
                style={{ display: 'none' }} 
              />
              <button 
                onClick={() => fileInputRef.current?.click()} 
                disabled={loading}
                className="btn btn-secondary" 
                style={{ fontSize: '0.75rem', padding: '0.5rem', display: 'flex', alignItems: 'center', justifyContent: 'center', gap: '0.35rem' }}
              >
                {loading ? `⏳ Indexing ZIP (${indexingElapsed}s)...` : '📦 Upload & Index Repository (.ZIP)'}
              </button>
              <div style={{ fontSize: '0.68rem', color: 'var(--text-muted)', textAlign: 'center' }}>
                Upload any repository ZIP exported from GitHub, GitLab or local backup
              </div>
            </div>
          )}

          {/* Local Folder Tab Content */}
          {ingestTab === 'local' && (
            <div style={{ display: 'flex', gap: '0.4rem' }}>
              <input 
                type="text" 
                placeholder="Local folder path (e.g. C:/my-project)" 
                value={dirInput}
                onChange={(e) => setDirInput(e.target.value)}
                style={{
                  flex: 1,
                  background: 'var(--bg-surface)',
                  border: '1px solid var(--border-subtle)',
                  borderRadius: 'var(--radius-sm)',
                  padding: '0.4rem 0.6rem',
                  color: 'var(--text-primary)',
                  fontSize: '0.8rem'
                }}
              />
              <button onClick={() => handleIngest()} disabled={loading || !dirInput.trim()} className="btn btn-primary" style={{ padding: '0.4rem 0.75rem', fontSize: '0.8rem', whiteSpace: 'nowrap' }}>
                {loading ? 'Indexing...' : 'Index'}
              </button>
            </div>
          )}

          {/* Live Indexing Status Banner */}
          {indexingStatus.state !== 'idle' && (
            <div style={{
              fontSize: '0.72rem',
              padding: '0.45rem 0.6rem',
              borderRadius: 'var(--radius-sm)',
              lineHeight: 1.4,
              background: indexingStatus.state === 'indexing'
                ? 'rgba(245, 158, 11, 0.1)'
                : indexingStatus.state === 'success'
                ? 'rgba(16, 185, 129, 0.12)'
                : 'rgba(244, 63, 94, 0.12)',
              border: `1px solid ${
                indexingStatus.state === 'indexing'
                  ? 'rgba(245, 158, 11, 0.35)'
                  : indexingStatus.state === 'success'
                  ? 'rgba(16, 185, 129, 0.35)'
                  : 'rgba(244, 63, 94, 0.35)'
              }`,
              color: indexingStatus.state === 'indexing'
                ? '#fbbf24'
                : indexingStatus.state === 'success'
                ? '#34d399'
                : '#fb7185'
            }}>
              <div style={{ fontWeight: 700 }}>
                {indexingStatus.state === 'indexing' ? `⏳ ${indexingStatus.message} (${indexingElapsed}s)` : indexingStatus.state === 'success' ? `✅ ${indexingStatus.message}` : `❌ ${indexingStatus.message}`}
              </div>
              {indexingStatus.detail && (
                <div style={{ fontSize: '0.67rem', opacity: 0.9, marginTop: '0.15rem' }}>
                  {indexingStatus.detail}
                </div>
              )}
            </div>
          )}

          {/* Reset Default Sample */}
          <button 
            onClick={() => handleIngest('')} 
            disabled={loading}
            className="btn btn-secondary" 
            style={{ fontSize: '0.7rem', padding: '0.28rem', opacity: 0.75, marginTop: '0.2rem' }}
          >
            🔄 Reset to Sample Microservice
          </button>
        </div>

        {/* File Search */}
        <div>
          <input
            type="text"
            placeholder="Search files..."
            value={fileSearch}
            onChange={(e) => setFileSearch(e.target.value)}
            style={{
              width: '100%',
              background: 'var(--bg-surface)',
              border: '1px solid var(--border-subtle)',
              borderRadius: 'var(--radius-sm)',
              padding: '0.4rem 0.6rem',
              color: 'var(--text-primary)',
              fontSize: '0.8rem'
            }}
          />
        </div>

        {/* File List */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: '0.35rem', flex: 1, overflowY: 'auto' }}>
          <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', fontWeight: 600 }}>INDEXED FILES</div>
          
          {filteredFiles.length === 0 ? (
            <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)', padding: '1rem', textAlign: 'center' }}>
              {files.length === 0 ? 'No files indexed. Click Re-Index Sample Project above.' : 'No files match your search.'}
            </div>
          ) : (
            filteredFiles.map((f, i) => {
              const isSelected = selectedFile === f;
              const ext = f.split('.').pop();
              return (
                <div 
                  key={i} 
                  onClick={() => {
                    handleSelectFile(f);
                    setImpactTarget(f);
                  }}
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    padding: '0.45rem 0.65rem',
                    background: isSelected ? 'rgba(99, 102, 241, 0.15)' : 'var(--bg-surface)',
                    border: isSelected ? '1px solid var(--primary)' : '1px solid var(--border-subtle)',
                    borderRadius: 'var(--radius-sm)',
                    cursor: 'pointer',
                    fontSize: '0.825rem',
                    transition: 'all 0.15s ease'
                  }}
                >
                  <span style={{ color: isSelected ? 'var(--accent-cyan)' : 'var(--text-primary)', fontWeight: isSelected ? 600 : 400, wordBreak: 'break-all' }}>
                    📄 {f}
                  </span>
                  <span className="badge badge-secondary" style={{ fontSize: '0.65rem', marginLeft: '0.5rem' }}>
                    {ext.toUpperCase()}
                  </span>
                </div>
              );
            })
          )}
        </div>
      </div>

      {/* Right Pane: Multi-View Intelligence Center */}
      <div className="card" style={{ display: 'flex', flexDirection: 'column', gap: '1rem', overflowY: 'auto' }}>
        {/* Navigation Tabs */}
        <div style={{ display: 'flex', gap: '0.5rem', borderBottom: '1px solid var(--border-subtle)', paddingBottom: '0.5rem', flexWrap: 'wrap' }}>
          <button
            onClick={() => setActiveView('code')}
            className={`btn ${activeView === 'code' ? 'btn-primary' : 'btn-secondary'}`}
            style={{ fontSize: '0.8rem', padding: '0.35rem 0.75rem' }}
          >
            📄 Source Code
          </button>
          <button
            onClick={() => {
              setActiveView('sourcegraph');
              fetchSourcegraphStatus();
            }}
            className={`btn ${activeView === 'sourcegraph' ? 'btn-primary' : 'btn-secondary'}`}
            style={{ fontSize: '0.8rem', padding: '0.35rem 0.75rem' }}
          >
            🌐 Sourcegraph Search
          </button>
          <button
            onClick={() => {
              setActiveView('symbols');
              fetchSymbols();
            }}
            className={`btn ${activeView === 'symbols' ? 'btn-primary' : 'btn-secondary'}`}
            style={{ fontSize: '0.8rem', padding: '0.35rem 0.75rem' }}
          >
            🧩 AST Symbol Explorer ({symbols.length})
          </button>
          <button
            onClick={() => {
              setActiveView('impact');
              if (!impactData) handleRunChangeImpact(selectedFile || 'models/user.py');
            }}
            className={`btn ${activeView === 'impact' ? 'btn-primary' : 'btn-secondary'}`}
            style={{ fontSize: '0.8rem', padding: '0.35rem 0.75rem' }}
          >
            💥 Change Impact Analysis
          </button>
        </div>

        {/* View 1: Source Code Viewer */}
        {activeView === 'code' && (
          selectedFile && fileDetails ? (
            <>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.5rem', borderBottom: '1px solid var(--border-subtle)', paddingBottom: '0.75rem' }}>
                <div>
                  <div style={{ fontSize: '1.05rem', fontWeight: 700, color: 'var(--text-primary)' }}>
                    📄 {fileDetails.path}
                  </div>
                  <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
                    {fileDetails.lines} lines
                  </div>
                </div>

                <div style={{ display: 'flex', gap: '0.5rem' }}>
                  <button 
                    onClick={() => {
                      setImpactTarget(fileDetails.path);
                      setActiveView('impact');
                      handleRunChangeImpact(fileDetails.path);
                    }}
                    className="btn btn-secondary"
                    style={{ fontSize: '0.75rem', padding: '0.35rem 0.75rem' }}
                  >
                    💥 Analyze Impact
                  </button>
                  <button 
                    onClick={handleCopyCode} 
                    className="btn btn-secondary" 
                    style={{ fontSize: '0.75rem', padding: '0.35rem 0.75rem' }}
                  >
                    {copied ? '✅ Copied!' : '📋 Copy File'}
                  </button>
                </div>
              </div>

              <div style={{ flex: 1, display: 'flex', flexDirection: 'column', marginTop: '0.5rem', borderRadius: 'var(--radius-sm)', overflow: 'hidden', border: '1px solid var(--border-subtle)', background: '#05070e' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '0.4rem 0.85rem', background: '#090d16', borderBottom: '1px solid var(--border-subtle)' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.35rem' }}>
                    <span style={{ width: '9px', height: '9px', borderRadius: '50%', background: '#f43f5e', display: 'inline-block' }}></span>
                    <span style={{ width: '9px', height: '9px', borderRadius: '50%', background: '#f59e0b', display: 'inline-block' }}></span>
                    <span style={{ width: '9px', height: '9px', borderRadius: '50%', background: '#10b981', display: 'inline-block' }}></span>
                    <span style={{ fontSize: '0.75rem', fontFamily: 'var(--font-mono)', color: 'var(--accent-cyan)', marginLeft: '0.5rem', fontWeight: 600 }}>
                      {fileDetails.path}
                    </span>
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.6rem' }}>
                    <span style={{ fontSize: '0.68rem', fontFamily: 'var(--font-mono)', color: 'var(--text-muted)' }}>
                      {fileDetails.lines} lines
                    </span>
                    <span style={{ fontSize: '0.68rem', fontFamily: 'var(--font-mono)', color: 'var(--text-dim)', padding: '0.1rem 0.35rem', background: 'rgba(255,255,255,0.05)', borderRadius: '3px' }}>
                      UTF-8
                    </span>
                  </div>
                </div>
                <div style={{ flex: 1, minHeight: '480px', overflowY: 'auto', padding: '1rem', background: '#05070e' }}>
                  <pre style={{ margin: 0, fontSize: '0.825rem', fontFamily: 'var(--font-mono)', lineHeight: 1.6, color: '#e2e8f0' }}>
                    {fileDetails.content}
                  </pre>
                </div>
              </div>
            </>
          ) : loadingFile ? (
            <div style={{ textAlign: 'center', padding: '3rem', color: 'var(--text-muted)' }}>
              Loading file content...
            </div>
          ) : (
            <div style={{ textAlign: 'center', padding: '3rem', color: 'var(--text-muted)' }}>
              Select any file on the left to view its source code.
            </div>
          )
        )}

        {/* View 2: Sourcegraph Search & Live Status */}
        {activeView === 'sourcegraph' && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
            <div style={{ background: 'var(--bg-surface)', padding: '1rem', borderRadius: 'var(--radius-sm)', border: '1px solid var(--border-subtle)' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.5rem' }}>
                <h4 style={{ margin: 0, fontSize: '0.95rem', color: 'var(--text-primary)' }}>
                  🌐 Sourcegraph Endpoint Status
                </h4>
                <span className={`badge ${sgStatus?.connected && sgStatus?.repo_accessible ? 'badge-success' : 'badge-warning'}`}>
                  {sgStatus?.status || 'CHECKING...'}
                </span>
              </div>
              <div style={{ fontSize: '0.8rem', color: 'var(--text-secondary)', display: 'flex', flexDirection: 'column', gap: '0.3rem' }}>
                <div><strong>Endpoint:</strong> <code>{sgStatus?.endpoint || 'https://sourcegraph.com/.api/graphql'}</code></div>
                <div><strong>Target Repo:</strong> <code style={{ color: 'var(--accent-cyan)', fontWeight: 600 }}>{selectedRepo === 'all' ? '🌐 All Indexed Repositories' : (selectedRepo || sgStatus?.target_repo || 'sample_project')}</code></div>
                <div><strong>Status Detail:</strong> {sgStatus?.message || 'Inspecting connectivity...'}</div>
                {sgStatus?.latency_ms !== undefined && (
                  <div><strong>API Latency:</strong> {sgStatus.latency_ms} ms</div>
                )}
              </div>
            </div>

            {/* Code Search Input */}
            <div style={{ display: 'flex', gap: '0.5rem' }}>
              <input
                type="text"
                placeholder="Search across repository via Sourcegraph (e.g. authenticate_user)..."
                value={sgQuery}
                onChange={(e) => setSgQuery(e.target.value)}
                onKeyDown={(e) => e.key === 'Enter' && handleSourcegraphSearch()}
                style={{
                  flex: 1,
                  background: 'var(--bg-surface)',
                  border: '1px solid var(--border-subtle)',
                  borderRadius: 'var(--radius-sm)',
                  padding: '0.5rem 0.75rem',
                  color: 'var(--text-primary)',
                  fontSize: '0.85rem'
                }}
              />
              <button
                onClick={handleSourcegraphSearch}
                disabled={sgLoading || !sgQuery.trim()}
                className="btn btn-primary"
                style={{ padding: '0.5rem 1rem' }}
              >
                {sgLoading ? 'Searching...' : '🔍 Search'}
              </button>
            </div>

            {/* Results Display */}
            {sgResults && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem' }}>
                <div style={{ fontSize: '0.85rem', fontWeight: 600, color: 'var(--text-secondary)' }}>
                  Search Results ({sgResults.total_matches || sgResults.results?.length || 0} matches):
                </div>

                {sgResults.notice && (
                  <div style={{ padding: '0.6rem 0.85rem', background: 'rgba(14, 165, 233, 0.1)', border: '1px solid rgba(14, 165, 233, 0.3)', borderRadius: 'var(--radius-sm)', color: 'var(--accent-cyan)', fontSize: '0.8rem', display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                    <span>⚡ {sgResults.notice}</span>
                    {sgResults.files_scanned !== undefined && (
                      <span className="badge badge-info">{sgResults.files_scanned} files inspected</span>
                    )}
                  </div>
                )}

                {sgResults.error && (
                  <div style={{ padding: '0.75rem', background: 'rgba(244, 63, 94, 0.1)', border: '1px solid rgba(244, 63, 94, 0.3)', borderRadius: 'var(--radius-sm)', color: '#fb7185', fontSize: '0.85rem' }}>
                    ⚠️ {sgResults.error}
                  </div>
                )}

                {sgResults.results && sgResults.results.length === 0 && !sgResults.error && (
                  <div style={{ textAlign: 'center', padding: '2rem', color: 'var(--text-muted)', fontSize: '0.85rem' }}>
                    No matching code references found for <code>{sgQuery}</code> in {selectedRepo === 'all' ? 'all indexed repositories' : selectedRepo} ({sgResults.files_scanned || 0} files scanned).
                  </div>
                )}

                {sgResults.results && sgResults.results.map((r, rIdx) => (
                  <div key={rIdx} className="code-block" style={{ padding: '0.75rem' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', color: 'var(--accent-cyan)', fontWeight: 600, fontSize: '0.8rem', marginBottom: '0.4rem' }}>
                      <span>📄 {r.file} ({r.lines})</span>
                      <span className="badge badge-info">{r.source_type}</span>
                    </div>
                    <pre style={{ margin: 0, fontSize: '0.78rem', color: 'var(--text-primary)' }}>
                      {r.preview || r.content}
                    </pre>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {/* View 3: AST Symbol Explorer */}
        {activeView === 'symbols' && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <h4 style={{ margin: 0, fontSize: '0.95rem', color: 'var(--text-primary)' }}>
                🧩 Repository AST Symbols ({symbols.length} Extracted)
              </h4>
              <input
                type="text"
                placeholder="Filter symbols..."
                value={symbolSearch}
                onChange={(e) => setSymbolSearch(e.target.value)}
                style={{
                  background: 'var(--bg-surface)',
                  border: '1px solid var(--border-subtle)',
                  borderRadius: 'var(--radius-sm)',
                  padding: '0.35rem 0.6rem',
                  fontSize: '0.8rem',
                  color: 'var(--text-primary)'
                }}
              />
            </div>

            <div style={{ display: 'flex', flexDirection: 'column', gap: '0.65rem', maxHeight: '550px', overflowY: 'auto' }}>
              {filteredSymbols.length === 0 ? (
                <div style={{ textAlign: 'center', padding: '2rem', color: 'var(--text-muted)', fontSize: '0.85rem' }}>
                  No AST symbols found for repository: <code>{selectedRepo}</code>.
                </div>
              ) : (
                filteredSymbols.map((s, idx) => (
                  <div key={idx} className="code-block" style={{ padding: '0.85rem', flexShrink: 0, minHeight: 'fit-content' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.35rem' }}>
                      <span style={{ color: 'var(--accent-cyan)', fontWeight: 700, fontSize: '0.9rem' }}>
                        {s.kind === 'class' ? '🏛️' : '⚡'} {s.name}
                      </span>
                      <div style={{ display: 'flex', gap: '0.4rem', alignItems: 'center' }}>
                        {s.repo_id && (
                          <span className="badge badge-info" style={{ fontSize: '0.68rem' }}>
                            📦 {s.repo_id}
                          </span>
                        )}
                        <span className="badge badge-secondary" style={{ fontSize: '0.68rem' }}>
                          {s.kind}
                        </span>
                      </div>
                    </div>
                    <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', fontFamily: 'var(--font-mono)', wordBreak: 'break-all' }}>
                      ID: {s.symbol_id}
                    </div>
                    <div style={{ fontSize: '0.78rem', color: 'var(--text-secondary)', marginTop: '0.25rem' }}>
                      📍 File: <code>{s.file}</code> ({s.lines})
                      {s.args && s.args.length > 0 && (
                        <span style={{ marginLeft: '0.5rem' }}>Parameters: <code>({s.args.join(', ')})</code></span>
                      )}
                    </div>
                  </div>
                ))
              )}
            </div>
          </div>
        )}

        {/* View 4: Change Impact Analysis */}
        {activeView === 'impact' && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
            <div style={{ background: 'var(--bg-surface)', padding: '1rem', borderRadius: 'var(--radius-sm)', border: '1px solid var(--border-subtle)' }}>
              <h4 style={{ margin: 0, fontSize: '0.95rem', color: 'var(--text-primary)', marginBottom: '0.4rem' }}>
                💥 Change Impact & Dependency Propagation Analyzer
              </h4>
              <p style={{ margin: 0, fontSize: '0.8rem', color: 'var(--text-secondary)', lineHeight: 1.45 }}>
                Select a file to inspect downstream architectural impact if its schema, functions, or interface changes.
              </p>
              <div style={{ display: 'flex', gap: '0.5rem', marginTop: '0.75rem' }}>
                <select
                  value={impactTarget}
                  onChange={(e) => {
                    setImpactTarget(e.target.value);
                    handleRunChangeImpact(e.target.value);
                  }}
                  style={{
                    flex: 1,
                    background: 'var(--bg-dark)',
                    border: '1px solid var(--border-subtle)',
                    borderRadius: 'var(--radius-sm)',
                    padding: '0.4rem 0.6rem',
                    color: 'var(--text-primary)',
                    fontSize: '0.85rem'
                  }}
                >
                  {files.map((f, fIdx) => (
                    <option key={fIdx} value={f}>{f}</option>
                  ))}
                </select>
                <button
                  onClick={() => handleRunChangeImpact(impactTarget)}
                  disabled={impactLoading}
                  className="btn btn-primary"
                  style={{ fontSize: '0.8rem', padding: '0.4rem 0.85rem' }}
                >
                  {impactLoading ? 'Analyzing...' : '⚡ Compute Impact'}
                </button>
              </div>
            </div>

            {/* Impact Results */}
            {impactData && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem' }}>
                {/* Summary Banner */}
                <div style={{ display: 'flex', gap: '0.75rem', flexWrap: 'wrap' }}>
                  <div className="badge badge-info" style={{ padding: '0.45rem 0.8rem', fontSize: '0.8rem' }}>
                    Target: {impactData.target_file} {impactData.repository ? `(${impactData.repository})` : ''}
                  </div>
                  <div className={`badge ${impactData.is_critical_core_file ? 'badge-danger' : 'badge-warning'}`} style={{ padding: '0.45rem 0.8rem', fontSize: '0.8rem' }}>
                    {impactData.total_affected_count} Potentially Affected Files
                  </div>
                  {impactData.is_critical_core_file && (
                    <div className="badge badge-danger" style={{ padding: '0.45rem 0.8rem', fontSize: '0.8rem' }}>
                      🔥 Critical Core Module
                    </div>
                  )}
                </div>

                {/* Important Scope Notice */}
                <div style={{ padding: '0.65rem 0.85rem', background: 'rgba(59, 130, 246, 0.08)', border: '1px solid rgba(59, 130, 246, 0.25)', borderRadius: 'var(--radius-sm)', color: '#93c5fd', fontSize: '0.78rem' }}>
                  ℹ️ <strong>Scope Notice:</strong> {impactData.relationship_scope_notice}
                </div>

                {/* Leaf Notice if 0 affected */}
                {impactData.leaf_notice && (
                  <div style={{ padding: '0.65rem 0.85rem', background: 'rgba(16, 185, 129, 0.08)', border: '1px solid rgba(16, 185, 129, 0.25)', borderRadius: 'var(--radius-sm)', color: '#6ee7b7', fontSize: '0.78rem' }}>
                    🌿 <strong>Analysis Verdict:</strong> {impactData.leaf_notice}
                  </div>
                )}

                {/* Direct Dependents */}
                <div>
                  <h5 style={{ margin: '0 0 0.4rem 0', fontSize: '0.85rem', color: 'var(--accent-emerald)' }}>
                    Directly Affected Files ({impactData.directly_affected_files?.length || 0}):
                  </h5>
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '0.4rem' }}>
                    {impactData.direct_evidence && impactData.direct_evidence.map((ev, eIdx) => (
                      <div key={eIdx} className="code-block" style={{ padding: '0.6rem' }}>
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                          <div style={{ color: 'var(--accent-cyan)', fontWeight: 600, fontSize: '0.8rem' }}>
                            📄 {ev.dependent_file} (Line {ev.line_number})
                          </div>
                          <div style={{ display: 'flex', gap: '0.35rem', alignItems: 'center' }}>
                            {ev.relationship_type && (
                              <span className="badge badge-info" style={{ fontSize: '0.62rem' }}>
                                🔗 {ev.relationship_type}
                              </span>
                            )}
                            {ev.repository && (
                              <span className="badge badge-secondary" style={{ fontSize: '0.62rem' }}>
                                📦 {ev.repository}
                              </span>
                            )}
                          </div>
                        </div>
                        {ev.reason && (
                          <div style={{ color: '#93c5fd', fontSize: '0.74rem', marginTop: '0.25rem' }}>
                            💡 {ev.reason}
                          </div>
                        )}
                        <pre style={{ margin: '0.25rem 0 0 0', fontSize: '0.75rem', color: 'var(--text-secondary)' }}>
                          {ev.statement}
                        </pre>
                      </div>
                    ))}
                  </div>
                </div>

                {/* Transitive Dependents */}
                {impactData.transitively_affected_files && impactData.transitively_affected_files.length > 0 && (
                  <div>
                    <h5 style={{ margin: '0.5rem 0 0.4rem 0', fontSize: '0.85rem', color: 'var(--accent-amber)' }}>
                      Transitively Affected Files ({impactData.transitively_affected_files.length}):
                    </h5>
                    <div style={{ display: 'flex', flexDirection: 'column', gap: '0.45rem' }}>
                      {impactData.transitively_affected_files.map((tr, tIdx) => (
                        <div key={tIdx} style={{ padding: '0.55rem 0.75rem', background: 'var(--bg-surface)', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-sm)', fontSize: '0.78rem' }}>
                          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                            <span style={{ color: 'var(--text-primary)', fontWeight: 600 }}>📄 {tr.file}</span>
                            <span className="badge badge-warning" style={{ fontSize: '0.65rem' }}>Depth {tr.depth}</span>
                          </div>
                          {tr.reason ? (
                            <div style={{ color: '#fed7aa', fontSize: '0.74rem', marginTop: '0.25rem', lineHeight: 1.4 }}>
                              ⛓️ {tr.reason}
                            </div>
                          ) : (
                            <div style={{ color: 'var(--text-muted)', fontSize: '0.72rem', marginTop: '0.2rem' }}>
                              Chain: {tr.causal_path}
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
