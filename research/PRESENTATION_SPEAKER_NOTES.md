# DevPilot AI — Presentation Speaker Notes

These speaker notes accompany the 15-slide deck in `research/DEV_PILOT_PRESENTATION.md`. They are written in a conversational, professional tone designed for a live research talk, conference presentation, or thesis defense.

---

### Slide 1: Title Slide
- **What to say:**
  "Good morning everyone. Today I'm excited to present DevPilot AI, our research on adaptive adversarial evaluation of repository-level code language models. While the AI community has celebrated high benchmark scores on function-level benchmarks like HumanEval, real-world software engineering happens across multi-file codebases. Today, I'll show how static benchmarks give us a false sense of security, and how our closed-loop adaptive system automatically uncovers deep, latent model weaknesses."
- **Important point:**
  Emphasize that DevPilot is not just another code generation tool—it is an evaluation and diagnostic framework designed to stress-test code LLMs.
- **Expected question:**
  *Why do we need an adaptive framework instead of just adding more benchmark questions?*

---

### Slide 2: Motivation
- **What to say:**
  "Modern coding assistants like GitHub Copilot and Cursor aren't just writing standalone Python functions anymore. They are reading entire code repositories, traversing import trees, and trying to understand system architecture. But here's the catch: when an LLM operates at the repository level, small misunderstandings in cross-file dependencies can cause silent, catastrophic bugs in production. We wanted to see what happens when these models are pushed past trivial queries."
- **Important point:**
  Repository reasoning introduces cross-file contracts, import hierarchies, and context ambiguity that single-file synthesis completely ignores.
- **Expected question:**
  *How do developers currently test repository-level models?*

---

### Slide 3: Problem Statement — The Static Benchmark Trap
- **What to say:**
  "Here's the fundamental problem: almost all standard evaluation benchmarks are static. You give a model a fixed set of 25 or 100 questions, it gets an 80% score, and everyone concludes the model is robust. But static benchmarks only test the happy path. They don't react to failures. If a model fails because it got confused by a circular import, a static benchmark never probes that specific blindspot deeper. As a result, static benchmarks overestimate real-world reliability."
- **Important point:**
  A fixed benchmark only measures performance on fixed questions; it does not map the operational failure boundary of the model.
- **Expected question:**
  *Isn't SWE-bench an evaluation of real-world repository tasks?*

---

### Slide 4: Research Questions & Hypotheses
- **What to say:**
  "This led us to our core research question: Can an adaptive adversarial framework automatically discover and characterize weaknesses in code LLMs more effectively than a fixed benchmark? To answer this, we formulated six empirical research questions looking at discovery rates, common failure types, model-specific differences, difficulty degradation, RAG grounding, and the defensive effect of input guardrails."
- **Important point:**
  Keep the focus on the primary question: whether adaptive closed-loop evaluation discovers failure modes that static benchmarks miss.
- **Expected question:**
  *What exact metric defines whether adaptive testing is 'more effective'?*

---

### Slide 5: System Architecture
- **What to say:**
  "Let's walk through how DevPilot works under the hood. It starts with repository ingestion: we use Python's Abstract Syntax Tree parser to understand symbol definitions, classes, and dependencies. When a query comes in, our hybrid retriever combines dense vector embeddings with BM25 keyword matching and AST symbol filters. The LLM generates code, our validator checks syntax and grounding, and the failure analyzer classifies any errors. This architecture powers both our developer assistant interface and our evaluation engine."
- **Important point:**
  Highlight that the AST parser enables semantic chunking at function/class boundaries rather than naive token splitting.
- **Expected question:**
  *Why use both BM25 and dense embeddings instead of just vector search?*

---

### Slide 6: The Adaptive Adversarial Evaluation Loop
- **What to say:**
  "Now, this slide shows the heart of our research: the adaptive closed-loop engine. In Round 0, we run our static 25-task baseline. When a model fails, our failure analyzer deterministically categorizes the root cause into our 12-class taxonomy. Then, our adversarial generator takes that diagnosis and the repository's AST to synthesize targeted adversarial probes. We evaluate the model on these harder probes in Round 1, trace the lineage of every test, and escalate the difficulty up to Level 5 in Round 2. It’s an automated stress-testing loop."
- **Important point:**
  Point out that every adversarial test is grounded in real repository code—we aren't just generating random jailbreak text.
- **Expected question:**
  *How do you prevent the adversarial generator from creating invalid or impossible questions?*

---

### Slide 7: 12-Class Failure Taxonomy
- **What to say:**
  "To make failure analysis rigorous, we designed a deterministic 12-class failure taxonomy. It spans retrieval issues, context selection flaws, ungrounded hallucinations, dependency reasoning bugs, syntax errors, and adversarial susceptibility. By having deterministic rules to categorize failures, we avoid vague subjective impressions and can pinpoint the exact mechanical reason a code LLM tripped up."
- **Important point:**
  Deterministic taxonomy allows reproducible weakness clustering across different model architectures.
- **Expected question:**
  *Can a single failed output trigger multiple failure classes?*

---

### Slide 8: Adversarial Test Generation & Difficulty Progression
- **What to say:**
  "Our generator uses six core attack strategies grounded in the repository. For instance, we inject distractor functions with identical parameter names, or create shadowed dependency traps across files. Furthermore, we scale test difficulty along a 5-level scale: Level 1 is a direct single-symbol query, Level 2 spans two interacting modules, Level 3 adds distractor symbols, and Levels 4 and 5 introduce deep multi-hop dependency chains."
