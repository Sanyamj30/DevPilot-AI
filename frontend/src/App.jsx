import React, { useState, useEffect } from 'react';
import ChatInterface from './components/ChatInterface';
import CodebaseExplorer from './components/CodebaseExplorer';
import BugHunter from './components/BugHunter';
import AIDebugger from './components/AIDebugger';
import EvaluationDashboard from './components/EvaluationDashboard';
import AdaptiveEvaluationDashboard from './components/AdaptiveEvaluationDashboard';
import GuardrailsConsole from './components/GuardrailsConsole';
import AgentStudio from './components/AgentStudio';
import LiveFlowMonitor from './components/LiveFlowMonitor';

// Professional SVGs for Developer UI
const Icons = {
  Chat: () => (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z" />
    </svg>
  ),
  Codebase: () => (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <polyline points="16 18 22 12 16 6" />
      <polyline points="8 6 2 12 8 18" />
    </svg>
  ),
  Bug: () => (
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
  ),
  Eval: () => (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <line x1="18" y1="20" x2="18" y2="10" />
      <line x1="12" y1="20" x2="12" y2="4" />
      <line x1="6" y1="20" x2="6" y2="14" />
    </svg>
  ),
  Adaptive: () => (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <circle cx="12" cy="12" r="10" />
      <path d="m4.93 4.93 4.24 4.24" />
      <path d="m14.83 9.17 4.24-4.24" />
      <path d="m14.83 14.83 4.24 4.24" />
      <path d="m9.17 14.83-4.24 4.24" />
      <circle cx="12" cy="12" r="4" />
    </svg>
  ),
  Guardrails: () => (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
      <polyline points="9 12 11 14 15 10" />
    </svg>
  ),
  Agent: () => (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <rect x="4" y="4" width="16" height="16" rx="2" />
      <rect x="9" y="9" width="6" height="6" />
      <line x1="9" y1="1" x2="9" y2="4" />
      <line x1="15" y1="1" x2="15" y2="4" />
      <line x1="9" y1="20" x2="9" y2="23" />
      <line x1="15" y1="20" x2="15" y2="23" />
      <line x1="20" y1="9" x2="23" y2="9" />
      <line x1="20" y1="14" x2="23" y2="14" />
      <line x1="1" y1="9" x2="4" y2="9" />
      <line x1="1" y1="14" x2="4" y2="14" />
    </svg>
  ),
  Terminal: () => (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <polyline points="4 17 10 11 4 5" />
      <line x1="12" y1="19" x2="20" y2="19" />
    </svg>
  ),
  Activity: () => (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <polyline points="22 12 18 12 15 21 9 3 6 12 2 12" />
    </svg>
  )
};

class TabErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false, error: null };
  }
  static getDerivedStateFromError(error) {
    return { hasError: true, error };
  }
  componentDidCatch(error, errorInfo) {
    console.error("Workspace error caught:", error, errorInfo);
  }
  render() {
    if (this.state.hasError) {
      return (
        <div style={{
          padding: '2.5rem',
          background: 'rgba(244, 63, 94, 0.05)',
          border: '1px solid rgba(244, 63, 94, 0.25)',
          borderRadius: 'var(--radius-md)',
          color: '#fb7185',
          maxWidth: '800px',
          margin: '2rem auto'
        }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem', marginBottom: '1rem' }}>
            <span style={{ fontSize: '1.5rem' }}>⚠️</span>
            <div>
              <h3 style={{ fontSize: '1.1rem', fontWeight: 700, color: '#ffffff' }}>Workspace Exception Caught</h3>
              <p style={{ fontSize: '0.85rem', color: 'var(--text-secondary)' }}>A runtime error was caught by the boundary governor.</p>
            </div>
          </div>
          <pre style={{
            margin: '1rem 0',
            padding: '1rem',
            background: '#07090f',
            border: '1px solid var(--border-subtle)',
            borderRadius: 'var(--radius-sm)',
            fontSize: '0.8rem',
            color: '#f43f5e',
            overflowX: 'auto',
            fontFamily: 'var(--font-mono)'
          }}>
            {this.state.error?.message || String(this.state.error)}
          </pre>
          <button
            onClick={() => this.setState({ hasError: false, error: null })}
            className="btn btn-primary"
            style={{ fontSize: '0.8rem', padding: '0.45rem 1rem' }}
          >
            🔄 Reset & Reload Workspace
          </button>
        </div>
      );
    }
    return this.props.children;
  }
}

