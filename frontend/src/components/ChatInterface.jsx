import React, { useState, useEffect, useRef } from 'react';

export default function ChatInterface({ models = [], onTriggerTask }) {
  const defaultModels = ['qwen2.5-coder:1.5b', 'starcoder2:3b', 'codellama:latest', 'deepseek-coder:1.3b'];
  const availableModels = models.length > 0 ? models : defaultModels;

  const [selectedModel, setSelectedModel] = useState('qwen2.5-coder:1.5b');
  const [messages, setMessages] = useState([
    {
      role: 'assistant',
      content: 'Hello! I am DevPilot AI, your intelligent codebase assistant. Ask me questions about this repository, explore how features work, or ask me to edit and add tests to any file.',
      telemetry: null,
      sources: []
    }
  ]);
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);
  const [useRAG, setUseRAG] = useState(true);
  const [selectedCategory, setSelectedCategory] = useState('General');
  const [copiedIndex, setCopiedIndex] = useState(null);
  const [savingFile, setSavingFile] = useState(null);
  const [saveSuccess, setSaveSuccess] = useState(null);
  const abortControllerRef = useRef(null);

  // Sync selected model when models prop updates
  useEffect(() => {
    if (models.length > 0 && !models.includes(selectedModel)) {
      if (models.includes('qwen2.5-coder:1.5b')) {
        setSelectedModel('qwen2.5-coder:1.5b');
      } else {
        setSelectedModel(models[0]);
      }
    }
  }, [models]);

  const presets = [
    { label: 'Explain Auth Flow', query: 'Explain how authentication works in this repository.', cat: 'Explanation' },
    { label: 'Find Bug in UserService', query: 'Identify the null-handling bug in UserService.', cat: 'Bug Analysis' },
    { label: 'Where is DB Initialized?', query: 'Where is database initialization performed?', cat: 'Code Retrieval' },
    { label: 'Generate Unit Test', query: 'Generate a unit test for authenticate_user function.', cat: 'Code Generation' },
    { label: 'Dependency Chain', query: 'What modules are involved in user registration?', cat: 'Dependency Understanding' },
    { label: 'Edit test_user.py', query: 'I want to change in tests/test_user.py', cat: 'Code Generation' },
    { label: 'Refactor UserService', query: 'Suggest improvements and error handling for UserService.', cat: 'Explanation' }
  ];

  const handleCopy = (text, idx) => {
    navigator.clipboard.writeText(text);
    setCopiedIndex(idx);
    setTimeout(() => setCopiedIndex(null), 2000);
  };

  const handleApplyToFile = async (filePath, content) => {
    if (!filePath || !content) return;
    setSavingFile(filePath);
    try {
      const res = await fetch('/api/codebase/save-file', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ path: filePath, content: content })
      });
      const data = await res.json();
      if (res.ok && data.success) {
        setSaveSuccess(filePath);
        setTimeout(() => setSaveSuccess(null), 3500);
      } else {
        alert(`Failed to save: ${data.error || 'Unknown error'}`);
      }
    } catch (e) {
      alert(`Error saving file: ${e.message}`);
    } finally {
      setSavingFile(null);
    }
  };

  const handleStopGeneration = () => {
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
      abortControllerRef.current = null;
      setLoading(false);
    }
  };

  const handleSend = async (textToSend, categoryOverride) => {
    const queryText = textToSend || input;
    if (!queryText.trim() || loading) return;

    const queryCategory = categoryOverride || selectedCategory;
    const activeRepo = sessionStorage.getItem('devpilot_active_repo') || localStorage.getItem('devpilot_active_repo') || undefined;
    const userMsg = { role: 'user', content: queryText };
    const assistantPlaceholder = {
      role: 'assistant',
      content: '',
      streaming: true,
      telemetry: null,
      sources: []
    };

    setMessages((prev) => [...prev, userMsg, assistantPlaceholder]);
    if (!textToSend) setInput('');
    setLoading(true);

    const controller = new AbortController();
    abortControllerRef.current = controller;

    try {
      const endpoint = useRAG ? '/api/query-rag/stream' : '/api/chat/stream';
      const historySlice = messages.slice(-8).map(m => ({ role: m.role, content: m.content }));
      const payload = useRAG
        ? { query: queryText, model: selectedModel, top_k: 3, category: queryCategory, history: historySlice, repo_id: activeRepo }
        : { prompt: queryText, model: selectedModel, history: historySlice };

      const res = await fetch(endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
        signal: controller.signal
      });

      if (!res.ok) {
        throw new Error(`Server responded with status ${res.status}`);
      }

      const reader = res.body.getReader();
      const decoder = new TextDecoder('utf-8');
      let sseBuffer = '';

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;

        sseBuffer += decoder.decode(value, { stream: true });
        const events = sseBuffer.split('\n\n');
        sseBuffer = events.pop() || '';

        for (const rawEvent of events) {
          const line = rawEvent.trim();
          if (!line.startsWith('data:')) continue;
          const jsonStr = line.slice(5).trim();
          if (!jsonStr) continue;

          let evt;
          try {
            evt = JSON.parse(jsonStr);
          } catch {
            continue;
          }

          if (evt.type === 'meta') {
            setMessages((prev) => {
              const next = [...prev];
              const lastIdx = next.length - 1;
              if (lastIdx >= 0 && next[lastIdx].role === 'assistant') {
                next[lastIdx] = {
                  ...next[lastIdx],
                  sources: evt.chunks || [],
                  telemetry: {
                    ...(next[lastIdx].telemetry || {}),
                    model: evt.model || selectedModel,
                    breakdown: { retrieval_ms: evt.retrieval_ms || 0, llm_ms: 0 },
                    sourcegraph_status: evt.sourcegraph_status || null
                  }
                };
              }
              return next;
            });
          } else if (evt.type === 'token') {
            setMessages((prev) => {
              const next = [...prev];
              const lastIdx = next.length - 1;
              if (lastIdx >= 0 && next[lastIdx].role === 'assistant') {
                next[lastIdx] = {
                  ...next[lastIdx],
                  content: (next[lastIdx].content || '') + (evt.token || '')
                };
              }
              return next;
            });
          } else if (evt.type === 'done') {
            setMessages((prev) => {
              const next = [...prev];
              const lastIdx = next.length - 1;
              if (lastIdx >= 0 && next[lastIdx].role === 'assistant') {
                next[lastIdx] = {
                  ...next[lastIdx],
                  content: evt.response || next[lastIdx].content || 'No response generated.',
                  streaming: false,
                  target_file: evt.target_file || null,
                  suggested_file_content: evt.suggested_file_content || null,
                  can_apply: evt.can_apply || false,
                  awaiting_instruction: evt.awaiting_instruction || false,
                  telemetry: {
                    latency_ms: evt.latency_ms,
                    breakdown: evt.breakdown,
                    tokens: evt.tokens,
                    model: evt.model || selectedModel,
                    guardrail_triggered: evt.guardrail_triggered,
                    validation: evt.validation,
                    validation_status: evt.validation_status || 'valid',
                    repair_trigger: evt.repair_trigger || null,
                    semantic_relevance_passed: evt.semantic_relevance_passed !== false,
                    generation_attempts: evt.generation_attempts || 1,
                    evidence_links: evt.evidence_links || null,
                    sourcegraph_status: evt.sourcegraph_status || null,
                    status: evt.status
                  },
                  sources: evt.chunks || next[lastIdx].sources || []
                };
              }
              return next;
            });
          }
        }
      }
    } catch (err) {
      if (err.name === 'AbortError') {
        setMessages((prev) => {
          const next = [...prev];
          const lastIdx = next.length - 1;
          if (lastIdx >= 0 && next[lastIdx].role === 'assistant') {
            next[lastIdx] = {
              ...next[lastIdx],
              content: (next[lastIdx].content || '') + '\n\n*[Generation stopped by user]*',
              streaming: false,
              telemetry: { ...(next[lastIdx].telemetry || {}), status: 'stopped' }
            };
          }
          return next;
        });
      } else {
        setMessages((prev) => {
          const next = [...prev];
          const lastIdx = next.length - 1;
          if (lastIdx >= 0 && next[lastIdx].role === 'assistant') {
            next[lastIdx] = {
              role: 'assistant',
              content: `⚠️ API Error: Unable to complete request with DevPilot backend (${err.message}). Verify that Ollama and Flask are operational.`,
              streaming: false,
              telemetry: { status: 'error' }
            };
          }
          return next;
        });
      }
    } finally {
      abortControllerRef.current = null;
      setLoading(false);
    }
  };

  // Helper to render code blocks inside markdown text
  const renderMessageContent = (content, msgIdx) => {
    if (!content.includes('```')) {
      return <span style={{ whiteSpace: 'pre-wrap' }}>{content}</span>;
    }

    const parts = content.split(/(```[\s\S]*?```)/g);
    return parts.map((part, pIdx) => {
      if (part.startsWith('```') && part.endsWith('```')) {
        const firstLineEnd = part.indexOf('\n');
        const lang = firstLineEnd !== -1 ? part.substring(3, firstLineEnd).trim() : '';
        const code = firstLineEnd !== -1 ? part.substring(firstLineEnd + 1, part.length - 3) : part.substring(3, part.length - 3);
        const codeKey = `${msgIdx}-${pIdx}`;

        return (
          <div key={pIdx} style={{ margin: '0.85rem 0', borderRadius: 'var(--radius-sm)', overflow: 'hidden', border: '1px solid var(--border-subtle)', background: '#05070f' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '0.35rem 0.75rem', background: '#090d17', borderBottom: '1px solid var(--border-subtle)' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.35rem' }}>
                <span style={{ width: '8px', height: '8px', borderRadius: '50%', background: '#f43f5e', display: 'inline-block' }}></span>
                <span style={{ width: '8px', height: '8px', borderRadius: '50%', background: '#f59e0b', display: 'inline-block' }}></span>
                <span style={{ width: '8px', height: '8px', borderRadius: '50%', background: '#10b981', display: 'inline-block' }}></span>
                <span style={{ fontSize: '0.72rem', color: 'var(--accent-cyan)', fontWeight: 600, marginLeft: '0.45rem', fontFamily: 'var(--font-mono)' }}>
                  {lang || 'python'}
                </span>
              </div>
              <button
                onClick={() => handleCopy(code, codeKey)}
                style={{
                  background: 'transparent',
                  border: 'none',
                  color: copiedIndex === codeKey ? 'var(--accent-emerald)' : 'var(--text-muted)',
                  fontSize: '0.72rem',
                  cursor: 'pointer',
                  display: 'flex',
                  alignItems: 'center',
                  gap: '0.3rem',
                  fontFamily: 'var(--font-sans)',
                  fontWeight: 600
                }}
              >
                {copiedIndex === codeKey ? '✅ Copied!' : '📋 Copy Code'}
              </button>
            </div>
            <pre style={{ margin: 0, padding: '0.85rem 1rem', overflowX: 'auto', fontSize: '0.825rem', fontFamily: 'var(--font-mono)', lineHeight: 1.55, color: '#e2e8f0' }}>{code}</pre>
          </div>
        );
      }
      return <span key={pIdx} style={{ whiteSpace: 'pre-wrap' }}>{part}</span>;
    });
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%', gap: '1rem' }}>
      {/* Controls & Presets Bar */}
      <div className="card-pro" style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem', padding: '0.85rem 1.25rem' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.75rem' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '1rem', flexWrap: 'wrap' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
              <label style={{ fontSize: '0.8rem', color: 'var(--text-muted)', fontWeight: 600, textTransform: 'uppercase', letterSpacing: '0.04em' }}>Model:</label>
              <select 
                value={selectedModel} 
                onChange={(e) => setSelectedModel(e.target.value)}
                className="select-pro"
                style={{
                  padding: '0.35rem 0.75rem',
                  fontSize: '0.825rem',
                  fontFamily: 'var(--font-mono)',
                  fontWeight: 600
                }}
              >
                {availableModels.map((m) => (
                  <option key={m} value={m}>
                    {m === 'qwen2.5-coder:1.5b' ? '⚡ qwen2.5-coder:1.5b (Fast Local)' : m === 'starcoder2:3b' ? '🧠 starcoder2:3b (Adaptive)' : m}
                  </option>
                ))}
              </select>
            </div>

            <label style={{ display: 'flex', alignItems: 'center', gap: '0.45rem', fontSize: '0.825rem', cursor: 'pointer', color: 'var(--text-secondary)', userSelect: 'none' }}>
              <input 
                type="checkbox" 
                checked={useRAG} 
                onChange={(e) => setUseRAG(e.target.checked)} 
                style={{ accentColor: 'var(--primary)', cursor: 'pointer' }}
              />
              <span style={{ fontWeight: 600, color: useRAG ? '#ffffff' : 'var(--text-muted)' }}>Codebase RAG Context</span>
            </label>
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
            <span className="badge badge-success" style={{ fontSize: '0.72rem' }}>
              <span className="badge-dot badge-dot-success"></span>
              Dual Guardrail Active
            </span>
          </div>
        </div>

        {/* Quick Presets */}
        <div style={{ display: 'flex', gap: '0.4rem', overflowX: 'auto', paddingTop: '0.5rem', borderTop: '1px solid var(--border-subtle)', alignItems: 'center' }}>
          <span style={{ fontSize: '0.7rem', color: 'var(--text-muted)', fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.04em', whiteSpace: 'nowrap' }}>Presets:</span>
          {presets.map((p, idx) => (
            <button
              key={idx}
              onClick={() => handleSend(p.query, p.cat)}
              className="btn btn-secondary"
              style={{ fontSize: '0.72rem', padding: '0.25rem 0.6rem', whiteSpace: 'nowrap', borderRadius: 'var(--radius-full)' }}
            >
              {p.label}
            </button>
          ))}
        </div>
      </div>

      {/* Messages Stream */}
      <div style={{ flex: 1, overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: '1rem', paddingRight: '0.5rem' }}>
        {messages.map((msg, i) => (
          <div 
            key={i} 
            className="animate-fade-in"
            style={{
              display: 'flex',
              flexDirection: 'column',
              alignSelf: msg.role === 'user' ? 'flex-end' : 'flex-start',
              maxWidth: msg.role === 'user' ? '75%' : '90%'
            }}
          >
            <div style={{
              fontSize: '0.72rem',
              color: 'var(--text-muted)',
              marginBottom: '0.35rem',
              textAlign: msg.role === 'user' ? 'right' : 'left',
              fontWeight: 600,
              letterSpacing: '0.03em',
              textTransform: 'uppercase'
            }}>
              {msg.role === 'user' ? 'Developer' : 'DevPilot Intelligence'}
            </div>

            <div 
              style={{
                background: msg.role === 'user' 
                  ? 'linear-gradient(135deg, rgba(99, 102, 241, 0.25) 0%, rgba(6, 182, 212, 0.12) 100%)' 
                  : 'var(--bg-card)',
                border: msg.role === 'user' ? '1px solid rgba(99, 102, 241, 0.4)' : '1px solid var(--border-subtle)',
                borderRadius: msg.role === 'user' ? 'var(--radius-md) var(--radius-md) 2px var(--radius-md)' : 'var(--radius-md) var(--radius-md) var(--radius-md) 2px',
                padding: '1rem 1.25rem',
                color: 'var(--text-primary)',
                fontSize: '0.88rem',
                lineHeight: 1.6,
                boxShadow: var_shadow => msg.role === 'user' ? '0 4px 15px rgba(99, 102, 241, 0.1)' : 'var(--shadow-md)'
              }}
            >
              {renderMessageContent(msg.content, i)}

              {/* Apply Changes to File Action Button */}
              {msg.target_file && !msg.awaiting_instruction && (msg.can_apply || msg.suggested_file_content) && (
                <div style={{ marginTop: '0.85rem', paddingTop: '0.65rem', borderTop: '1px solid var(--border-subtle)', display: 'flex', alignItems: 'center', gap: '0.75rem', flexWrap: 'wrap' }}>
                  <button
                    onClick={() => {
                      let codeToSave = msg.suggested_file_content;
                      if (!codeToSave) {
                        const m = msg.content.match(/```(?:python|py)?\s*([\s\S]*?)```/);
                        if (m) codeToSave = m[1].trim();
                      }
                      if (codeToSave) {
                        handleApplyToFile(msg.target_file, codeToSave);
                      } else {
                        alert('No code block found to apply.');
                      }
                    }}
                    disabled={savingFile === msg.target_file}
                    className="btn btn-primary"
                    style={{ fontSize: '0.8rem', padding: '0.4rem 0.85rem', display: 'flex', alignItems: 'center', gap: '0.4rem' }}
                  >
                    {savingFile === msg.target_file 
                      ? '⏳ Saving to Disk...' 
                      : saveSuccess === msg.target_file 
                      ? `✅ Applied to ${msg.target_file}!` 
                      : `💾 Apply Changes to ${msg.target_file}`}
                  </button>
                  {saveSuccess === msg.target_file && (
                    <span style={{ fontSize: '0.75rem', color: 'var(--accent-emerald)', fontWeight: 700 }}>
                      ✅ Successfully updated {msg.target_file} on disk!
                    </span>
                  )}
                </div>
              )}

              {/* Status and Performance Badges */}
              {msg.telemetry && (
                <div style={{ marginTop: '0.85rem', paddingTop: '0.6rem', borderTop: '1px solid var(--border-subtle)', display: 'flex', flexWrap: 'wrap', gap: '0.45rem', alignItems: 'center' }}>
                  {msg.telemetry.guardrail_triggered ? (
                    <span className="badge badge-danger">
                      ⚠️ Warning: {msg.telemetry.guardrail_triggered}
                    </span>
                  ) : (
                    <span className="badge badge-success">
                      ✅ Output Verified
                    </span>
                  )}

                  {msg.telemetry.latency_ms && (
                    <span className="badge badge-info">
                      ⚡ Response Time: {(msg.telemetry.latency_ms / 1000).toFixed(2)}s
                    </span>
                  )}

                  {msg.telemetry.tokens && (
                    <span className="badge badge-secondary">
                      🔢 Tokens: {msg.telemetry.tokens.total || (msg.telemetry.tokens.input + msg.telemetry.tokens.output)}
                    </span>
                  )}

                  {msg.telemetry.evidence_links && (
                    <span className={`badge ${msg.telemetry.evidence_links.has_unsupported_claims ? 'badge-warning' : 'badge-success'}`}>
                      🎯 Evidence Grounded: {Math.round(msg.telemetry.evidence_links.groundedness_score * 100)}%
                    </span>
                  )}

                  {msg.telemetry.sourcegraph_status && (
                    <span className="badge badge-info" style={{ opacity: 0.85 }}>
                      🌐 Sourcegraph: {msg.telemetry.sourcegraph_status}
                    </span>
                  )}
                </div>
              )}

              {/* Referenced Files Dropdown */}
              {msg.sources && msg.sources.length > 0 && (
                <details style={{ marginTop: '0.75rem', background: 'rgba(0,0,0,0.3)', borderRadius: 'var(--radius-sm)', padding: '0.5rem' }}>
                  <summary style={{ fontSize: '0.8rem', color: 'var(--accent-cyan)', cursor: 'pointer', fontWeight: 600 }}>
                    📚 Referenced Code Files ({msg.sources.length} files)
                  </summary>
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '0.5rem', marginTop: '0.5rem' }}>
                    {msg.sources.map((src, sIdx) => (
                      <div key={sIdx} className="code-block" style={{ fontSize: '0.75rem', padding: '0.6rem' }}>
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', color: 'var(--accent-cyan)', marginBottom: '0.3rem', fontWeight: 600 }}>
                          <span>
                            📄 {src.file} ({src.lines})
                            {src.symbol && <span style={{ color: 'var(--text-muted)', marginLeft: '0.4rem' }}>• {src.symbol}</span>}
                          </span>
                          <div style={{ display: 'flex', alignItems: 'center', gap: '0.4rem' }}>
                            <span className="badge badge-secondary" style={{ fontSize: '0.65rem' }}>
                              {src.source_type === 'sourcegraph' ? '🌐 Sourcegraph' : '📁 Local AST'}
                            </span>
                            <span>{Math.round((src.similarity || 1) * 100)}%</span>
                          </div>
                        </div>
                        {src.source_url && (
                          <div style={{ marginBottom: '0.3rem', fontSize: '0.7rem' }}>
                            <a href={src.source_url} target="_blank" rel="noreferrer" style={{ color: 'var(--accent-cyan)', textDecoration: 'underline' }}>
                              🔗 View source on Sourcegraph
                            </a>
                          </div>
                        )}
                        <pre style={{ margin: 0, overflowX: 'auto' }}>{src.content}</pre>
                      </div>
                    ))}
                  </div>
                </details>
              )}
            </div>
          </div>
        ))}

        {loading && (
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.6rem', color: 'var(--text-muted)', fontSize: '0.85rem' }}>
            <span className="badge badge-info">Generating...</span>
            <span>Reviewing codebase and generating response with {selectedModel}...</span>
          </div>
        )}
      </div>

      {/* Modern Floating Input Bar */}
      <div style={{
        background: 'rgba(12, 16, 24, 0.85)',
        border: '1px solid var(--border-subtle)',
        borderRadius: 'var(--radius-md)',
        padding: '0.5rem 0.75rem',
        display: 'flex',
        alignItems: 'center',
        gap: '0.65rem',
        boxShadow: 'var(--shadow-lg)',
        backdropFilter: 'blur(16px)'
      }}>
        {/* Category Pill */}
        <select
          value={selectedCategory}
          onChange={(e) => setSelectedCategory(e.target.value)}
          style={{
            background: 'rgba(255, 255, 255, 0.05)',
            border: '1px solid var(--border-subtle)',
            borderRadius: 'var(--radius-sm)',
            padding: '0.45rem 0.65rem',
            color: 'var(--accent-cyan)',
            fontSize: '0.75rem',
            fontFamily: 'var(--font-mono)',
            fontWeight: 600,
            cursor: 'pointer',
            outline: 'none'
          }}
        >
          <option value="General">Category: General</option>
          <option value="Explanation">Category: Explanation</option>
          <option value="Bug Analysis">Category: Bug Analysis</option>
          <option value="Code Generation">Category: Generation</option>
          <option value="Code Retrieval">Category: Retrieval</option>
          <option value="Dependency Understanding">Category: Dependencies</option>
        </select>

        <input 
          type="text" 
          placeholder="Ask anything about the codebase (e.g. 'Explain how authentication works in this repository')..."
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => e.key === 'Enter' && handleSend()}
          style={{
            flex: 1,
            background: 'transparent',
            border: 'none',
            color: 'var(--text-primary)',
            fontSize: '0.88rem',
            fontFamily: 'var(--font-sans)',
            outline: 'none',
            padding: '0.35rem 0.5rem'
          }}
        />

        <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
          <span style={{ fontSize: '0.68rem', fontFamily: 'var(--font-mono)', color: 'var(--text-dim)', padding: '0.15rem 0.4rem', border: '1px solid var(--border-subtle)', borderRadius: '4px' }}>
            ↵ Enter
          </span>
          {loading ? (
            <button
              onClick={handleStopGeneration}
              className="btn"
              style={{
                padding: '0.45rem 0.95rem',
                fontSize: '0.825rem',
                display: 'flex',
                alignItems: 'center',
                gap: '0.4rem',
                background: 'rgba(244, 63, 94, 0.16)',
                border: '1px solid rgba(244, 63, 94, 0.45)',
                color: '#fb7185'
              }}
            >
              <span>⏹ Stop</span>
            </button>
          ) : (
            <button
              onClick={() => handleSend()}
              disabled={!input.trim()}
              className="btn btn-primary"
              style={{
                padding: '0.45rem 0.95rem',
                fontSize: '0.825rem',
                display: 'flex',
                alignItems: 'center',
                gap: '0.4rem'
              }}
            >
              <span>Send</span>
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                <line x1="22" y1="2" x2="11" y2="13" />
                <polygon points="22 2 15 22 11 13 2 9 22 2" />
              </svg>
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
