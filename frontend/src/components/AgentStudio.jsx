import React, { useState, useEffect } from 'react';

export default function AgentStudio() {
  const DEFAULT_SAMPLE_TASK = 'Fix the null-handling bug in UserService.get_user_profile';

  // Input State
  const [selectedRepo, setSelectedRepo] = useState(() => {
    return sessionStorage.getItem('devpilot_active_repo') || localStorage.getItem('devpilot_active_repo') || 'sample_project';
  });
  const [taskInput, setTaskInput] = useState(() => {
    const initialRepo = sessionStorage.getItem('devpilot_active_repo') || localStorage.getItem('devpilot_active_repo') || 'sample_project';
    return initialRepo === 'sample_project' ? DEFAULT_SAMPLE_TASK : '';
  });
  const [selectedModel, setSelectedModel] = useState('qwen2.5-coder:1.5b');
  const [activeTab, setActiveTab] = useState('plan'); // 'plan', 'diff', 'qa', 'repair', 'report'

  // Task & Workflow State
  const [currentTaskId, setCurrentTaskId] = useState(null);
  const [taskData, setTaskData] = useState(null);
  const [verificationData, setVerificationData] = useState(null);
  const [taskList, setTaskList] = useState([]);
  const [repositories, setRepositories] = useState([]);
  const [selectedFileIndex, setSelectedFileIndex] = useState(0);
  const [loading, setLoading] = useState(false);
  const [actionMessage, setActionMessage] = useState(null);
  const [actionError, setActionError] = useState(null);

  // Quick Preset Tasks
  const presets = [
    { label: '🐛 Fix Null Bug (UserService)', query: 'Fix the null-handling bug in UserService.get_user_profile', repo: 'sample_project' },
    { label: '🛡️ Auth Password Length (AuthService)', query: 'Add password length validation before hashing in AuthService', repo: 'sample_project' },
    { label: '🧪 Add Unit Test (test_user)', query: 'Add unit test for UserService null case in tests/test_user.py', repo: 'sample_project' },
    { label: '📦 Refactor Order Model (Order)', query: 'Refactor calculate_total in Order model to handle empty items list', repo: 'sample_project' },
    { label: '🏢 Enterprise Client Check (Secondary)', query: 'Update CustomerProfile enterprise tier check in secondary_project', repo: 'secondary_project' }
  ];

  // Fetch list of past tasks and registered repositories on mount
  useEffect(() => {
    fetchTasks();
    fetchRepositories();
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
          if (target !== 'sample_project' && taskInput === DEFAULT_SAMPLE_TASK) {
            setTaskInput('');
          }
          sessionStorage.setItem('devpilot_active_repo', target);
          localStorage.setItem('devpilot_active_repo', target);
        }
      }
    } catch (e) {
      console.warn('Could not fetch repositories:', e);
    }
  };

  const fetchTasks = async () => {
    try {
      const res = await fetch('/api/agent/tasks');
      if (res.ok) {
        const data = await res.json();
        setTaskList(data.tasks || []);
      }
    } catch (e) {
      console.warn('Could not fetch task list:', e);
    }
  };

  const fetchVerification = async (taskId) => {
    if (!taskId) {
      setVerificationData(null);
      return;
    }
    try {
      const res = await fetch(`/api/agent/tasks/${taskId}/completion-verification`);
      if (res.ok) {
        const data = await res.json();
        setVerificationData(data);
      } else {
        setVerificationData(null);
      }
    } catch (e) {
      console.warn('Could not fetch completion verification:', e);
    }
  };

  useEffect(() => {
    if (currentTaskId && taskData) {
      fetchVerification(currentTaskId);
    } else {
      setVerificationData(null);
    }
  }, [currentTaskId, taskData?.state, taskData?.version, taskData?.applied_to_workspace]);

  const loadTask = async (taskId) => {
    setLoading(true);
    setActionMessage(null);
    setActionError(null);
    try {
      const res = await fetch(`/api/agent/tasks/${taskId}`);
      if (res.ok) {
        const data = await res.json();
        setTaskData(data);
        setCurrentTaskId(taskId);
        if (data.task_prompt) setTaskInput(data.task_prompt);
        if (data.repo_id) setSelectedRepo(data.repo_id);
        fetchVerification(taskId);
      }
    } catch (e) {
      setActionError(`Failed to load task ${taskId}: ${e.message}`);
    } finally {
      setLoading(false);
    }
  };

  // Step 1: Decompose & Generate Plan
  const handleStartPlanning = async () => {
    if (!taskInput.trim()) return;
    setLoading(true);
    setActionMessage(null);
    setActionError(null);

    try {
      const res = await fetch('/api/agent/tasks', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          task_prompt: taskInput,
          repo_id: selectedRepo,
          model: selectedModel
        })
      });
      const data = await res.json();
      if (!res.ok || !data.success) {
        throw new Error(data.error || 'Failed to create and plan task.');
      }
      setTaskData(data.task);
      setCurrentTaskId(data.task.task_id);
      setActiveTab('plan');
      setActionMessage(`Task plan generated successfully. Status: ${data.task.state}`);
      fetchTasks();
    } catch (e) {
      setActionError(`Planning failed: ${e.message}`);
    } finally {
      setLoading(false);
    }
  };

  // Step 2: Synthesize Patch
  const handleSynthesizePatch = async () => {
    if (!currentTaskId) return;
    setLoading(true);
    setActionMessage(null);
    setActionError(null);

    try {
      const res = await fetch(`/api/agent/tasks/${currentTaskId}/synthesize-patch`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ model_name: selectedModel })
      });
      const data = await res.json();
      if (!res.ok || !data.success) {
        throw new Error(data.error || 'Patch synthesis failed.');
      }
      setTaskData(data.task);
      setActiveTab('diff');
      setActionMessage('Code modification synthesized with unified diff and AST validation.');
    } catch (e) {
      setActionError(`Patch synthesis error: ${e.message}`);
    } finally {
      setLoading(false);
    }
  };

  // Step 3: Human Approval
  const handleApproveTask = async () => {
    if (!currentTaskId) return;
    setLoading(true);
    setActionMessage(null);
    setActionError(null);

    const isMulti = taskData?.file_patches && taskData.file_patches.length > 0;
    const endpoint = isMulti
      ? `/api/agent/tasks/${currentTaskId}/approve-multi`
      : `/api/agent/tasks/${currentTaskId}/approve`;

    try {
      const res = await fetch(endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ user: 'developer_human_in_loop' })
      });
      const data = await res.json();
      if (!res.ok || !data.success) {
        throw new Error(data.error || 'Approval failed.');
      }
      setTaskData(data.task);
      setActionMessage('🛡️ Human Authorization Granted. Changes approved for sandboxed execution.');
    } catch (e) {
      setActionError(`Approval error: ${e.message}`);
    } finally {
      setLoading(false);
    }
  };

  // Step 3b: Revoke Human Approval
  const handleRevokeApproval = async () => {
    if (!currentTaskId) return;
    const reason = window.prompt('Enter reason for revoking approval (optional):', 'Revoked by human reviewer in UI');
    if (reason === null) return;
    setLoading(true);
    setActionMessage(null);
    setActionError(null);

    try {
      const res = await fetch(`/api/agent/tasks/${currentTaskId}/revoke-approval`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          user: 'developer_human_in_loop',
          reason: reason || 'Revoked by human reviewer'
        })
      });
      const data = await res.json();
      if (!res.ok || !data.success) {
        throw new Error(data.error || 'Approval revocation failed.');
      }
      setTaskData(data.task);
      fetchVerification(currentTaskId);
      setActionMessage('🚫 Human Approval Revoked. Execution and repository writes are blocked until re-approved.');
      fetchTasks();
    } catch (e) {
      setActionError(`Revocation error: ${e.message}`);
    } finally {
      setLoading(false);
    }
  };

  // Step 4: Execute Sandbox & Test
  const handleExecuteSandbox = async () => {
    if (!currentTaskId) return;
    setLoading(true);
    setActionMessage(null);
    setActionError(null);

    const isMulti = taskData?.file_patches && taskData.file_patches.length > 0;
    const endpoint = isMulti
      ? `/api/agent/tasks/${currentTaskId}/execute-multi-sandbox`
      : `/api/agent/tasks/${currentTaskId}/execute-sandbox`;

    try {
      const res = await fetch(endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' }
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.error || 'Sandbox execution request failed.');
      }
      if (data.task) {
        setTaskData(data.task);
        fetchVerification(currentTaskId);
        if (data.task?.state === 'SANDBOX_VALIDATED' || data.success) {
          setActiveTab('qa');
          setActionMessage(`🧪 Sandbox Validated (QA: ${data.qa_status}). Real repository has NOT been modified yet — apply explicitly when ready.`);
        } else if (data.task?.state === 'REPAIR_REVIEW' || data.task?.repair_proposal) {
          setActiveTab('repair');
          setActionMessage(`⚠️ Sandbox QA tests did not pass (QA: ${data.qa_status}). An automated self-correction repair proposal has been generated for review.`);
        } else {
          setActiveTab('qa');
          setActionMessage(`Sandbox QA completed with status: ${data.qa_status} (State: ${data.task?.state})`);
        }
      } else {
        throw new Error(data.error || 'Sandbox execution failed.');
      }
      fetchTasks();
    } catch (e) {
      setActionError(`Sandbox execution error: ${e.message}`);
    } finally {
      setLoading(false);
    }
  };

  // Step 5: Apply to Real Repository
  const handleApplyToReal = async () => {
    if (!currentTaskId) return;
    if (!window.confirm('Are you sure you want to apply this approved modification to the active repository? Pre-modification snapshot(s) will be stored.')) {
      return;
    }

    setLoading(true);
    setActionMessage(null);
    setActionError(null);

    const isMulti = taskData?.file_patches && taskData.file_patches.length > 0;
    const endpoint = isMulti
      ? `/api/agent/tasks/${currentTaskId}/apply-multi-real`
      : `/api/agent/tasks/${currentTaskId}/apply-real`;

    try {
      const res = await fetch(endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' }
      });
      const data = await res.json();
      if (!res.ok || !data.success) {
        throw new Error(data.error || 'Failed to apply patch to repository.');
      }
      setTaskData(data.task);
      setActiveTab('report');
      setActionMessage('✅ Approved patch written to repository. Snapshot stored for 1-click rollback.');
    } catch (e) {
      setActionError(`Write error: ${e.message}`);
    } finally {
      setLoading(false);
    }
  };

  // Step 6: 1-Click Rollback
  const handleRollback = async () => {
    if (!currentTaskId) return;
    if (!window.confirm('Roll back to the pre-modification snapshot? This will restore the file(s) byte-for-byte.')) {
      return;
    }

    setLoading(true);
    setActionMessage(null);
    setActionError(null);

    const isMulti = taskData?.file_patches && taskData.file_patches.length > 0;
    const endpoint = isMulti
      ? `/api/agent/tasks/${currentTaskId}/rollback-multi`
      : `/api/agent/tasks/${currentTaskId}/rollback`;

    try {
      const res = await fetch(endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' }
      });
      const data = await res.json();
      if (!res.ok || !data.success) {
        throw new Error(data.error || 'Rollback failed.');
      }
      setTaskData(data.task);
      setActionMessage('⏪ Successfully rolled back repository file(s) to original snapshot.');
    } catch (e) {
      setActionError(`Rollback error: ${e.message}`);
    } finally {
      setLoading(false);
    }
  };

  // Repair Approval Handler (Phase 4.2)
  const handleApproveRepair = async () => {
    if (!currentTaskId) return;
    setLoading(true);
    setActionMessage(null);
    setActionError(null);

    try {
      const res = await fetch(`/api/agent/tasks/${currentTaskId}/approve-repair`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ user: 'developer_repair_review' })
      });
      const data = await res.json();
      if (!res.ok || !data.success) {
        throw new Error(data.error || 'Repair approval failed.');
      }
      setTaskData(data.task);
      setActionMessage('🛡️ Repair Proposal Approved. Bound to repair fingerprint; ready for sandboxed re-testing and regression check.');
      fetchTasks();
    } catch (e) {
      setActionError(`Repair approval error: ${e.message}`);
    } finally {
      setLoading(false);
    }
  };

  // Repair Sandbox Execution Handler (Phase 4.2)
  const handleExecuteRepairSandbox = async () => {
    if (!currentTaskId) return;
    setLoading(true);
    setActionMessage(null);
    setActionError(null);

    try {
      const res = await fetch(`/api/agent/tasks/${currentTaskId}/execute-repair-sandbox`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' }
      });
      const data = await res.json();
      if (!res.ok || !data.success) {
        throw new Error(data.error || 'Repair sandbox execution failed.');
      }
      setTaskData(data.task);
      setActiveTab('repair');
      fetchVerification(currentTaskId);
      if (data.task?.state === 'SANDBOX_VALIDATED') {
        setActionMessage('🧪 Repair Validated in Sandbox! Targeted QA and full regression passed in isolated workspace. Apply to real repository to complete.');
      } else if (data.task?.state === 'COMPLETED') {
        setActionMessage('✅ Verified Repair Applied & Completed! Independent verification passed.');
      } else {
        setActionMessage(`Repair sandbox execution completed with status: ${data.qa_report?.status} (State: ${data.task?.state})`);
      }
      fetchTasks();
    } catch (e) {
      setActionError(`Repair execution error: ${e.message}`);
    } finally {
      setLoading(false);
    }
  };

  // 1-Click Sandbox Preview Pipeline (Never writes to real repository)
  const handleRunFullSandbox = async () => {
    if (!taskInput.trim()) return;
    if (!window.confirm('Run a Sandbox Preview? This will plan, synthesize a patch, grant your explicit human approval for sandbox testing, and run tests in an isolated copy. The real repository will NOT be modified.')) {
      return;
    }
    setLoading(true);
    setActionMessage(null);
    setActionError(null);

    try {
      // 1. Plan
      const planRes = await fetch('/api/agent/tasks', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ task_prompt: taskInput, repo_id: selectedRepo, model: selectedModel })
      });
      const planData = await planRes.json();
      if (!planData.success) throw new Error(planData.error || 'Plan creation failed.');
      const tId = planData.task.task_id;

      // 2. Synthesize Patch
      const patchRes = await fetch(`/api/agent/tasks/${tId}/synthesize-patch`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ model_name: selectedModel })
      });
      const patchData = await patchRes.json();
      if (!patchData.success) throw new Error(patchData.error || 'Patch synthesis failed.');

      // 3. Explicit human-confirmed sandbox approval (not real repo apply)
      const appRes = await fetch(`/api/agent/tasks/${tId}/approve`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ user: 'developer_human_in_loop' })
      });
      const appData = await appRes.json();
      if (!appData.success) throw new Error(appData.error || 'Sandbox approval failed.');

      // 4. Execute Sandbox (isolated workspace copy only)
      const execRes = await fetch(`/api/agent/tasks/${tId}/execute-sandbox`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' }
      });
      const execData = await execRes.json();
      if (!execData.success) throw new Error(execData.error || 'Sandbox test execution failed.');

      setTaskData(execData.task);
      setCurrentTaskId(tId);
      setActiveTab('qa');
      fetchVerification(tId);
      setActionMessage(`🧪 Sandbox Preview Completed (${execData.task?.state}). QA Status: ${execData.qa_status}. Real repository untouched.`);
      fetchTasks();
    } catch (e) {
      setActionError(`Sandbox preview pipeline failed: ${e.message}`);
    } finally {
      setLoading(false);
    }
  };

  const getRiskBadge = (level) => {
    const l = (level || 'LOW').toUpperCase();
    if (l === 'HIGH') return <span className="badge badge-danger">🛡️ HIGH RISK</span>;
    if (l === 'MEDIUM') return <span className="badge badge-warning">⚡ MEDIUM RISK</span>;
    return <span className="badge badge-success">🌱 LOW RISK</span>;
  };

  const getStateBadge = (state, task) => {
    const s = state || 'CREATED';
    const t = task || taskData;
    const verified = verificationData && t && verificationData.task_id === t.task_id ? verificationData : null;

    if (s === 'COMPLETED') {
      if (verified && !verified.completed_verified) {
        return <span className="badge badge-warning" style={{ background: 'rgba(245, 158, 11, 0.25)', border: '1px solid #f59e0b', color: '#fbbf24' }}>⚠️ NOT VERIFIABLE ({verified.outcome_type || 'INCOMPLETE'})</span>;
      }
      if (t?.verified_repair) {
        return <span className="badge badge-success" style={{ background: 'linear-gradient(135deg, #10b981 0%, #059669 100%)', boxShadow: '0 0 10px rgba(16,185,129,0.3)' }}>✅ VERIFIED ENGINEERING SUCCESS (REPAIR)</span>;
      }
      return <span className="badge badge-success">✅ ENGINEERING SUCCESS (VERIFIED)</span>;
    }
    if (s === 'SANDBOX_VALIDATED') {
      return <span className="badge badge-info" style={{ background: 'rgba(14, 165, 233, 0.2)', border: '1px solid #38bdf8', color: '#7dd3fc' }}>🧪 SANDBOX VALIDATED (NOT APPLIED)</span>;
    }
    if (s === 'REPOSITORY_PATCH_APPLIED') {
      return <span className="badge badge-primary" style={{ background: 'rgba(99, 102, 241, 0.25)', border: '1px solid #818cf8', color: '#c7d2fe' }}>📦 REPOSITORY PATCH APPLIED</span>;
    }
    if (s === 'REPAIR_REVIEW') return <span className="badge badge-warning" style={{ background: 'rgba(245, 158, 11, 0.25)', border: '1px solid #f59e0b', color: '#fbbf24' }}>🔧 PROPOSED REPAIR (PENDING APPROVAL)</span>;
    if (s === 'AWAITING_APPROVAL') {
      const latestApp = t?.approvals && t.approvals.length > 0 ? t.approvals[t.approvals.length - 1] : null;
      if (latestApp?.revoked) {
        return <span className="badge badge-danger">🚫 APPROVAL REVOKED</span>;
      }
      return <span className="badge badge-warning">⏳ AWAITING APPROVAL</span>;
    }
    if (s === 'APPROVED') return <span className="badge badge-primary">🛡️ APPROVED</span>;
    if (s === 'NEEDS_CLARIFICATION') return <span className="badge badge-warning" style={{ background: 'rgba(234, 179, 8, 0.2)', border: '1px solid #eab308', color: '#fde047' }}>❓ NEEDS CLARIFICATION</span>;
    if (s === 'BLOCKED' || s === 'REJECTED') return <span className="badge badge-danger" style={{ background: 'rgba(244, 63, 94, 0.2)', border: '1px solid #f43f5e', color: '#fda4af' }}>🛑 SAFE TERMINATION ({s})</span>;
    if (s === 'FAILED') return <span className="badge badge-danger">❌ ENGINEERING FAILURE</span>;
    if (s === 'ROLLED_BACK') return <span className="badge badge-secondary">⏪ ROLLED BACK</span>;
    if (s === 'EXECUTING' || s === 'TESTING' || s === 'PLANNING') return <span className="badge badge-info">🔄 {s}</span>;
    if (s === 'PASSED') return <span className="badge badge-success">✅ PASSED</span>;
    if (s === 'UNVERIFIED' || s === 'NO_TESTS_CONFIGURED') return <span className="badge badge-warning">⚠️ {s}</span>;
    return <span className="badge badge-secondary">{s}</span>;
  };

  const plan = taskData?.plan;
  const latestApproval = taskData?.approvals && taskData.approvals.length > 0
    ? taskData.approvals[taskData.approvals.length - 1]
    : null;
  const isApprovalRevoked = Boolean(latestApproval && latestApproval.revoked === true);
  const hasActiveApproval = Boolean(
    latestApproval &&
    latestApproval.status === 'APPROVED' &&
    latestApproval.revoked === false &&
    !latestApproval.superseded
  );
  const isApproved = hasActiveApproval && ['APPROVED', 'SANDBOX_VALIDATED', 'EXECUTING', 'TESTING', 'REPOSITORY_PATCH_APPLIED', 'COMPLETED'].includes(taskData?.state);
  const isApprovalInvalidated = !isApproved && !isApprovalRevoked && taskData?.approvals && taskData.approvals.length > 0 && taskData?.state === 'AWAITING_APPROVAL';
  const qaResults = taskData?.qa_results;

  const activePatch = (taskData?.file_patches && taskData.file_patches[selectedFileIndex]) || null;
  const displayTargetFile = activePatch ? activePatch.file_path : taskData?.target_file;
  const displayDiff = activePatch ? activePatch.diff : taskData?.diff;
  const displaySha = activePatch ? activePatch.original_sha256 : taskData?.original_file_sha256;
  const displayAstValid = activePatch ? activePatch.ast_valid : taskData?.ast_valid;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '1.5rem', overflowY: 'auto', paddingBottom: '3rem' }}>
      {/* Top Banner & State Machine Flow */}
      <div className="card" style={{ background: 'linear-gradient(180deg, rgba(30, 41, 59, 0.7) 0%, rgba(15, 23, 42, 0.8) 100%)', border: '1px solid rgba(99, 102, 241, 0.3)' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '1rem', marginBottom: '1rem' }}>
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '0.65rem' }}>
              <h2 style={{ fontSize: '1.25rem', fontWeight: 800, color: 'var(--text-primary)', margin: 0 }}>
                🤖 Autonomous Software Engineering Agent
              </h2>
              <span className="badge badge-primary">Phase 4 Active</span>
            </div>
            <p style={{ fontSize: '0.8rem', color: 'var(--text-secondary)', marginTop: '0.25rem', margin: 0 }}>
              End-to-end task decomposition, evidence-backed planning, unified diff review, sandboxed QA verification, and 1-click rollback.
            </p>
          </div>

          {/* Past Tasks Selector */}
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
            <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>Task History:</span>
            <select
              value={currentTaskId || ''}
              onChange={(e) => e.target.value && loadTask(e.target.value)}
              className="btn btn-secondary"
              style={{ fontSize: '0.75rem', padding: '0.35rem 0.65rem', minWidth: '160px' }}
            >
              <option value="">Select past task...</option>
              {taskList.map((t) => (
                <option key={t.task_id} value={t.task_id}>
                  {t.task_id.substring(0, 16)}... [{t.state}]
                </option>
              ))}
            </select>
          </div>
        </div>

        {/* State Machine Stepper */}
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', flexWrap: 'wrap', padding: '0.5rem 0.75rem', background: 'rgba(0, 0, 0, 0.25)', borderRadius: 'var(--radius-sm)', border: '1px solid var(--border-subtle)' }}>
          {['CREATED', 'PLANNING', 'AWAITING_APPROVAL', 'APPROVED', 'SANDBOX_VALIDATED', 'REPOSITORY_PATCH_APPLIED', 'COMPLETED'].map((st, idx, arr) => {
            const isCurrent = taskData?.state === st;
            const currentIdx = arr.indexOf(taskData?.state);
            const isPast = currentIdx > idx;
            return (
              <React.Fragment key={st}>
                <div style={{
                  fontSize: '0.7rem',
                  fontWeight: 700,
                  fontFamily: 'var(--font-mono)',
                  padding: '0.2rem 0.5rem',
                  borderRadius: '4px',
                  background: isCurrent ? (st === 'SANDBOX_VALIDATED' ? '#0284c7' : 'var(--primary)') : (isPast ? 'rgba(16, 185, 129, 0.2)' : 'rgba(255, 255, 255, 0.05)'),
                  color: isCurrent ? '#ffffff' : (isPast ? '#34d399' : 'var(--text-muted)'),
                  border: isCurrent ? '1px solid #818cf8' : '1px solid transparent'
                }}>
                  {st}
                </div>
                {idx < arr.length - 1 && <span style={{ color: 'var(--text-muted)', fontSize: '0.7rem' }}>→</span>}
              </React.Fragment>
            );
          })}
          {taskData?.state && !['CREATED', 'PLANNING', 'AWAITING_APPROVAL', 'APPROVED', 'SANDBOX_VALIDATED', 'REPOSITORY_PATCH_APPLIED', 'COMPLETED'].includes(taskData.state) && (
            <div style={{ marginLeft: 'auto' }}>
              {getStateBadge(taskData.state, taskData)}
            </div>
          )}
        </div>
      </div>

      {/* Task Submission & Configuration Card */}
      <div className="card">
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '1rem', marginBottom: '1rem' }}>
          <div>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.35rem' }}>
              <label style={{ fontSize: '0.75rem', color: 'var(--text-secondary)', fontWeight: 600 }}>
                Target Repository
              </label>
              <button
                type="button"
                onClick={fetchRepositories}
                title="Refresh Repositories"
                style={{
                  background: 'none',
                  border: 'none',
                  color: 'var(--primary)',
                  cursor: 'pointer',
                  fontSize: '0.7rem',
                  padding: 0
                }}
              >
                🔄 Refresh
              </button>
            </div>
            <select
              value={selectedRepo}
              onFocus={fetchRepositories}
              onChange={(e) => {
                const r = e.target.value;
                setSelectedRepo(r);
                sessionStorage.setItem('devpilot_active_repo', r);
                localStorage.setItem('devpilot_active_repo', r);
              }}
              className="btn btn-secondary"
              style={{ width: '100%', fontSize: '0.8rem', padding: '0.5rem' }}
            >
              {repositories.length > 0 ? (
                repositories.map((r, rIdx) => (
                  <option key={r.repo_id || rIdx} value={r.repo_id}>
                    📁 {r.repo_id} {r.total_files ? `(${r.total_files} files)` : ''}
                  </option>
                ))
              ) : (
                <>
                  <option value="sample_project">📁 sample_project (Primary Auth/User Service)</option>
                  <option value="secondary_project">📁 secondary_project (Enterprise Multi-Repo)</option>
                </>
              )}
            </select>
          </div>

          <div>
            <label style={{ display: 'block', fontSize: '0.75rem', color: 'var(--text-secondary)', marginBottom: '0.35rem', fontWeight: 600 }}>
              Autonomous Code Model (Ollama)
            </label>
            <select
              value={selectedModel}
              onChange={(e) => setSelectedModel(e.target.value)}
              className="btn btn-secondary"
              style={{ width: '100%', fontSize: '0.8rem', padding: '0.5rem' }}
            >
              <option value="qwen2.5-coder:1.5b">qwen2.5-coder:1.5b (Fast Local)</option>
              <option value="deepseek-coder:1.3b">deepseek-coder:1.3b</option>
              <option value="qwen2.5-coder:7b">qwen2.5-coder:7b</option>
            </select>
          </div>
        </div>

        {/* Preset Task Buttons */}
        <div style={{ marginBottom: '0.85rem' }}>
          <span style={{ fontSize: '0.7rem', color: 'var(--text-muted)', display: 'block', marginBottom: '0.4rem' }}>
            {selectedRepo !== 'sample_project' && selectedRepo !== 'secondary_project'
              ? `Quick Tasks for ${selectedRepo}:`
              : 'Quick Benchmark Presets:'}
          </span>
          <div style={{ display: 'flex', gap: '0.4rem', flexWrap: 'wrap' }}>
            {(selectedRepo !== 'sample_project' && selectedRepo !== 'secondary_project'
              ? [
                  { label: '🛡️ Improve Error Handling', query: `Add defensive error handling and null checks in ${selectedRepo} core services`, repo: selectedRepo },
                  { label: '🧪 Add Unit Tests', query: `Generate unit tests covering edge cases in ${selectedRepo}`, repo: selectedRepo },
                  { label: '♻️ Refactor & Clean Code', query: `Refactor duplicate logic and improve type safety in ${selectedRepo}`, repo: selectedRepo }
                ]
              : presets
            ).map((p, idx) => (
              <button
                key={idx}
                type="button"
                onClick={() => {
                  setTaskInput(p.query);
                  setSelectedRepo(p.repo);
                }}
                className="btn btn-secondary"
                style={{ fontSize: '0.72rem', padding: '0.25rem 0.6rem' }}
              >
                {p.label}
              </button>
            ))}
          </div>
        </div>

        {/* Task Input Prompt */}
        <div style={{ marginBottom: '1rem' }}>
          <label style={{ display: 'block', fontSize: '0.8rem', fontWeight: 700, color: 'var(--text-primary)', marginBottom: '0.4rem' }}>
            Natural Language Engineering Task
          </label>
          <textarea
            value={taskInput}
            onChange={(e) => setTaskInput(e.target.value)}
            rows={3}
            placeholder="Describe the bug, feature, refactoring, or test addition..."
            style={{
              width: '100%',
              background: 'var(--bg-surface)',
              border: '1px solid var(--border-subtle)',
              borderRadius: 'var(--radius-sm)',
              color: 'var(--text-primary)',
              padding: '0.75rem',
              fontSize: '0.875rem',
              fontFamily: 'var(--font-sans)',
              resize: 'vertical'
            }}
          />
        </div>

        {/* Action Buttons */}
        <div style={{ display: 'flex', gap: '0.75rem', flexWrap: 'wrap' }}>
          <button
            onClick={handleStartPlanning}
            disabled={loading || !taskInput.trim()}
            className="btn btn-primary"
            style={{ flex: 1, minWidth: '180px' }}
          >
            {loading ? 'Processing...' : '📋 1. Decompose & Generate Plan'}
          </button>

          <button
            onClick={handleRunFullSandbox}
            disabled={loading || !taskInput.trim()}
            className="btn btn-secondary"
            style={{
              background: 'linear-gradient(135deg, rgba(14, 165, 233, 0.2) 0%, rgba(6, 182, 212, 0.2) 100%)',
              borderColor: 'rgba(56, 189, 248, 0.45)',
              color: '#7dd3fc',
              minWidth: '240px'
            }}
          >
            🧪 1-Click Sandbox Preview (No Repo Write)
          </button>
        </div>

        {/* Notifications */}
        {actionMessage && (
          <div style={{ marginTop: '0.85rem', padding: '0.65rem 1rem', background: 'rgba(16, 185, 129, 0.15)', border: '1px solid rgba(16, 185, 129, 0.3)', borderRadius: 'var(--radius-sm)', fontSize: '0.8rem', color: '#86efac' }}>
            {actionMessage}
          </div>
        )}
        {actionError && (
          <div style={{ marginTop: '0.85rem', padding: '0.65rem 1rem', background: 'rgba(244, 63, 94, 0.15)', border: '1px solid rgba(244, 63, 94, 0.3)', borderRadius: 'var(--radius-sm)', fontSize: '0.8rem', color: '#fca5a5' }}>
            {actionError}
          </div>
        )}
      </div>

      {/* Multi-Tab Navigation */}
      {taskData && (
        <>
          <div style={{ display: 'flex', gap: '0.5rem', borderBottom: '1px solid var(--border-subtle)', paddingBottom: '0.5rem', flexWrap: 'wrap' }}>
            <button
              onClick={() => setActiveTab('plan')}
              className="btn btn-secondary"
              style={{
                background: activeTab === 'plan' ? 'var(--bg-surface)' : 'transparent',
                borderColor: activeTab === 'plan' ? 'var(--primary)' : 'transparent',
                color: activeTab === 'plan' ? 'var(--text-primary)' : 'var(--text-muted)'
              }}
            >
              📋 Structured Plan {plan ? '✅' : ''}
            </button>

            <button
              onClick={() => setActiveTab('diff')}
              className="btn btn-secondary"
              style={{
                background: activeTab === 'diff' ? 'var(--bg-surface)' : 'transparent',
                borderColor: activeTab === 'diff' ? 'var(--primary)' : 'transparent',
                color: activeTab === 'diff' ? 'var(--text-primary)' : 'var(--text-muted)'
              }}
            >
              🔍 Code Review & Diff {taskData.diff ? '✅' : ''}
            </button>

            <button
              onClick={() => setActiveTab('qa')}
              className="btn btn-secondary"
              style={{
                background: activeTab === 'qa' ? 'var(--bg-surface)' : 'transparent',
                borderColor: activeTab === 'qa' ? 'var(--primary)' : 'transparent',
                color: activeTab === 'qa' ? 'var(--text-primary)' : 'var(--text-muted)'
              }}
            >
              🧪 Sandboxed QA {qaResults ? '✅' : ''}
            </button>

            {taskData.repair_attempts > 0 && (
              <button
                onClick={() => setActiveTab('repair')}
                className="btn btn-secondary"
                style={{
                  background: activeTab === 'repair' ? 'var(--bg-surface)' : 'transparent',
                  borderColor: activeTab === 'repair' ? 'var(--accent-amber)' : 'transparent',
                  color: activeTab === 'repair' ? '#fbbf24' : 'var(--text-muted)'
                }}
              >
                🔧 Failure Diagnosis & Repair ({taskData.repair_attempts}/2)
              </button>
            )}

            <button
              onClick={() => setActiveTab('report')}
              className="btn btn-secondary"
              style={{
                background: activeTab === 'report' ? 'var(--bg-surface)' : 'transparent',
                borderColor: activeTab === 'report' ? 'var(--accent-emerald)' : 'transparent',
                color: activeTab === 'report' ? '#34d399' : 'var(--text-muted)'
              }}
            >
              📊 Engineering Report & Rollback
            </button>
          </div>

          {/* TAB 1: STRUCTURED PLAN */}
          {activeTab === 'plan' && plan && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
              {/* Risk Assessment Banner */}
              <div className="card" style={{ borderLeft: `4px solid ${plan.risk_level === 'HIGH' ? '#f43f5e' : (plan.risk_level === 'MEDIUM' ? '#f59e0b' : '#10b981')}` }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.5rem', flexWrap: 'wrap', gap: '0.5rem' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                    <span style={{ fontSize: '0.85rem', fontWeight: 700, color: 'var(--text-primary)' }}>
                      Risk Classification:
                    </span>
                    {getRiskBadge(plan.risk_level)}
                    {plan.estimated_complexity && (
                      <span className="badge badge-info" style={{ marginLeft: '0.4rem', fontSize: '0.72rem' }}>
                        ⚡ Complexity: {plan.estimated_complexity}
                      </span>
                    )}
                  </div>
                  <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
                    Task ID: <code style={{ color: 'var(--accent-cyan)' }}>{taskData.task_id}</code>
                  </span>
                </div>
                <p style={{ fontSize: '0.825rem', color: 'var(--text-secondary)', margin: 0 }}>
                  <strong>Rationale:</strong> {plan.risk_rationale}
                </p>
                {plan.assumptions && plan.assumptions.length > 0 && (
                  <div style={{ marginTop: '0.5rem', paddingTop: '0.5rem', borderTop: '1px solid var(--border-subtle)' }}>
                    <span style={{ fontSize: '0.75rem', fontWeight: 700, color: 'var(--text-muted)' }}>Assumptions:</span>
                    <ul style={{ margin: '0.25rem 0 0 1rem', padding: 0, fontSize: '0.75rem', color: 'var(--text-secondary)' }}>
                      {plan.assumptions.map((a, i) => (
                        <li key={i}>{a}</li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>

              {/* Objective & Understanding */}
              <div className="card">
                <h4 style={{ fontSize: '0.9rem', fontWeight: 700, color: 'var(--accent-cyan)', marginBottom: '0.4rem' }}>
                  🎯 Objective & Repository Understanding
                </h4>
                <p style={{ fontSize: '0.85rem', color: 'var(--text-primary)', marginBottom: '0.5rem' }}>
                  {plan.objective}
                </p>
                <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)', background: 'rgba(0,0,0,0.2)', padding: '0.6rem', borderRadius: 'var(--radius-sm)' }}>
                  {plan.repository_understanding}
                </div>
              </div>

              {/* Evidence-Backed Identified Files */}
              <div className="card">
                <h4 style={{ fontSize: '0.9rem', fontWeight: 700, color: 'var(--accent-emerald)', marginBottom: '0.6rem' }}>
                  📂 Relevant Codebase Files & Evidence Grounding
                </h4>
                <div style={{ overflowX: 'auto' }}>
                  <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '0.8rem' }}>
                    <thead>
                      <tr style={{ borderBottom: '1px solid var(--border-subtle)', textAlign: 'left', color: 'var(--text-muted)' }}>
                        <th style={{ padding: '0.4rem' }}>Repository</th>
                        <th style={{ padding: '0.4rem' }}>File Path</th>
                        <th style={{ padding: '0.4rem' }}>Relevant Symbols</th>
                        <th style={{ padding: '0.4rem' }}>Confidence</th>
                        <th style={{ padding: '0.4rem' }}>Selection Reason</th>
                      </tr>
                    </thead>
                    <tbody>
                      {plan.evidence_files && plan.evidence_files.map((ev, i) => (
                        <tr key={i} style={{ borderBottom: '1px solid rgba(255, 255, 255, 0.04)' }}>
                          <td style={{ padding: '0.5rem 0.4rem' }}><code>{ev.repo_id}</code></td>
                          <td style={{ padding: '0.5rem 0.4rem', color: 'var(--text-primary)', fontWeight: 600 }}>{ev.file_path}</td>
                          <td style={{ padding: '0.5rem 0.4rem' }}>
                            {ev.symbols && ev.symbols.length > 0 ? (
                              ev.symbols.map((s, idx) => (
                                <span key={idx} className="badge badge-info" style={{ marginRight: '0.25rem', fontSize: '0.7rem' }}>{s}</span>
                              ))
                            ) : <span style={{ color: 'var(--text-muted)' }}>—</span>}
                          </td>
                          <td style={{ padding: '0.5rem 0.4rem' }}>
                            <span style={{ color: ev.confidence_score > 0.7 ? '#34d399' : '#fbbf24' }}>
                              {(ev.confidence_score * 100).toFixed(0)}%
                            </span>
                          </td>
                          <td style={{ padding: '0.5rem 0.4rem', color: 'var(--text-secondary)' }}>{ev.reason}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>

              {/* Implementation Steps & Validation Strategy */}
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(280px, 1fr))', gap: '1rem' }}>
                <div className="card">
                  <h4 style={{ fontSize: '0.85rem', fontWeight: 700, color: 'var(--primary)', marginBottom: '0.5rem' }}>
                    🪜 Implementation Checklist
                  </h4>
                  <ul style={{ paddingLeft: '1.2rem', margin: 0, fontSize: '0.8rem', color: 'var(--text-secondary)', display: 'flex', flexDirection: 'column', gap: '0.35rem' }}>
                    {plan.implementation_steps && plan.implementation_steps.map((st, i) => (
                      <li key={i}>{st}</li>
                    ))}
                  </ul>
                </div>

                <div className="card">
                  <h4 style={{ fontSize: '0.85rem', fontWeight: 700, color: 'var(--accent-amber)', marginBottom: '0.5rem' }}>
                    🛡️ Validation & Acceptance Gates
                  </h4>
                  <ul style={{ paddingLeft: '1.2rem', margin: 0, fontSize: '0.8rem', color: 'var(--text-secondary)', display: 'flex', flexDirection: 'column', gap: '0.35rem' }}>
                    {plan.required_validations && plan.required_validations.map((v, i) => (
                      <li key={i}>{v}</li>
                    ))}
                  </ul>
                </div>
              </div>

              {/* Next Step Action */}
              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '0.5rem' }}>
                <button
                  onClick={handleSynthesizePatch}
                  disabled={loading}
                  className="btn btn-primary"
                  style={{ minWidth: '180px' }}
                >
                  {loading ? 'Synthesizing...' : '✍️ 2. Synthesize Code Patch →'}
                </button>
              </div>
            </div>
          )}

          {/* TAB 2: CODE REVIEW & UNIFIED DIFF */}
          {activeTab === 'diff' && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
              {/* Approval Revoked Alert Banner */}
              {isApprovalRevoked && (
                <div style={{ padding: '0.75rem 1rem', background: 'rgba(244, 63, 94, 0.18)', border: '1px solid rgba(244, 63, 94, 0.45)', borderRadius: 'var(--radius-sm)', color: '#fda4af', fontSize: '0.825rem', display: 'flex', alignItems: 'center', gap: '0.6rem' }}>
                  <span style={{ fontSize: '1.1rem' }}>🚫</span>
                  <div>
                    <strong>Approval Revoked:</strong> Human authorization was revoked{latestApproval?.revocation_reason ? ` (${latestApproval.revocation_reason})` : ''}. Execution and real-repository application are blocked until re-approved.
                  </div>
                </div>
              )}

              {/* Approval Invalidation Alert Banner */}
              {isApprovalInvalidated && (
                <div style={{ padding: '0.75rem 1rem', background: 'rgba(239, 68, 68, 0.15)', border: '1px solid rgba(239, 68, 68, 0.4)', borderRadius: 'var(--radius-sm)', color: '#fca5a5', fontSize: '0.825rem', display: 'flex', alignItems: 'center', gap: '0.6rem' }}>
                  <span style={{ fontSize: '1.1rem' }}>⚠️</span>
                  <div>
                    <strong>Approval Invalidated:</strong> The code patch was re-synthesized or modified after authorization was granted. Stale approvals cannot be executed; explicit human re-approval is strictly required.
                  </div>
                </div>
              )}

              {/* Multi-file Patch Selector */}
              {taskData.file_patches && taskData.file_patches.length > 1 && (
                <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap', alignItems: 'center', background: 'rgba(0,0,0,0.2)', padding: '0.5rem 0.75rem', borderRadius: 'var(--radius-sm)' }}>
                  <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)', fontWeight: 600 }}>Changed Files ({taskData.file_patches.length}):</span>
                  {taskData.file_patches.map((fp, fIdx) => (
                    <button
                      key={fIdx}
                      onClick={() => setSelectedFileIndex(fIdx)}
                      className="btn btn-secondary"
                      style={{
                        fontSize: '0.75rem',
                        padding: '0.25rem 0.55rem',
                        background: selectedFileIndex === fIdx ? 'var(--bg-surface)' : 'transparent',
                        borderColor: selectedFileIndex === fIdx ? 'var(--primary)' : 'rgba(255,255,255,0.1)',
                        color: selectedFileIndex === fIdx ? 'var(--text-primary)' : 'var(--text-muted)'
                      }}
                    >
                      📄 {fp.file_path} {fp.ast_valid ? '✅' : '⚠️'}
                    </button>
                  ))}
                </div>
              )}

              <div className="card">
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.75rem', flexWrap: 'wrap', gap: '0.5rem' }}>
                  <div>
                    <h3 style={{ fontSize: '1rem', fontWeight: 700, color: 'var(--text-primary)', margin: 0 }}>
                      Proposed Changes for: <code>{displayTargetFile}</code>
                    </h3>
                    <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', marginTop: '0.2rem' }}>
                      Original SHA-256: <code>{displaySha ? displaySha.substring(0, 16) + '...' : 'N/A'}</code>
                    </div>
                  </div>

                  <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'center' }}>
                    {displayDiff && (
                      <span className={displayAstValid === false ? 'badge badge-danger' : 'badge badge-success'}>
                        {displayAstValid === false ? 'AST Invalid ❌' : 'AST Valid ✅'}
                      </span>
                    )}
                    {isApprovalRevoked ? (
                      <span className="badge badge-danger">🚫 Approval Revoked</span>
                    ) : isApproved ? (
                      <span className="badge badge-primary">🛡️ Approved by Human</span>
                    ) : (
                      <span className="badge badge-warning">⏳ Awaiting Human Approval</span>
                    )}
                  </div>
                </div>

                {/* Unified Diff Box */}
                {displayDiff ? (
                  <div className="code-block" style={{ maxHeight: '380px', overflowY: 'auto', background: '#020617', fontFamily: 'var(--font-mono)' }}>
                    <pre style={{ margin: 0, fontSize: '0.8rem', lineHeight: '1.45' }}>
                      {displayDiff.split('\n').map((line, idx) => {
                        let color = '#cbd5e1';
                        let bg = 'transparent';
                        if (line.startsWith('+') && !line.startsWith('+++')) {
                          color = '#86efac';
                          bg = 'rgba(16, 185, 129, 0.15)';
                        } else if (line.startsWith('-') && !line.startsWith('---')) {
                          color = '#fca5a5';
                          bg = 'rgba(244, 63, 94, 0.15)';
                        } else if (line.startsWith('@@')) {
                          color = '#38bdf8';
                        }
                        return (
                          <div key={idx} style={{ color, background: bg, padding: '0.1rem 0.4rem' }}>
                            {line}
                          </div>
                        );
                      })}
                    </pre>
                  </div>
                ) : (
                  <div style={{ textAlign: 'center', padding: '2.5rem 1.5rem', background: 'rgba(255,255,255,0.02)', borderRadius: 'var(--radius-sm)', border: '1px dashed var(--border-subtle)', display: 'flex', flexDirection: 'column', alignItems: 'center', gap: '0.85rem' }}>
                    <div style={{ fontSize: '1.8rem' }}>✍️</div>
                    <div>
                      <div style={{ fontWeight: 600, color: 'var(--text-primary)', marginBottom: '0.25rem', fontSize: '0.95rem' }}>
                        No Code Patch Synthesized Yet
                      </div>
                      <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)', maxWidth: '480px', margin: '0 auto' }}>
                        Click below to generate the code diff using the AI model. Proposed changes must be reviewed and approved before execution.
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={handleSynthesizePatch}
                      disabled={loading || !currentTaskId}
                      className="btn btn-primary"
                      style={{ padding: '0.6rem 1.5rem', fontSize: '0.85rem', marginTop: '0.35rem' }}
                    >
                      {loading ? '⏳ Synthesizing Patch with LLM...' : '✍️ 2. Synthesize Code Patch Now →'}
                    </button>
                  </div>
                )}

                {/* Approval & Action Bar */}
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: '1rem', flexWrap: 'wrap', gap: '0.75rem' }}>
                  <div style={{ fontSize: '0.8rem', color: isApproved ? '#34d399' : '#fbbf24' }}>
                    {isApproved
                      ? '✅ Approval verified. Modifications are authorized for execution.'
                      : !displayDiff
                        ? 'ℹ️ Step 2 Required: Synthesize code patch first, then review and approve the diff.'
                        : '⚠️ Explicit approval required before any code can run in sandbox or write to workspace.'}
                  </div>

                  <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
                    {!isApproved ? (
                      !displayDiff ? (
                        <button
                          onClick={handleSynthesizePatch}
                          disabled={loading || !currentTaskId}
                          className="btn btn-primary"
                          style={{ background: 'linear-gradient(135deg, #6366f1 0%, #4f46e5 100%)' }}
                        >
                          {loading ? '⏳ Synthesizing...' : '✍️ 2. Synthesize Code Patch First'}
                        </button>
                      ) : (
                        <button
                          onClick={handleApproveTask}
                          disabled={loading}
                          className="btn btn-primary"
                          style={{ background: 'linear-gradient(135deg, #10b981 0%, #059669 100%)' }}
                        >
                          {loading ? 'Approving...' : '🛡️ Explicitly Approve Changes'}
                        </button>
                      )
                    ) : (
                      <>
                        <button
                          onClick={handleRevokeApproval}
                          disabled={loading}
                          className="btn btn-secondary"
                          style={{ borderColor: 'rgba(244, 63, 94, 0.5)', color: '#fda4af' }}
                        >
                          🚫 Revoke Approval
                        </button>
                        <button
                          onClick={handleExecuteSandbox}
                          disabled={loading}
                          className="btn btn-primary"
                        >
                          🧪 3. Execute in Sandbox & Run QA Tests →
                        </button>
                      </>
                    )}
                  </div>
                </div>
              </div>
            </div>
          )}

          {/* TAB 3: SANDBOX EXECUTION & QA TESTING */}
          {activeTab === 'qa' && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
              {qaResults ? (
                <>
                  {/* QA Metrics Row */}
                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(140px, 1fr))', gap: '0.75rem' }}>
                    <div className="card" style={{ padding: '0.85rem' }}>
                      <span style={{ fontSize: '0.7rem', color: 'var(--text-muted)' }}>Test Status</span>
                      <div style={{ fontSize: '1.1rem', fontWeight: 700, marginTop: '0.2rem' }}>
                        {getStateBadge(qaResults.status)}
                      </div>
                    </div>
                    <div className="card" style={{ padding: '0.85rem' }}>
                      <span style={{ fontSize: '0.7rem', color: 'var(--text-muted)' }}>Total Executed</span>
                      <div style={{ fontSize: '1.25rem', fontWeight: 800, color: 'var(--text-primary)', marginTop: '0.2rem' }}>
                        {qaResults.executed_tests_count || 0}
                      </div>
                    </div>
                    <div className="card" style={{ padding: '0.85rem' }}>
                      <span style={{ fontSize: '0.7rem', color: 'var(--text-muted)' }}>Passed Tests</span>
                      <div style={{ fontSize: '1.25rem', fontWeight: 800, color: '#34d399', marginTop: '0.2rem' }}>
                        {qaResults.passed_count || 0}
                      </div>
                    </div>
                    <div className="card" style={{ padding: '0.85rem' }}>
                      <span style={{ fontSize: '0.7rem', color: 'var(--text-muted)' }}>Failed Tests</span>
                      <div style={{ fontSize: '1.25rem', fontWeight: 800, color: qaResults.failed_count > 0 ? '#f43f5e' : '#34d399', marginTop: '0.2rem' }}>
                        {qaResults.failed_count || 0}
                      </div>
                    </div>
                    <div className="card" style={{ padding: '0.85rem' }}>
                      <span style={{ fontSize: '0.7rem', color: 'var(--text-muted)' }}>Duration</span>
                      <div style={{ fontSize: '1.1rem', fontWeight: 700, color: 'var(--accent-cyan)', marginTop: '0.2rem' }}>
                        {qaResults.duration_ms} ms
                      </div>
                    </div>
                    <div className="card" style={{ padding: '0.85rem' }}>
                      <span style={{ fontSize: '0.7rem', color: 'var(--text-muted)' }}>Execution Isolation</span>
                      <div style={{ fontSize: '0.75rem', fontWeight: 700, color: '#fbbf24', marginTop: '0.3rem', fontFamily: 'var(--font-mono)' }}>
                        {qaResults.isolation_level || 'HOST_SUBPROCESS_UNSANDBOXED'}
                      </div>
                    </div>
                  </div>

                  {taskData.state === 'SANDBOX_VALIDATED' && !taskData.applied_to_workspace && (
                    <div style={{ padding: '0.75rem 1rem', background: 'rgba(14, 165, 233, 0.14)', border: '1px solid rgba(56, 189, 248, 0.45)', borderRadius: 'var(--radius-sm)', color: '#bae6fd', fontSize: '0.8rem' }}>
                      <strong>🧪 Sandbox Validated Only:</strong> Tests passed in a temporary workspace copy. The active repository has <strong>not</strong> been modified yet. Review the Engineering Report tab to apply to the real repository.
                    </div>
                  )}

                  {/* Discovered Relevant Tests with Explanations */}
                  {taskData.discovered_relevant_tests && taskData.discovered_relevant_tests.length > 0 && (
                    <div className="card">
                      <h4 style={{ fontSize: '0.9rem', fontWeight: 700, color: 'var(--accent-cyan)', marginBottom: '0.6rem' }}>
                        🔍 Discovered Test Suite & Selection Rationales
                      </h4>
                      <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '0.8rem' }}>
                        <thead>
                          <tr style={{ borderBottom: '1px solid var(--border-subtle)', textAlign: 'left', color: 'var(--text-muted)' }}>
                            <th style={{ padding: '0.4rem' }}>Test File</th>
                            <th style={{ padding: '0.4rem' }}>Relevance</th>
                            <th style={{ padding: '0.4rem' }}>Selection Reason & Trace</th>
                          </tr>
                        </thead>
                        <tbody>
                          {taskData.discovered_relevant_tests.map((rt, idx) => (
                            <tr key={idx} style={{ borderBottom: '1px solid rgba(255, 255, 255, 0.04)' }}>
                              <td style={{ padding: '0.45rem', fontFamily: 'var(--font-mono)' }}>{rt.test_file}</td>
                              <td style={{ padding: '0.45rem' }}>
                                <span className={`badge ${rt.relevance === 'HIGH' ? 'badge-primary' : (rt.relevance === 'MEDIUM' ? 'badge-info' : 'badge-secondary')}`}>
                                  {rt.relevance}
                                </span>
                              </td>
                              <td style={{ padding: '0.45rem', color: 'var(--text-secondary)' }}>{rt.selection_reason}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}

                  {/* Test Cases Table */}
                  <div className="card">
                    <h4 style={{ fontSize: '0.9rem', fontWeight: 700, color: 'var(--text-primary)', marginBottom: '0.6rem' }}>
                      🧪 Executed Unit & Regression Tests
                    </h4>
                    <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '0.8rem' }}>
                      <thead>
                        <tr style={{ borderBottom: '1px solid var(--border-subtle)', textAlign: 'left', color: 'var(--text-muted)' }}>
                          <th style={{ padding: '0.4rem' }}>Test Name</th>
                          <th style={{ padding: '0.4rem' }}>Status</th>
                          <th style={{ padding: '0.4rem' }}>Failure / Assertion Detail</th>
                        </tr>
                      </thead>
                      <tbody>
                        {qaResults.test_cases && qaResults.test_cases.length > 0 ? (
                          qaResults.test_cases.map((tc, idx) => (
                            <tr key={idx} style={{ borderBottom: '1px solid rgba(255, 255, 255, 0.04)' }}>
                              <td style={{ padding: '0.45rem', fontFamily: 'var(--font-mono)' }}>{tc.name}</td>
                              <td style={{ padding: '0.45rem' }}>
                                {tc.status === 'PASSED' && <span className="badge badge-success">PASSED</span>}
                                {tc.status === 'SKIPPED' && <span className="badge badge-warning">SKIPPED</span>}
                                {tc.status === 'FAILED' && <span className="badge badge-danger">FAILED</span>}
                                {tc.status !== 'PASSED' && tc.status !== 'SKIPPED' && tc.status !== 'FAILED' && (
                                  <span className="badge badge-info">{tc.status}</span>
                                )}
                              </td>
                              <td style={{ padding: '0.45rem', color: tc.status === 'PASSED' ? '#86efac' : '#fca5a5' }}>
                                {tc.failure_message || '—'}
                              </td>
                            </tr>
                          ))
                        ) : (
                          <tr>
                            <td colSpan={3} style={{ padding: '0.75rem', textAlign: 'center', color: 'var(--text-muted)' }}>
                              {qaResults.status === 'NO_TESTS_CONFIGURED' ? '⚠️ UNCONFIGURED: No tests discovered in repository.' : 'No individual test cases parsed. Raw output available below.'}
                            </td>
                          </tr>
                        )}
                      </tbody>
                    </table>
                  </div>

                  {/* Raw Pytest Subprocess Terminal */}
                  <div className="card">
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.4rem' }}>
                      <span style={{ fontSize: '0.8rem', fontWeight: 700, color: 'var(--text-secondary)' }}>
                        Terminal Logs (Command: <code>{qaResults.command_executed || 'python -m pytest'}</code>)
                      </span>
                      <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>Exit code: {qaResults.exit_code}</span>
                    </div>
                    <div className="code-block" style={{ background: '#020617', maxHeight: '220px', overflowY: 'auto' }}>
                      <pre style={{ margin: 0, fontSize: '0.8rem', fontFamily: 'var(--font-mono)', color: '#94a3b8' }}>
                        {qaResults.stdout || qaResults.stderr || 'No stdout/stderr captured.'}
                      </pre>
                    </div>
                  </div>
                </>
              ) : (
                <div className="card" style={{ textAlign: 'center', padding: '2.5rem' }}>
                  <p style={{ color: 'var(--text-muted)', marginBottom: '1rem' }}>
                    Sandbox testing has not been executed yet.
                  </p>
                  <button
                    onClick={handleExecuteSandbox}
                    disabled={loading || !isApproved}
                    className="btn btn-primary"
                  >
                    🧪 Run Sandboxed QA Tests
                  </button>
                </div>
              )}
            </div>
          )}

          {/* TAB 4: REPAIR DIAGNOSIS & VERIFIED SELF-CORRECTION (PHASE 4.2) */}
          {activeTab === 'repair' && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
              {/* Status Header Banner */}
              {taskData.verified_repair ? (
                <div style={{ padding: '0.85rem 1.2rem', background: 'rgba(16, 185, 129, 0.15)', border: '1px solid rgba(16, 185, 129, 0.4)', borderRadius: 'var(--radius-sm)', color: '#6ee7b7', display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.5rem' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.65rem' }}>
                    <span style={{ fontSize: '1.3rem' }}>🌟</span>
                    <div>
                      <strong style={{ fontSize: '0.95rem' }}>Verified Repair Completed</strong>
                      <div style={{ fontSize: '0.75rem', color: 'rgba(255,255,255,0.7)', marginTop: '0.15rem' }}>
                        The corrective patch addressed the root cause, passed all unit verification tests, and broke zero existing regression tests.
                      </div>
                    </div>
                  </div>
                  <span className="badge badge-success" style={{ background: '#059669', color: '#fff', fontWeight: 700 }}>
                    VERIFIED SUCCESS
                  </span>
                </div>
              ) : taskData.state === 'REPAIR_REVIEW' ? (
                <div style={{ padding: '0.85rem 1.2rem', background: 'rgba(245, 158, 11, 0.15)', border: '1px solid rgba(245, 158, 11, 0.4)', borderRadius: 'var(--radius-sm)', color: '#fde68a', display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.5rem' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.65rem' }}>
                    <span style={{ fontSize: '1.3rem' }}>🔧</span>
                    <div>
                      <strong style={{ fontSize: '0.95rem' }}>Proposed Repair Awaiting Human Approval</strong>
                      <div style={{ fontSize: '0.75rem', color: 'rgba(255,255,255,0.7)', marginTop: '0.15rem' }}>
                        A corrective patch has been synthesized and pre-validated. Explicit authorization is required before sandboxed re-execution.
                      </div>
                    </div>
                  </div>
                  <span className="badge badge-warning" style={{ background: '#d97706', color: '#fff', fontWeight: 700 }}>
                    PROPOSED REPAIR (ATTEMPT {taskData.repair_attempts || 1}/{taskData.max_repairs || 2})
                  </span>
                </div>
              ) : (
                <div className="card" style={{ borderLeft: '4px solid #6366f1' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.3rem' }}>
                    <h3 style={{ fontSize: '1rem', fontWeight: 700, color: 'var(--primary)', margin: 0 }}>
                      🔧 Intelligent Repair Engine & Failure Analysis
                    </h3>
                    <span className="badge badge-info">Budget: {taskData.repair_attempts || 0} / {taskData.max_repairs || 2} Attempts</span>
                  </div>
                  <p style={{ fontSize: '0.8rem', color: 'var(--text-secondary)', margin: 0 }}>
                    Parses test failure tracebacks, extracts affected AST symbols, enforces interface preservation, and validates corrective patches.
                  </p>
                </div>
              )}

              {/* Repair Action Controls */}
              <div style={{ display: 'flex', gap: '0.75rem', flexWrap: 'wrap', alignItems: 'center', background: 'rgba(0,0,0,0.2)', padding: '0.75rem 1rem', borderRadius: 'var(--radius-sm)', border: '1px solid var(--border-subtle)' }}>
                <span style={{ fontSize: '0.8rem', fontWeight: 700, color: 'var(--text-muted)' }}>Repair Actions:</span>
                
                {taskData.state === 'REPAIR_REVIEW' && (
                  <button
                    onClick={handleApproveRepair}
                    disabled={loading || taskData.repair_proposal?.validation_status === 'REJECTED'}
                    className="btn btn-primary"
                    style={{ background: 'linear-gradient(135deg, #f59e0b 0%, #d97706 100%)' }}
                  >
                    {loading ? 'Authorizing...' : '🛡️ Approve Repair Proposal'}
                  </button>
                )}

                {taskData.state === 'APPROVED' && taskData.repair_proposal && (
                  <button
                    onClick={handleExecuteRepairSandbox}
                    disabled={loading}
                    className="btn btn-primary"
                    style={{ background: 'linear-gradient(135deg, #10b981 0%, #059669 100%)' }}
                  >
                    {loading ? 'Re-running Tests...' : '🧪 Execute Sandboxed Re-Test & Regression'}
                  </button>
                )}

                <span style={{ marginLeft: 'auto', fontSize: '0.75rem', color: 'var(--text-muted)' }}>
                  Fingerprint: <code>{taskData.repair_proposal?.patch_fingerprint ? taskData.repair_proposal.patch_fingerprint.substring(0, 16) + '...' : 'N/A'}</code>
                </span>
              </div>

              {/* Root Cause Analysis & Quality Validation Side-by-Side */}
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(320px, 1fr))', gap: '1rem' }}>
                {/* 1. Automated Failure Diagnosis & Root Cause */}
                <div className="card" style={{ background: 'rgba(0,0,0,0.25)', border: '1px solid rgba(245, 158, 11, 0.3)' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.6rem' }}>
                    <h4 style={{ fontSize: '0.85rem', fontWeight: 700, color: '#fbbf24', margin: 0 }}>
                      🔍 Root Cause Analysis
                    </h4>
                    {taskData.repair_proposal?.diagnosis?.error_type && (
                      <span className="badge badge-danger">{taskData.repair_proposal.diagnosis.error_type}</span>
                    )}
                  </div>
                  <div style={{ fontSize: '0.8rem', display: 'flex', flexDirection: 'column', gap: '0.45rem' }}>
                    <div>
                      <strong style={{ color: 'var(--text-secondary)' }}>Primary Error:</strong>{' '}
                      <code style={{ color: '#fca5a5' }}>
                        {taskData.repair_proposal?.diagnosis?.primary_error || taskData.qa_results?.stderr || 'No failure registered'}
                      </code>
                    </div>
                    {taskData.repair_proposal?.diagnosis?.failing_assertion && (
                      <div>
                        <strong style={{ color: 'var(--text-secondary)' }}>Failing Assertion:</strong>{' '}
                        <code style={{ color: '#fdba74' }}>{taskData.repair_proposal.diagnosis.failing_assertion}</code>
                      </div>
                    )}
                    <div>
                      <strong style={{ color: 'var(--text-secondary)' }}>Affected Symbol:</strong>{' '}
                      <code>{taskData.repair_proposal?.diagnosis?.affected_symbol || taskData.target_file || 'N/A'}</code>
                    </div>
                    {taskData.repair_proposal?.diagnosis?.failing_line && (
                      <div>
                        <strong style={{ color: 'var(--text-secondary)' }}>Failing Line:</strong>{' '}
                        <code>Line {taskData.repair_proposal.diagnosis.failing_line}</code>
                      </div>
                    )}
                    <div>
                      <strong style={{ color: 'var(--text-secondary)' }}>Hypothesis:</strong>{' '}
                      <span style={{ color: 'var(--text-primary)' }}>
                        {taskData.repair_proposal?.diagnosis?.root_cause_hypothesis || 'Under evaluation'}
                      </span>
                    </div>
                  </div>
                </div>

                {/* 2. Repair Quality Pre-Validation Gate */}
                <div className="card" style={{ background: 'rgba(0,0,0,0.25)', border: '1px solid rgba(99, 102, 241, 0.3)' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.6rem' }}>
                    <h4 style={{ fontSize: '0.85rem', fontWeight: 700, color: 'var(--primary)', margin: 0 }}>
                      🛡️ Repair Quality Pre-Validation
                    </h4>
                    <span className={taskData.repair_proposal?.validation_status === 'VALIDATED' ? 'badge badge-success' : 'badge badge-danger'}>
                      {taskData.repair_proposal?.validation_status || 'PENDING'}
                    </span>
                  </div>
                  <div style={{ fontSize: '0.8rem', display: 'flex', flexDirection: 'column', gap: '0.45rem' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', borderBottom: '1px solid rgba(255,255,255,0.05)', paddingBottom: '0.3rem' }}>
                      <span style={{ color: 'var(--text-secondary)' }}>AST Syntax Integrity:</span>
                      <span style={{ color: taskData.repair_proposal?.ast_valid ? '#34d399' : '#f87171' }}>
                        {taskData.repair_proposal?.ast_valid ? '✅ Valid Python' : '❌ Syntax Error'}
                      </span>
                    </div>
                    <div style={{ display: 'flex', justifyContent: 'space-between', borderBottom: '1px solid rgba(255,255,255,0.05)', paddingBottom: '0.3rem' }}>
                      <span style={{ color: 'var(--text-secondary)' }}>Pre-Validation Gate:</span>
                      <span style={{ color: taskData.repair_proposal?.validation_status === 'VALIDATED' ? '#34d399' : '#f87171' }}>
                        {taskData.repair_proposal?.validation_status === 'VALIDATED'
                          ? '✅ Validated (Interfaces & Scope Checked)'
                          : `❌ ${taskData.repair_proposal?.validation_status || 'PENDING'}`}
                      </span>
                    </div>
                    <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                      <span style={{ color: 'var(--text-secondary)' }}>Validation Findings:</span>
                      <span style={{ color: (!taskData.repair_proposal?.validation_reasons || taskData.repair_proposal.validation_reasons.length === 0) && taskData.repair_proposal?.validation_status === 'VALIDATED' ? '#34d399' : '#fbbf24' }}>
                        {taskData.repair_proposal?.validation_reasons?.length
                          ? `${taskData.repair_proposal.validation_reasons.length} issue(s) flagged`
                          : (taskData.repair_proposal?.validation_status === 'VALIDATED' ? '✅ No violations reported' : '⏳ Awaiting check')}
                      </span>
                    </div>
                    {taskData.repair_proposal?.validation_reasons && taskData.repair_proposal.validation_reasons.length > 0 && (
                      <div style={{ marginTop: '0.4rem', padding: '0.4rem', background: 'rgba(239, 68, 68, 0.1)', borderRadius: '4px', color: '#fca5a5' }}>
                        {taskData.repair_proposal.validation_reasons.map((vr, i) => (
                          <div key={i}>⚠️ {vr}</div>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              </div>

              {/* Repair Attempt History Timeline */}
              {taskData.repair_history && taskData.repair_history.length > 0 && (
                <div className="card">
                  <h4 style={{ fontSize: '0.85rem', fontWeight: 700, color: 'var(--text-secondary)', marginBottom: '0.6rem' }}>
                    📜 Repair Attempt History ({taskData.repair_history.length} Attempt{taskData.repair_history.length > 1 ? 's' : ''})
                  </h4>
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '0.5rem' }}>
                    {taskData.repair_history.map((rh, idx) => (
                      <div key={idx} style={{ padding: '0.6rem 0.8rem', background: 'rgba(0,0,0,0.2)', borderRadius: '4px', display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: '0.78rem' }}>
                        <div>
                          <strong style={{ color: 'var(--text-primary)' }}>Attempt #{rh.repair_attempt || idx + 1}:</strong>{' '}
                          <span style={{ color: 'var(--text-secondary)', marginLeft: '0.4rem' }}>
                            {rh.diagnosis?.primary_error?.substring(0, 90) || 'Failure diagnosis'}
                          </span>
                        </div>
                        <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'center' }}>
                          <span className={rh.validation_status === 'VALIDATED' ? 'badge badge-success' : 'badge badge-danger'}>
                            {rh.validation_status || 'VALIDATED'}
                          </span>
                          <span style={{ color: 'var(--text-muted)', fontFamily: 'var(--font-mono)' }}>
                            {rh.diff ? `${rh.diff.split('\n').length} lines diff` : ''}
                          </span>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Proposed Corrective Diff */}
              {taskData.repair_proposal?.diff && (
                <div className="card">
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.5rem' }}>
                    <h4 style={{ fontSize: '0.85rem', fontWeight: 700, color: 'var(--text-primary)', margin: 0 }}>
                      Proposed Corrective Diff ({taskData.target_file}):
                    </h4>
                    <span className="badge badge-info">AST Valid</span>
                  </div>
                  <div className="code-block" style={{ maxHeight: '280px', overflowY: 'auto' }}>
                    <pre style={{ margin: 0, fontSize: '0.8rem', fontFamily: 'var(--font-mono)' }}>
                      {taskData.repair_proposal.diff}
                    </pre>
                  </div>
                </div>
              )}

              {/* Regression Test Verification Results */}
              {taskData.regression_results && (() => {
                const reg = taskData.regression_results;
                const regPassed = reg.status === 'PASSED' && (reg.failed_count || 0) === 0 && (reg.passed_count || 0) > 0;
                return (
                  <div className="card" style={{ borderLeft: `4px solid ${regPassed ? '#10b981' : '#f43f5e'}` }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.5rem', flexWrap: 'wrap', gap: '0.5rem' }}>
                      <h4 style={{ fontSize: '0.85rem', fontWeight: 700, color: regPassed ? '#34d399' : '#fb7185', margin: 0 }}>
                        🧪 Full Regression Suite Verification
                      </h4>
                      <span className={regPassed ? 'badge badge-success' : 'badge badge-danger'}>
                        {reg.status} ({reg.passed_count || 0} passed, {reg.failed_count || 0} failed)
                      </span>
                    </div>
                    <p style={{ fontSize: '0.8rem', color: 'var(--text-secondary)', margin: 0 }}>
                      {regPassed
                        ? `Executed ${reg.executed_tests_count || reg.passed_count || 0} regression test(s) with zero failures.`
                        : `Regression suite did not pass (status: ${reg.status}, exit code: ${reg.exit_code ?? 'unknown'}). Real completion requires passing regression verification.`}
                    </p>
                  </div>
                );
              })()}
            </div>
          )}

          {/* TAB 5: ENGINEERING REPORT & ROLLBACK */}
          {activeTab === 'report' && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
              <div className="card">
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1rem', flexWrap: 'wrap', gap: '0.5rem' }}>
                  <div>
                    <h3 style={{ fontSize: '1.1rem', fontWeight: 800, color: 'var(--text-primary)', margin: 0 }}>
                      📋 Final Software Engineering Report
                    </h3>
                    <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', marginTop: '0.2rem' }}>
                      Audit ID: <code>{taskData.task_id}</code> | Repository: <code>{taskData.repo_id}</code>
                    </div>
                  </div>
                  <div>{getStateBadge(taskData.state)}</div>
                </div>

                {/* Summary Grid */}
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '1rem', marginBottom: '1.25rem' }}>
                  <div style={{ background: 'var(--bg-surface)', padding: '0.75rem', borderRadius: 'var(--radius-sm)' }}>
                    <span style={{ fontSize: '0.7rem', color: 'var(--text-muted)' }}>Target File</span>
                    <div style={{ fontSize: '0.85rem', fontWeight: 700, color: 'var(--text-primary)', marginTop: '0.2rem' }}>
                      <code>{taskData.target_file || 'N/A'}</code>
                    </div>
                  </div>
                  <div style={{ background: 'var(--bg-surface)', padding: '0.75rem', borderRadius: 'var(--radius-sm)' }}>
                    <span style={{ fontSize: '0.7rem', color: 'var(--text-muted)' }}>Risk Classification</span>
                    <div style={{ marginTop: '0.2rem' }}>
                      {getRiskBadge(taskData.risk_classification?.level)}
                    </div>
                  </div>
                  <div style={{ background: 'var(--bg-surface)', padding: '0.75rem', borderRadius: 'var(--radius-sm)' }}>
                    <span style={{ fontSize: '0.7rem', color: 'var(--text-muted)' }}>QA Test Outcome</span>
                    <div style={{ fontSize: '0.85rem', fontWeight: 700, marginTop: '0.2rem' }}>
                      {qaResults ? (qaResults.status === 'PASSED' ? '✅ 100% Passed' : `❌ ${qaResults.status}`) : 'Not Executed'}
                    </div>
                  </div>
                  <div style={{ background: 'var(--bg-surface)', padding: '0.75rem', borderRadius: 'var(--radius-sm)' }}>
                    <span style={{ fontSize: '0.7rem', color: 'var(--text-muted)' }}>Repair Attempts</span>
                    <div style={{ fontSize: '0.85rem', fontWeight: 700, color: 'var(--text-primary)', marginTop: '0.2rem' }}>
                      {taskData.repair_attempts} / {taskData.max_repairs || 2}
                    </div>
                  </div>
                </div>

                {/* Actions: Apply to Live Workspace, Revoke Approval, OR 1-Click Rollback */}
                <div style={{ display: 'flex', gap: '0.75rem', flexWrap: 'wrap', borderTop: '1px solid var(--border-subtle)', paddingTop: '1rem' }}>
                  <button
                    onClick={handleApplyToReal}
                    disabled={loading || !isApproved}
                    className="btn btn-primary"
                    style={{ background: 'linear-gradient(135deg, #10b981 0%, #059669 100%)', flex: 1, minWidth: '220px' }}
                  >
                    🛡️ Apply Verified Patch to Active Codebase
                  </button>

                  {isApproved && (
                    <button
                      onClick={handleRevokeApproval}
                      disabled={loading}
                      className="btn btn-secondary"
                      style={{ borderColor: 'rgba(244, 63, 94, 0.5)', color: '#fda4af', minWidth: '160px' }}
                    >
                      🚫 Revoke Approval
                    </button>
                  )}

                  <button
                    onClick={handleRollback}
                    disabled={loading}
                    className="btn btn-secondary"
                    style={{ borderColor: 'rgba(244, 63, 94, 0.4)', color: '#fb7185', minWidth: '180px' }}
                  >
                    ⏪ 1-Click Rollback / Revert
                  </button>
                </div>
              </div>

              {/* Independent Completion Verification Evidence Card */}
              <div className="card" style={{ borderLeft: `4px solid ${verificationData?.completed_verified ? '#10b981' : (taskData.state === 'SANDBOX_VALIDATED' ? '#38bdf8' : '#f59e0b')}` }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.75rem', flexWrap: 'wrap', gap: '0.5rem' }}>
                  <div>
                    <h4 style={{ fontSize: '0.9rem', fontWeight: 700, color: 'var(--text-primary)', margin: 0 }}>
                      🔐 Independent Completion Verification
                    </h4>
                    <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', marginTop: '0.15rem' }}>
                      Outcome: <code>{verificationData?.outcome_type || taskData.engineering_result || taskData.state}</code>
                    </div>
                  </div>
                  <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'center' }}>
                    <span className={verificationData?.completed_verified ? 'badge badge-success' : 'badge badge-warning'}>
                      {verificationData?.completed_verified ? '✅ INDEPENDENTLY VERIFIED' : '⚠️ NOT VERIFIED FOR COMPLETION'}
                    </span>
                    <button
                      type="button"
                      onClick={() => fetchVerification(currentTaskId)}
                      className="btn btn-secondary"
                      style={{ fontSize: '0.72rem', padding: '0.2rem 0.55rem' }}
                    >
                      🔄 Refresh
                    </button>
                  </div>
                </div>

                {verificationData ? (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '0.65rem', fontSize: '0.78rem' }}>
                    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: '0.5rem', background: 'rgba(0,0,0,0.2)', padding: '0.6rem', borderRadius: '4px' }}>
                      <div><span style={{ color: 'var(--text-muted)' }}>Approval Evidence:</span> <code>{verificationData.approval_evidence_id || 'None'}</code></div>
                      <div><span style={{ color: 'var(--text-muted)' }}>QA Evidence:</span> <code>{verificationData.qa_evidence_id || 'None'}</code></div>
                      <div><span style={{ color: 'var(--text-muted)' }}>Regression Evidence:</span> <code>{verificationData.regression_evidence_id || 'None'}</code></div>
                      <div><span style={{ color: 'var(--text-muted)' }}>Patch Fingerprint:</span> <code>{verificationData.applied_patch_fingerprint ? verificationData.applied_patch_fingerprint.substring(0, 14) + '...' : 'Not Applied'}</code></div>
                    </div>

                    {verificationData.criteria_results && (
                      <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.4rem' }}>
                        {Object.entries(verificationData.criteria_results).map(([crit, detail]) => {
                          const status = typeof detail === 'string' ? detail : (detail?.status || 'UNKNOWN');
                          return (
                            <span
                              key={crit}
                              title={typeof detail === 'object' ? detail?.explanation : ''}
                              className={
                                status === 'PASS' ? 'badge badge-success' :
                                status === 'NOT_APPLICABLE' ? 'badge badge-info' :
                                status === 'NOT_VERIFIABLE' || status === 'NOT_SUPPORTED' ? 'badge badge-warning' :
                                'badge badge-danger'
                              }
                              style={{ fontSize: '0.7rem' }}
                            >
                              {crit}: {status}
                            </span>
                          );
                        })}
                      </div>
                    )}

                    {verificationData.failed_criteria && verificationData.failed_criteria.length > 0 && (
                      <div style={{ padding: '0.55rem 0.75rem', background: 'rgba(244, 63, 94, 0.12)', border: '1px solid rgba(244, 63, 94, 0.35)', borderRadius: '4px', color: '#fda4af' }}>
                        <strong>Failed / Incomplete Verification Criteria:</strong>
                        <ul style={{ margin: '0.35rem 0 0 1.1rem', padding: 0 }}>
                          {verificationData.failed_criteria.map((fc, idx) => (
                            <li key={idx}>{fc}</li>
                          ))}
                        </ul>
                      </div>
                    )}
                  </div>
                ) : (
                  <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>
                    Loading independent verification evidence...
                  </div>
                )}
              </div>

              {/* Audit Trail Timeline */}
              {taskData.audit_trail && (
                <div className="card">
                  <h4 style={{ fontSize: '0.85rem', fontWeight: 700, color: 'var(--text-secondary)', marginBottom: '0.6rem' }}>
                    📜 Immutable Audit Trail
                  </h4>
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '0.4rem' }}>
                    {taskData.audit_trail.map((entry, idx) => (
                      <div key={idx} style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', fontSize: '0.75rem', padding: '0.35rem 0.6rem', background: 'rgba(0,0,0,0.15)', borderRadius: '4px' }}>
                        <div>
                          <span style={{ color: 'var(--accent-cyan)', fontWeight: 600 }}>{entry.action}</span>
                          <span style={{ color: 'var(--text-muted)', marginLeft: '0.5rem' }}>
                            ({entry.from_state || 'START'} → {entry.to_state})
                          </span>
                        </div>
                        <span style={{ color: 'var(--text-muted)', fontFamily: 'var(--font-mono)' }}>
                          {entry.timestamp_iso}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}