export default function App() {
  const [activeTab, setActiveTab] = useState(() => {
    return sessionStorage.getItem('devpilot_active_tab') || 'chat';
  });

  const [activeRepoName, setActiveRepoName] = useState(() => {
    return sessionStorage.getItem('devpilot_active_repo') || localStorage.getItem('devpilot_active_repo') || 'legalaid-legal-research-workspace-main (3)';
  });

  const [systemHealth, setSystemHealth] = useState({
    status: 'checking',
    models: ['qwen2.5-coder:1.5b', 'starcoder2:3b', 'codellama:latest', 'deepseek-coder:1.3b'],
    code_models: ['qwen2.5-coder:1.5b', 'starcoder2:3b', 'codellama:latest', 'deepseek-coder:1.3b'],
    embedding_models: ['nomic-embed-text:latest'],
    total_files: 276,
    total_chunks: 0
  });

  const fetchHealth = async () => {
    try {
      const res = await fetch('/api/health');
      const data = await res.json();
      setSystemHealth({
        ...data,
        models: data.code_models || data.models || [],
        code_models: data.code_models || data.models || [],
        embedding_models: data.embedding_models || []
      });
      const savedRepo = sessionStorage.getItem('devpilot_active_repo') || localStorage.getItem('devpilot_active_repo');
      if (savedRepo) setActiveRepoName(savedRepo);
    } catch (e) {
      setSystemHealth((prev) => ({ ...prev, status: 'offline' }));
    }
  };

  useEffect(() => {
    fetchHealth();
    const interval = setInterval(fetchHealth, 15000);
    return () => clearInterval(interval);
  }, []);

  const navSections = [
    {
      title: 'WORKSPACE',
      items: [
        { id: 'chat', label: 'Chat Assistant', desc: 'Interactive AI Copilot & Patching', icon: Icons.Chat },
        { id: 'codebase', label: 'Codebase Explorer', desc: 'AST Symbols & File Inspector', icon: Icons.Codebase },
        { id: 'bugs', label: 'Bug Hunter', desc: 'AST Flaws & Vulnerability Scanner', icon: Icons.Bug },
        { id: 'debugger', label: 'AI Debugger', desc: 'Repo Flowchart, AI Fixes & Diffs', icon: Icons.Bug }
      ]
    },
    {
      title: 'BENCHMARK & INTELLIGENCE',
      items: [
        { id: 'eval', label: 'Evaluation Dashboard', desc: 'Rigorous 25-Task Model Benchmarking', icon: Icons.Eval },
        { id: 'adaptive', label: 'Adaptive Evaluation', desc: 'Targeted Adversarial Probing', icon: Icons.Adaptive }
      ]
    },
    {
      title: 'GOVERNANCE & SAFETY',
      items: [
        { id: 'guardrails', label: 'Guardrails Console', desc: 'Scope, Injection & Hallucination Defense', icon: Icons.Guardrails },
        { id: 'agent', label: 'Autonomous Agent', desc: 'Auto-Repair & Sandboxed QA Engine', icon: Icons.Agent },
        { id: 'liveflow', label: 'Live System Flow', desc: 'Real-Time Pipeline & Agent Telemetry', icon: Icons.Activity }
      ]
    }
  ];

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100vh', width: '100vw', background: 'var(--bg-dark)', overflow: 'hidden' }}>
      
      {/* Sleek Top Navigation Bar */}
      <header style={{
        height: '60px',
        borderBottom: '1px solid var(--border-subtle)',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        padding: '0 1.25rem',
        background: 'rgba(10, 14, 22, 0.85)',
        backdropFilter: 'blur(16px)',
        zIndex: 50
      }}>
        {/* Brand & Platform Identity */}
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.85rem' }}>
          <div style={{
            width: '34px',
            height: '34px',
            borderRadius: '9px',
            background: 'linear-gradient(135deg, #6366f1 0%, #06b6d4 100%)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            boxShadow: '0 0 20px rgba(99, 102, 241, 0.45)',
            border: '1px solid rgba(255, 255, 255, 0.2)'
          }}>
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#ffffff" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
              <polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2" />
            </svg>
          </div>
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '0.45rem' }}>
              <span style={{ fontWeight: 800, fontSize: '1.05rem', letterSpacing: '-0.02em', color: '#ffffff' }}>
                DevPilot <span style={{ color: 'var(--accent-cyan)' }}>AI</span>
              </span>
            </div>
            <div style={{ fontSize: '0.68rem', color: 'var(--text-muted)', fontWeight: 500 }}>
              Enterprise Codebase Intelligence & Autonomous Engineering Platform
            </div>
          </div>
        </div>

        {/* Center Live Telemetry Pills */}
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.6rem' }}>
          {/* Active Repository Pill */}
          <div style={{
            display: 'flex',
            alignItems: 'center',
            gap: '0.45rem',
            padding: '0.3rem 0.75rem',
            background: 'rgba(15, 23, 42, 0.8)',
            border: '1px solid var(--border-subtle)',
            borderRadius: 'var(--radius-full)',
            fontSize: '0.75rem',
            fontFamily: 'var(--font-mono)',
            color: 'var(--text-secondary)'
          }}>
            <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="var(--accent-cyan)" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z" />
            </svg>
            <span style={{ color: '#ffffff', fontWeight: 600 }}>{activeRepoName}</span>
            <span style={{ color: 'var(--text-dim)' }}>|</span>
            <span style={{ color: 'var(--accent-emerald)', fontSize: '0.7rem' }}>main</span>
          </div>

          {/* Local LLM Engine Pill */}
          <div style={{
            display: 'flex',
            alignItems: 'center',
            gap: '0.45rem',
            padding: '0.3rem 0.75rem',
            background: 'rgba(15, 23, 42, 0.8)',
            border: '1px solid var(--border-subtle)',
            borderRadius: 'var(--radius-full)',
            fontSize: '0.75rem',
            fontFamily: 'var(--font-mono)',
            color: 'var(--text-secondary)'
          }}>
            <span className="badge-dot badge-dot-success"></span>
            <span style={{ color: 'var(--text-muted)' }}>Engine:</span>
            <span style={{ color: '#ffffff', fontWeight: 600 }}>Ollama (IPv4 Live)</span>
            <span style={{ fontSize: '0.68rem', color: 'var(--accent-cyan)' }}>qwen2.5-coder</span>
          </div>
        </div>

        {/* Right Status Actions */}
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.65rem' }}>
          <div style={{
            display: 'flex',
            alignItems: 'center',
            gap: '0.45rem',
            padding: '0.25rem 0.65rem',
            background: systemHealth.status === 'online' ? 'rgba(16, 185, 129, 0.08)' : 'rgba(244, 63, 94, 0.08)',
            border: `1px solid ${systemHealth.status === 'online' ? 'rgba(16, 185, 129, 0.25)' : 'rgba(244, 63, 94, 0.25)'}`,
            borderRadius: 'var(--radius-full)',
            fontSize: '0.75rem',
            fontWeight: 600
          }}>
            <span className={`badge-dot ${systemHealth.status === 'online' ? 'badge-dot-success' : 'badge-dot-rose'}`}></span>
            <span style={{ color: systemHealth.status === 'online' ? '#34d399' : '#fb7185' }}>
              {systemHealth.status === 'online' ? 'Engine Operational' : 'Engine Offline'}
            </span>
          </div>
        </div>
      </header>

      {/* Main Studio Body */}
      <div style={{ display: 'flex', flex: 1, overflow: 'hidden' }}>
        
        {/* Sleek Sidebar Navigation */}
        <aside style={{
          width: '260px',
          borderRight: '1px solid var(--border-subtle)',
          padding: '1rem 0.85rem',
          display: 'flex',
          flexDirection: 'column',
          gap: '1.25rem',
          background: 'linear-gradient(180deg, #090c14 0%, #06080d 100%)',
          userSelect: 'none'
        }}>
          {navSections.map((sec, secIdx) => (
            <div key={secIdx} style={{ display: 'flex', flexDirection: 'column', gap: '0.3rem' }}>
              <div style={{
                fontSize: '0.68rem',
                fontWeight: 700,
                color: 'var(--text-muted)',
                letterSpacing: '0.06em',
                paddingLeft: '0.75rem',
                marginBottom: '0.2rem'
              }}>
                {sec.title}
              </div>

              {sec.items.map((tab) => {
                const IconComponent = tab.icon;
                const isActive = activeTab === tab.id;
                return (
                  <button
                    key={tab.id}
                    onClick={() => {
                      setActiveTab(tab.id);
                      sessionStorage.setItem('devpilot_active_tab', tab.id);
                    }}
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      gap: '0.75rem',
                      padding: '0.6rem 0.85rem',
                      borderRadius: 'var(--radius-sm)',
                      border: isActive ? '1px solid rgba(99, 102, 241, 0.4)' : '1px solid transparent',
                      background: isActive 
                        ? 'linear-gradient(90deg, rgba(99, 102, 241, 0.16) 0%, rgba(99, 102, 241, 0.04) 100%)' 
                        : 'transparent',
                      color: isActive ? '#ffffff' : 'var(--text-secondary)',
                      cursor: 'pointer',
                      textAlign: 'left',
                      transition: 'all 0.18s cubic-bezier(0.16, 1, 0.3, 1)',
                      position: 'relative'
                    }}
                    onMouseEnter={(e) => {
                      if (!isActive) {
                        e.currentTarget.style.background = 'rgba(255, 255, 255, 0.04)';
                        e.currentTarget.style.color = '#ffffff';
                      }
                    }}
                    onMouseLeave={(e) => {
                      if (!isActive) {
                        e.currentTarget.style.background = 'transparent';
                        e.currentTarget.style.color = 'var(--text-secondary)';
                      }
                    }}
                  >
                    {isActive && (
                      <div style={{
                        position: 'absolute',
                        left: 0,
                        top: '20%',
                        bottom: '20%',
                        width: '3px',
                        borderRadius: '0 2px 2px 0',
                        background: 'linear-gradient(180deg, #6366f1, #06b6d4)',
                        boxShadow: '0 0 10px #6366f1'
                      }} />
                    )}

                    <div style={{
                      color: isActive ? 'var(--accent-cyan)' : 'var(--text-muted)',
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                      transition: 'color 0.2s ease'
                    }}>
                      <IconComponent />
                    </div>

                    <div style={{ display: 'flex', flexDirection: 'column', overflow: 'hidden' }}>
                      <span style={{
                        fontWeight: isActive ? 700 : 500,
                        fontSize: '0.84rem',
                        lineHeight: 1.25,
                        color: isActive ? '#ffffff' : 'var(--text-primary)'
                      }}>
                        {tab.label}
                      </span>
                      <span style={{
                        fontSize: '0.67rem',
                        color: 'var(--text-muted)',
                        marginTop: '0.15rem',
                        whiteSpace: 'nowrap',
                        overflow: 'hidden',
                        textOverflow: 'ellipsis'
                      }}>
                        {tab.desc}
                      </span>
                    </div>
                  </button>
                );
              })}
            </div>
          ))}

          {/* Sidebar Footer: Telemetry Card */}
          <div style={{
            marginTop: 'auto',
            padding: '0.85rem',
            background: 'rgba(15, 23, 42, 0.65)',
            border: '1px solid var(--border-subtle)',
            borderRadius: 'var(--radius-sm)',
            backdropFilter: 'blur(8px)'
          }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.4rem' }}>
              <span style={{ fontSize: '0.68rem', fontWeight: 700, color: 'var(--text-muted)', letterSpacing: '0.04em' }}>
                LOCAL RUNTIME
              </span>
              <span className="badge badge-success" style={{ fontSize: '0.62rem', padding: '0.1rem 0.4rem' }}>
                ISOLATED
              </span>
            </div>
            <div style={{ fontSize: '0.75rem', color: 'var(--text-secondary)', display: 'flex', flexDirection: 'column', gap: '0.2rem', fontFamily: 'var(--font-mono)' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                <span style={{ color: 'var(--text-muted)' }}>AST Indexed:</span>
                <span style={{ color: '#ffffff', fontWeight: 600 }}>276 Files</span>
              </div>
              <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                <span style={{ color: 'var(--text-muted)' }}>Active Model:</span>
                <span style={{ color: 'var(--accent-cyan)' }}>qwen2.5-coder</span>
              </div>
            </div>
          </div>
        </aside>

        {/* Workspace Main Display Pane */}
        <main style={{
          flex: 1,
          padding: '1.25rem',
          overflowY: 'auto',
          background: 'radial-gradient(ellipse 60% 40% at 50% 0%, rgba(99, 102, 241, 0.04), transparent)'
        }}>
          <TabErrorBoundary key={activeTab}>
            {activeTab === 'chat' && <ChatInterface models={systemHealth.models} />}
            {activeTab === 'codebase' && <CodebaseExplorer onCodebaseUpdated={() => fetchHealth()} />}
            {activeTab === 'bugs' && <BugHunter />}
            {activeTab === 'debugger' && <AIDebugger models={systemHealth.models} />}
            {activeTab === 'eval' && <EvaluationDashboard />}
            {activeTab === 'adaptive' && <AdaptiveEvaluationDashboard models={systemHealth.models} />}
            {activeTab === 'guardrails' && <GuardrailsConsole />}
            {activeTab === 'agent' && <AgentStudio />}
            {activeTab === 'liveflow' && <LiveFlowMonitor />}
          </TabErrorBoundary>
        </main>
      </div>
    </div>
  );
}
