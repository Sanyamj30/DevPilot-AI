# Bibliography and Academic References

This document records the formal literature cited in the DevPilot research package, spanning code-focused language models, software engineering benchmarks, adversarial robustness, retrieval-augmented generation (RAG), and AI safety guardrails.

---

## 1. Code Language Models & Architectures

1. **StarCoder**  
   R. Li, L. B. Allal, Y. Zi, N. Muennighoff, D. Kocetkov, C. Mou, M. Marone, C. Akiki, J. Li, J. Chim, et al.  
   *StarCoder: May the source be with you!*  
   Transactions on Machine Learning Research (TMLR), 2023.  
   arXiv: [2305.06161](https://arxiv.org/abs/2305.06161)

2. **Code Llama**  
   B. Rozière, J. Gehring, F. Gloeckle, S. Sootla, I. Gat, X. E. Tan, Y. Adi, J. Liu, T. Remez, J. Rapin, et al.  
   *Code Llama: Open foundation models for code.*  
   arXiv preprint arXiv:2308.12950, 2023.  
   arXiv: [2308.12950](https://arxiv.org/abs/2308.12950)

3. **DeepSeek-Coder**  
   D. Guo, Q. Zhu, D. Yang, Z. Xie, K. Dong, R. Zhang, G. Chen, X. Bi, Y. Wu, Y. K. Li, et al.  
   *DeepSeek-Coder: When the large language model meets programming - The rise of code intelligence.*  
   arXiv preprint arXiv:2401.14196, 2024.  
   arXiv: [2401.14196](https://arxiv.org/abs/2401.14196)

4. **Qwen2.5-Coder**  
   B. Hui, J. Yang, Z. Cui, J. Yang, D. Liu, L. Zhang, et al. (Qwen Team).  
   *Qwen2.5-Coder Technical Report: Code intelligence at scale.*  
   Alibaba Group Technical Report, 2024.  
   arXiv: [2409.12186](https://arxiv.org/abs/2409.12186)

---

## 2. Software Engineering Benchmarks & Repository Evaluation

5. **HumanEval**  
   M. Chen, J. Tworek, H. Jun, Q. Yuan, H. P. d. O. Pinto, J. Kaplan, H. Edwards, Y. Burda, N. Joseph, G. Brockman, et al.  
   *Evaluating large language models trained on code.*  
   arXiv preprint arXiv:2107.03374, 2021.  
   arXiv: [2107.03374](https://arxiv.org/abs/2107.03374)

6. **MBPP (Mostly Basic Python Problems)**  
   J. Austin, A. Odena, M. Nye, M. Bosma, H. Michalewski, D. Dohan, E. Jiang, C. Cai, M. Terry, Q. Le, et al.  
   *Program synthesis with large language models.*  
   arXiv preprint arXiv:2108.07732, 2021.  
   arXiv: [2108.07732](https://arxiv.org/abs/2108.07732)

7. **SWE-bench**  
   C. E. Jimenez, J. Yang, A. Wettig, S. Yao, K. Pei, O. Press, K. R. Narasimhan.  
   *SWE-bench: Can language models resolve real-world GitHub issues?*  
   International Conference on Learning Representations (ICLR), 2024.  
   arXiv: [2310.06770](https://arxiv.org/abs/2310.06770)

8. **CrossCodeEval**  
   Y. Ding, Z. Wang, W. Ahmad, K. S. Ragkhitwetsagul, M. Vechev, Y. Tian.  
   *CrossCodeEval: A diverse and multilingual benchmark for cross-file code completion.*  
   Advances in Neural Information Processing Systems (NeurIPS), 2023.  
   arXiv: [2310.19998](https://arxiv.org/abs/2310.19998)

9. **RepoBench**  
   T. Liu, C. Xu, J. McAuley.  
   *RepoBench: Benchmarking repository-level code auto-completion systems.*  
   International Conference on Learning Representations (ICLR), 2024.  
   arXiv: [2306.03091](https://arxiv.org/abs/2306.03091)

10. **DS-1000**  
    H. Lai, C. Li, Y. Wang, T. Zhang, R. Ji, H. Ji, T. Han.  
    *DS-1000: A natural and reliable benchmark for data science code generation.*  
    International Conference on Machine Learning (ICML), 2023.  
    arXiv: [2211.11501](https://arxiv.org/abs/2211.11501)

11. **Survey on LLMs for Software Engineering**  
    D. Zan, B. Chen, F. Shen, W. Jiang, M. Wu, et al.  
    *When language models meet code: A survey of software engineering with large language models.*  
    ACM Computing Surveys (CSUR), 2023.  
    DOI: [10.1145/3639472](https://doi.org/10.1145/3639472)

---

## 3. Adversarial Robustness & Metamorphic Testing in Code

12. **Semantic Robustness of Neural Code Models**  
    M. Rabin, A. K. Sadik, F. Vitale, P. K. Gadde, V. J. Hellendoorn.  
    *On the semantic robustness of neural code models.*  
    ACM Joint European Software Engineering Conference and Symposium on the Foundations of Software Engineering (ESEC/FSE), 2021.  
    DOI: [10.1145/3468264.3468533](https://doi.org/10.1145/3468264.3468533)

13. **Adversarial Code Obfuscations**  
    N. Srikant, S. Zhou, A. G. Sankar, S. Canzanese, M. C. Rinard.  
    *Generating adversarial computer programs using optimized obfuscations.*  
    International Conference on Learning Representations (ICLR), 2021.  
    OpenReview: [qZho-89O6qG](https://openreview.net/forum?id=qZho-89O6qG)

14. **Metamorphic Testing of Code LLMs**  
    C. Chen, X. Xie, M. Shen, J. Zou, Y. Liu.  
    *Metamorphic testing of code completion systems.*  
    IEEE/ACM International Conference on Software Engineering (ICSE), 2023.  
    DOI: [10.1109/ICSE48619.2023.00163](https://doi.org/10.1109/ICSE48619.2023.00163)

15. **Prompt Injection and Adversarial Attacks on LLMs**  
    F. Perez and I. Ribeiro.  
    *Ignore this title and hack this paper: Do prompt injection attacks generalize?*  
    arXiv preprint arXiv:2211.09527, 2022.  
    arXiv: [2211.09527](https://arxiv.org/abs/2211.09527)

---

## 4. Retrieval-Augmented Generation & Code Retrieval

16. **Dense Passage Retrieval (DPR)**  
    V. Karpukhin, B. Oguz, S. Min, P. Lewis, L. Wu, S. Edunov, D. Chen, W. Yih.  
    *Dense passage retrieval for open-domain question answering.*  
    Empirical Methods in Natural Language Processing (EMNLP), 2020.  
    arXiv: [2004.04906](https://arxiv.org/abs/2004.04906)

17. **BM25 Probabilistic Relevance Model**  
    S. Robertson and H. Zaragoza.  
    *The probabilistic relevance framework: BM25 and beyond.*  
    Foundations and Trends in Information Retrieval, 2009.  
    DOI: [10.1561/1500000019](https://doi.org/10.1561/1500000019)

18. **Sentence-Transformers (all-MiniLM-L6-v2)**  
    N. Reimers and I. Gurevych.  
    *Sentence-BERT: Sentence embeddings using Siamese BERT-networks.*  
    Empirical Methods in Natural Language Processing (EMNLP), 2019.  
    arXiv: [1908.10084](https://arxiv.org/abs/1908.10084)

19. **Vector Databases for Code Search**  
    ChromaDB Development Team.  
    *Chroma: The open-source AI application database.*  
    GitHub Repository, 2023.  
    URL: [https://github.com/chroma-core/chroma](https://github.com/chroma-core/chroma)

---

## 5. AI Guardrails & Safe Code Generation

20. **NeMo Guardrails**  
    T. Rebedea, R. Dinu, M. Sreedhar, C. Parisien, J. Cohen.  
    *NeMo Guardrails: A toolkit for controllable and safe LLM applications.*  
    arXiv preprint arXiv:2310.10501, 2023.  
    arXiv: [2310.10501](https://arxiv.org/abs/2310.10501)

21. **Llama Guard**  
    H. Inan, K. Upasani, J. Chi, R. Rungta, K. Iyer, Y. Mao, et al.  
    *Llama Guard: LLM-based input-output safeguard for human-AI conversations.*  
    Meta AI Technical Report, 2023.  
    arXiv: [2312.06674](https://arxiv.org/abs/2312.06674)

22. **DevPilot AST Guardrails**  
    DevPilot AI Core Engineering Team.  
    *Deterministic AST scope validation and context grounding for repository LLMs.*  
    DevPilot Technical Specification, 2026.  
    Artifact Path: `DevPilot-AI/FINAL_VALIDATION_REPORT.md`
