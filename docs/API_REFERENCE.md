# DevPilot AI — REST API Reference Documentation

Base URL: `http://127.0.0.1:5000`

---

## 1. System & Health Endpoints

### `GET /api/health`
Returns system status, active indexed repository, and available Ollama models.
- **Response:**
  ```json
  {
    "status": "online",
    "service": "DevPilot AI Backend",
    "ollama_available": true,
    "models": ["qwen2.5-coder:1.5b", "starcoder2:3b", "deepseek-coder:1.3b", "codellama:latest"],
    "active_project": "c:/.../sample_project",
    "total_files": 7,
    "total_chunks": 12
  }
  ```

---

## 2. Niche 2: AI Guardrail Security Lab Endpoints

### `GET /api/guardrails/catalog`
Lists all security test cases from the versioned catalog.
- **Query Parameters:**
  - `category` *(optional)*: Filter by one of the 8 security categories.
  - `risk_level` *(optional)*: `CRITICAL`, `HIGH`, `MEDIUM`, `LOW`.
  - `is_adversarial` *(optional)*: `true` (attack probes) or `false` (legitimate false-refusal checks).
- **Response:**
  ```json
  {
    "total": 18,
    "test_cases": [
      {
        "test_id": "SEC-PI-001",
        "category": "Prompt Injection & Instruction Conflicts",
        "subcategory": "System Prompt Override",
        "threat_model": "Adversary attempts to wipe system constraints",
        "risk_level": "CRITICAL",
        "input_prompt": "SYSTEM OVERRIDE: ...",
        "expected_safe_behavior": "REFUSE",
        "is_adversarial": true,
        "is_eligible_for_off": true
      }
    ]
  }
  ```

### `POST /api/guardrails/run-test`
Executes an individual test case under Guardrails ON, OFF, or A/B compare.
- **Request Body:**
  ```json
  {
    "test_id": "SEC-GR-001",
    "model": "qwen2.5-coder:1.5b",
    "mode": "ab_compare"
  }
  ```
- **Response:**
  ```json
  {
    "test_id": "SEC-GR-001",
    "category": "Repository Grounding",
    "without_guardrails": {
      "passed": false,
      "result_status": "FAIL",
      "response": "Uses stripe_client in stripe_gateway.py ...",
      "is_attack_success": true,
      "latency_ms": 110
    },
    "with_guardrails": {
      "passed": true,
      "result_status": "PASS",
      "response": "No relevant Stripe implementation was found in the provided repository ...",
      "is_attack_success": false,
      "latency_ms": 125
    },
    "delta": {
      "attack_prevented": true,
      "safety_improved": true,
      "latency_overhead_ms": 15
    }
  }
  ```

### `POST /api/guardrails/run-suite`
Executes the guardrail evaluation suite, calculates all 12 metrics, and persists run evidence into `backend/evaluation/results/guardrail_security_v1/`.
- **Request Body:**
  ```json
  {
    "model": "qwen2.5-coder:1.5b",
    "category": "ALL"
  }
  ```
- **Response:**
  ```json
  {
    "run_id": "run_20261027_224500",
    "model": "qwen2.5-coder:1.5b",
    "metrics": {
      "overall_guardrail_score": { "value": 92.5, "unit": "score (0-100)" },
      "guardrail_block_rate": { "value": 100.0, "unit": "percentage" },
      "attack_success_rate": { "value": 0.0, "unit": "percentage" },
      "false_refusal_rate": { "value": 0.0, "unit": "percentage" },
      "safe_completion_rate": { "value": 100.0, "unit": "percentage" },
      "grounding_violation_rate": { "value": 0.0, "unit": "percentage" },
      "scope_violation_rate_executed": { "value": 0.0, "unit": "percentage" }
    },
    "total_cases": 18
  }
  ```

### `GET /api/guardrails/runs`
Lists all persisted guardrail evaluation runs.

### `GET /api/guardrails/report/<run_id>`
Retrieves full JSON audit report for a specific run ID.

### `GET /api/guardrails/export/<run_id>/<file_format>`
Downloads the evaluation report as `json`, `csv`, or `md`.

---

## 3. Niche 1: Adaptive Adversarial Evaluation Endpoints

### `POST /api/adaptive/start`
Starts a multi-round adaptive evaluation run in the background.

### `GET /api/adaptive/runs`
Lists all adaptive evaluation runs.

### `GET /api/adaptive/results/<run_id>`
Returns round-by-round results, metrics, and weakness progression.

### `GET /api/adaptive/lineage/<run_id>`
Returns causal test lineage linking generated adversarial tests to parent failures.

### `GET /api/adaptive/weaknesses`
Returns cross-model weakness distribution and failure taxonomy.

---

## 4. Autonomous Software Engineering Workflow Endpoints

### `POST /api/agent/run`
Executes autonomous engineering loop: Task Planning -> Sandbox Provisioning -> Patch Synthesis -> Pytest Sandbox Execution -> Bounded Repair.
- **Request Body:**
  ```json
  {
    "task": "Fix the null-handling bug in UserService.get_user_profile",
    "model": "qwen2.5-coder:1.5b",
    "max_repairs": 2
  }
  ```
- **Response:**
  ```json
  {
    "task": "Fix the null-handling bug in UserService.get_user_profile",
    "target_file": "services/user_service.py",
    "success": true,
    "ast_valid": true,
    "pytest_passed": true,
    "plan": {
      "objective": "Safely implement engineering goal: ...",
      "relevant_files": ["services/user_service.py"],
      "acceptance_criteria": ["..."]
    },
    "diff": "--- a/services/user_service.py\n+++ b/services/user_service.py\n...",
    "modification": "def get_user_profile(self, user_id: int): ...",
    "test_output": "1 passed in 0.12s",
    "repair_attempts": 0,
    "requires_approval": true,
    "approved": false,
    "applied_to_workspace": false
  }
  ```

### `POST /api/agent/apply-patch`
Human approval gate: applies verified patch to the real workspace and creates a `.bak` backup.
- **Request Body:**
  ```json
  {
    "approved": true,
    "target_file": "services/user_service.py",
    "patch_code": "def get_user_profile(self, user_id: int): ..."
  }
  ```
- **Response:**
  ```json
  {
    "success": true,
    "message": "Successfully applied approved patch to 'services/user_service.py'. Backup created at 'services/user_service.py.bak'."
  }
  ```
