# Related work and originality (A-CHMD-1)

Only works whose bibliographic details were checked against the publisher, arXiv or ACL Anthology are listed. Works
cited in the CHMD paper (MemGPT, Generative Agents, MemoryBank, Mem0, LoCoMo, LongMemEval, RAG, BM25, Lost in the
middle) are not repeated here.

| work | question | input → output | budget | retrieval at use time | optimization | coverage / grounding | time | relation to A-CHMD |
|---|---|---|---|---|---|---|---|---|
| McDonald, ECIR 2007 [1] | multi-document summarization as global inference | sentences → extract | length (knapsack) | no | greedy, knapsack DP, exact ILP; proves NP-hardness | none | none | same family of formulation (knapsack over textual units); A-CHMD adds per-unit representation choices, group set-up costs and a risk term |
| Lin & Bilmes, ACL 2011 [2] | summarization with coverage + diversity | sentences → extract | knapsack constraint | no | submodular, greedy with constant-factor bound | coverage via submodular objective | none | A-CHMD's objective is modular (additive); redundancy is removed upstream by the L2 merge. A submodular variant is an open extension |
| LLMLingua, EMNLP 2023 [3] | compress prompts for cheaper inference | tokens → shorter prompt | token budget (budget controller) | no | small-LM token scoring, iterative | none | none | compresses arbitrary prompts; A-CHMD compresses facts with ownership/negation constraints and never drops part of a fact |
| Zep, arXiv 2501.13956 [4] | agent memory service | messages → temporal knowledge graph | none (retrieval) | yes | — | bi-temporal edges, validity intervals | yes | retrieval-time memory; A-CHMD targets a static text for an assistant without tools. Zep's bi-temporal model is the reference for future temporal versioning |
| A-MEM, NeurIPS 2025 [5] | agent-organized memory | notes with links (Zettelkasten) | none | yes | — | — | — | dynamic memory inside one agent; not a fixed-length export |
| Kamath, Jia & Liang, ACL 2020 [6] | selective QA: when to abstain | QA model + calibrator | — | — | — | — | — | motivates treating wrong answers and abstentions separately (A-CHMD's λ); A-CHMD shapes the *memory*, not the reader's abstention policy |

## What appears to be new (to be confirmed by a fuller search)

Not new: knapsack and ILP formulations for length-limited text selection [1, 2]; temporal fact graphs [4]; abstention-
aware evaluation [6].

Possibly new as a combination (no prior work found in this pass, which is not evidence that none exists):
1. Treating the **portable memory export** between assistants as a budgeted selection problem in which every fact has
   several representations with different risk, and choosing representation and selection jointly (multiple-choice
   knapsack with group set-up costs, solved exactly).
2. A risk term tied to **attribution and polarity preservation** of each representation, with deterministic checks
   that a compressed line keeps the owner and negation of its source fact.
3. The evaluation protocol (exact loss decomposition, penalised score, pre-registered held-out replications with public
   timestamps) applied to memory migration.

## Unresolved questions for a dedicated literature search
- Prior work on exporting or migrating user memory between assistants (data portability of LLM memory).
- Multiple-choice knapsack with set-up costs in summarization or prompt construction.
- Risk-aware or abstention-aware context selection for RAG.
- Systems that check ownership ("whose attribute is this") when compressing personal facts.

## References
[1] R. McDonald. A Study of Global Inference Algorithms in Multi-Document Summarization. ECIR 2007, LNCS 4425,
    pp. 557–564. doi:10.1007/978-3-540-71496-5_51.
[2] H. Lin, J. Bilmes. A Class of Submodular Functions for Document Summarization. ACL-HLT 2011, pp. 510–520.
    https://aclanthology.org/P11-1052/
[3] H. Jiang, Q. Wu, C.-Y. Lin, Y. Yang, L. Qiu. LLMLingua: Compressing Prompts for Accelerated Inference of Large
    Language Models. EMNLP 2023, pp. 13358–13376. doi:10.18653/v1/2023.emnlp-main.825.
[4] P. Rasmussen, P. Paliychuk, T. Beauvais, J. Ryan, D. Chalef. Zep: A Temporal Knowledge Graph Architecture for Agent
    Memory. arXiv:2501.13956, 2025.
[5] W. Xu, Z. Liang, K. Mei, H. Gao, J. Tan, Y. Zhang. A-MEM: Agentic Memory for LLM Agents. NeurIPS 2025;
    arXiv:2502.12110.
[6] A. Kamath, R. Jia, P. Liang. Selective Question Answering under Domain Shift. ACL 2020, pp. 5684–5696.
    doi:10.18653/v1/2020.acl-main.503.

## Search pass for A-CHMD-2 (2026-12-01): candidates found, not yet read or verified

Found by two web searches; listed so a reader can check them. None is cited as support for any claim until its
bibliographic details and content have been read.

* MacPaw AI&Research, "Portable Memory" (open standard proposal for moving assistant memory between vendors):
  https://research.macpaw.com/publications/portable-memory/portable-memory.pdf — closest to the migration problem; a
  file format with manifests and deletion, not a budgeted distillation method.
* PC-SubMax: prompt compression as regularized submodular maximization under a knapsack constraint,
  https://arxiv.org/pdf/2609.32474 — sentence selection, no per-unit representation choice.
* Knapsack-constrained context selection for generation, ACL Findings 2026, https://aclanthology.org/2026.findings-acl.2114.pdf
* Decision-aware memory cards for tool-using agents, https://arxiv.org/pdf/2606.08151
* First-chunk selection for tool responses (greedy knapsack), https://arxiv.org/pdf/2608.26130
* A multiple-choice knapsack for compressing model weights (formulation only), https://arxiv.org/pdf/2604.09595

Search result in one sentence: no paper found that combines per-fact representation choice (multiple-choice knapsack
with set-up costs) with attribution-preserving checks for a portable personal memory; this is not evidence that none
exists.