- **Important point:**
  Difficulty scaling allows us to observe where a model's reasoning breaks down quantitatively.
- **Expected question:**
  *How do you determine the difficulty level of a generated test?*

---

### Slide 9: Experimental Setup
- **What to say:**
  "For our experimental study, we conducted a controlled evaluation across four open-source code language models: Qwen 2.5 Coder 1.5B, StarCoder 2 3B, CodeLlama 7B, and DeepSeek Coder 1.3B. All models ran locally via Ollama with temperature fixed at 0.2 and seed 42 to ensure reproducibility. We evaluated them against an 8-module Python microservice, executing 140 total evaluations across static and adaptive rounds."
- **Important point:**
  All four models ran under identical prompt templates, retrieval settings, and timeout constraints.
- **Expected question:**
  *Why didn't you test larger models like GPT-4o or Claude 3.5 Sonnet?*

---

### Slide 10: Key Result 1 — Static vs. Adaptive Discovery
- **What to say:**
  "Here is our primary research finding. On the static 25-task benchmark, Qwen 2.5 achieved an impressive 84% accuracy. But when we activated our adaptive loop, it uncovered 21 additional failure points that passed the baseline. That represents a 50.0% Adaptive Discovery Rate. More importantly, adaptive testing discovered 0.525 weaknesses per test compared to 0.200 for the static suite—a 2.625 times efficiency multiplier. Adaptive testing finds hidden flaws much faster per unit evaluation budget."
- **Important point:**
  Emphasize the 2.625× discovery efficiency multiplier: adaptive testing is substantially more budget-efficient.
- **Expected question:**
  *Isn't it obvious that tests designed around weaknesses will cause more failures?*

---

### Slide 11: Key Result 2 — Failure Taxonomy & Model Heterogeneity
- **What to say:**
  "When we looked at the failure distribution across all 140 tests, adversarial susceptibility was the single largest category at 46.7%, followed by instruction following at 17.8% and RAG grounding failures at 11.1%. Interestingly, models showed distinct architectural personalities: CodeLlama struggled heavily with syntax truncation and multi-file grounding, StarCoder2 got trapped in repetitive token loops, while Qwen was more robust overall but still vulnerable to shadowed imports."
- **Important point:**
  Different models fail in fundamentally different ways, proving that defense mechanisms cannot be one-size-fits-all.
- **Expected question:**
  *Did model parameter size correlate with fewer failures?*

---

### Slide 12: Key Result 3 — The Difficulty Cliff
- **What to say:**
  "This chart illustrates what we call the 'Difficulty Cliff.' At Difficulty Level 1, our models achieved 76% accuracy, and at Level 2, they handled explicit two-file calls well. But as soon as we moved to Difficulty Level 4 and 5—which require multi-hop dependency tracing and resolving shadowed imports—model accuracy collapsed to exactly 0.0%. Standard benchmarks only evaluate at Difficulty 1 and 2, which completely hides this failure cliff."
- **Important point:**
  The 0.0% accuracy at Levels 4 and 5 demonstrates that current code LLMs struggle with multi-hop compositional verification.
- **Expected question:**
  *Were the Level 5 tests fair or were they artificially unsolvable?*

---

### Slide 13: Key Result 4 — Guardrail A/B Efficacy
- **What to say:**
  "To address these vulnerabilities, we implemented a dual guardrail defense system featuring semantic relevance gating, scope boundary checking, and grounding verification. In our paired A/B evaluation of 40 adversarial tests, guardrails reduced the hallucination rate from 52.5% down to 0.0%—a statistically significant drop confirmed by McNemar's test at p < 0.0001. And the best part? It only added 248 milliseconds of average latency, which is less than 4% overhead."
- **Important point:**
  Guardrails provide a practical, deterministic safety layer for production RAG systems without costly fine-tuning.
- **Expected question:**
  *Did the guardrails reject valid answers as false positives?*

---

### Slide 14: Limitations & Threats to Validity
- **What to say:**
  "In the spirit of honest scientific inquiry, we must acknowledge our limitations. First, due to local computational constraints, we evaluated 1.3B to 7B quantized models; frontier models with hundreds of billions of parameters may show higher resilience. Second, our test repository is an 8-module microservice, not an enterprise mono-repo. Third, our AST mutations currently target Python. Finally, we emphasize that adaptive evaluation diagnoses weaknesses—it does not claim to modify model weights or guarantee universal robustness."
- **Important point:**
  Demonstrating rigorous awareness of limitations strengthens academic credibility and viva defense.
- **Expected question:**
  *How would your approach scale to a million-line enterprise codebase?*

---

### Slide 15: Conclusion & Contributions
- **What to say:**
  "To conclude: our central hypothesis is fully supported. Fixed benchmarks overestimate code LLM robustness by ignoring edge-case dependencies and happy-path bias. DevPilot AI demonstrates that closed-loop adaptive adversarial testing uncovers 50% more weaknesses with 2.6 times higher discovery efficiency, exposes catastrophic failure boundaries at high difficulty, and shows that input guardrails provide statistically significant hallucination reduction in production RAG systems. Thank you, and I look forward to your questions."
- **Important point:**
  End on a strong, definitive summary tying the empirical numbers back to the opening thesis statement.
- **Expected question:**
  *What is the next immediate step for this research?*
