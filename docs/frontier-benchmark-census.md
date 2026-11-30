# Frontier benchmark census and workflow design

Research snapshot on 30 November 2026. This is a representative census of named evaluations reported by frontier developers and evaluations that shaped their current practice. It covers five current developer disclosure sets, a historical reference set, official benchmark sources, and the formats BenchmarkAnything can borrow for authorized workflows. The evaluation protocol matters at least as much as the dataset name. No benchmark assets were imported, no reference scores were reproduced, and no third-party harnesses were executed for this census.

## Evidence from frontier disclosures

| Developer and dated disclosure | What it reports | Implication for BenchmarkAnything |
| --- | --- | --- |
| OpenAI, GPT-6.2 Astra and Sol, November 17 | Agents’ Last Exam, FrontierCode 2.0, LifeVal, Harvey LAB-AA v1.1, AA-AnalystAgent and an internal GDPval v2. It explicitly attributes a Claude comparison on Terminal-Bench-Science 0.1 to Artificial Analysis’ mini-swe-agent setup and also names Anthropic’s Claude Code result. | Preserve who ran a result, exact harness, benchmark revision, effort, cost basis, and excluded or fallback runs. An internal result can inform design while its held-back task data remains unavailable for independent replay. [OpenAI release][openai-62] · [OpenAI research index][openai-index] |
| Anthropic, Claude Fable 5.2 and Mythos 5.2, November 9 | FrontierCode 2.0, FrontierSWE v2, AutomationBench, WANDR with relaxed scoring, OSWorld 2.1 offline with partial credit, AA-Briefcase v1.1 (both rubric and Elo), Remote Labor Index and tools-enabled HLE. It reports Chartography without tools. | Snapshot exact scoring mode and tool availability. Store distinct rubric, ranking, and binary pass results. The system-card listing and published comparison are separate evidence records. [Anthropic release][claude-release] · [Fable performance disclosure][claude-fable] · [System cards][claude-cards] |
| Google DeepMind, Gemini 4 Carbon, November 10, and Gemini 4 Neon, November 18 | The Carbon and Neon disclosures include different versions and slices. Neon sources Terminal-Bench 4.1, CursorBench 4.1, FrontierCode 2.0, AutomationBench, and HLE-Diamond figures externally. It reports its own Agents’ Last Exam v1.1, Chartography, LVBench, GraphWalks, and certain other runs. Its methodology distinguishes provider and Mini-SWE harnesses, frame budgets, a five-hour Agents’ Last Exam window, and averaged rewards where applicable. | Keep a result’s actual execution owner distinct from the model vendor that republishes it. Benchmark, model, harness, resources, mode, and metric each get their own identity. [Model-card index][gemini-cards] · [Carbon card][gemini-carbon] · [Neon card][gemini-neon] · [Neon methodology][gemini-method] |
| DeepSeek AI, V4.1-Flash-1017, October 17 checkpoint | Publishes benchmark results for Terminal-Bench 4.0, DeepSWE v1.1, HLE, ProgramBench, Automation-Bench v1.0.6, Agents’ Last Exam, Apex Bench v1.1, Chartography, BabyVision, and ZeroBench. It identifies distinct Claude Code and Mini-SWE-V2 harnesses for two coding rows, and denotes text-only HLE separately. | Alias or model-family names are inadequate identifiers. Preserve the model snapshot, prompt and reasoning settings, and source methodology. Record modality and rubric variants as separate runs. [Developer model card][deepseek] · [Model repository history][deepseek-history] |
| Mistral AI, Large 4 preview, October 6 | Reports DeepSWE v1.1, SWE Atlas QnA, Terminal-Bench 4.0, AutomationBench, AA-Briefcase, ChartQAPro, SciCode-Verified, Finch, Finance Agent v2, and Harvey’s Legal Agent Benchmark. Its description attributes some knowledge-work results to external tests and describes a separate blind human coding-quality study. | Preserve evaluator identity and explicit reviewer blinding. Finance, legal, and document outputs need artifact parsers, source attribution and weighted criteria rather than one answer string. [Mistral announcement][mistral] |

In the current disclosures, Terminal-Bench, FrontierCode, Agents’ Last Exam, AutomationBench, Chartography, and HLE recur across providers. That is adoption evidence. It supplies neither a leaderboard under shared conditions nor a license to import datasets, internal tasks, company traces, references, or score artifacts.

A controlled comparison has a simple eligibility rule. Match the workload version and accepted case inventory, environment, tool surface and harness, model snapshot and inference settings, time and token constraints, scoring policy and retry rules. Verify lineage when results are redistributed. Observational comparisons can still show the observed configurations when the report marks the differences. Gemini 4 Neon’s card reports SWE-sweep under separate provider and mini-swe conditions. AA-AnalystAgent separately publishes pass@1, pass@5 and pass^5. That last metric counts tasks solved on all five attempts, which is different from solving any of five attempts. [Neon methodology][gemini-method] · [AA-AnalystAgent][aa-analyst]

## Representative benchmark inventory

The last column gives a transferable requirement for our own authorized workload. It is a design inference, independent of implementation status. A named variant applies best with its original protocol.

### Repositories, terminals and research artifacts

| Benchmark | Observed evaluation design and reported use | Transferable requirement |
| --- | --- | --- |
| Terminal-Bench 4.1 | Current Terminal-Bench leaderboard revision, with cheating-adjusted accuracy explicitly used in Gemini 4 Neon reporting. DeepSeek still reports 4.0 under its declared harness. [Leaderboard][terminal] · [Neon methodology][gemini-method] · [DeepSeek][deepseek] | Start from an immutable image, reset state per attempt, constrain resources, and keep the post-run verifier separate from the agent. Preserve raw and adjusted scoring identities. |
| FrontierCode 2.0 | Cognition evaluates mergeability from maintainer tasks and uses blocking rubric criteria with a weighted score. OpenAI, Anthropic and DeepMind report it. [Cognition][frontiercode] · [OpenAI][openai-62] · [Anthropic][claude-fable] · [DeepMind][gemini-neon] | Assess ordinary maintenance work with mandatory behavioral tests, maintainability evidence, and independently authored rubrics. Include alternative acceptable edits and frozen snapshots. |
| FrontierSWE v2 | The benchmark author’s v2 update reports 34 ultra-long engineering and research challenges. Anthropic and Gemini 4 Carbon report it separately from FrontierCode. [Benchmark author][frontierswe] · [Anthropic][claude-fable] · [DeepMind][gemini-carbon] | Preserve the benchmark family, version and harness identity. An apparent naming overlap must never normalize two score rows into one. |
| CursorBench 4.1 | DeepMind attributes figures to Cursor and reports its own table under version 4.1. [Cursor][cursor] · [Neon methodology][gemini-method] | Measure a particular IDE/agent context as its own condition. Pin repository state, instruction visibility, and tooling. |
| SWE-bench Verified | Human-validated issue-resolution subset. Earlier documented frontier reporting uses it, including Gemini 3.1 Pro and Claude 4.8. [OpenAI announcement][swe-verified] · [Google][gemini31] · [Anthropic system card][claude48] | Pair issue text and pinned checkout with private regression grading. Check that known defects really fail the verifier and existing functionality still passes. |
| SWE-Bench Pro | Research benchmark explicitly aimed at long-horizon software engineering tasks. Google reports its public subset and Anthropic tracks it separately from Verified. [Authors’ paper][swe-pro] · [Google][gemini31] · [Anthropic system card][claude48] | Record subset and rights by case, and redesign for multi-file work with logs, restart checkpoints, and protected tests. |
| DeepSWE v1.1 | Datacurve documents the revision independently. DeepSeek and Mistral report this version. [Datacurve][deepswe] · [DeepSeek][deepseek] · [Mistral][mistral] | Never overwrite prior ground truth after a verifier update. Preserve method/version and quarantine comparisons that mix revisions. |
| ProgramBench | Reconstructs specified software behavior and measures behavioral parity. DeepSeek reports it. [Meta authors’ paper][program] · [DeepSeek][deepseek] | Apply the pattern to authorized project-owned interfaces. Grade callable behavior across independent inputs and tolerances rather than copying an implementation or interface. |
| PaperBench | OpenAI tests reproduction of AI research through detailed tasks and rubrics. Anthropic cites it in broader evaluation history. [OpenAI][paper] · [Anthropic system card][claude-history] | Capture input data provenance, run commands, expected tables/figures, acceptable statistical deviation and cumulative partial credit. Use benign and authorized replication examples. |
| MLE-bench | OpenAI evaluates ML engineering on Kaggle competitions and Anthropic cites it in broader evaluation history. [OpenAI][mle] · [Anthropic system card][claude-history] | Bind train/validation/test allocations, sample hashes, reviewer identity, compute and time budget, metric, and baseline. Enforce that held-out labels never enter the task input. |
| Terminal-Bench-Science 0.1 | Tagged Harbor release establishes 70 task packages; Google and Anthropic publish distinct harness setups. [Harbor release][terminal-science] · [Neon methodology][gemini-method] · [Anthropic][claude-fable] | Reuse the portable workspace and evaluator layout for benign computational science, such as reversible physical simulation or numerical data analysis. Support tolerance and independently checkable artifacts. |

### Desktop, API and business workflows

| Benchmark | Observed evaluation design and reported use | Transferable requirement |
| --- | --- | --- |
| Agents’ Last Exam v1.1 | UC Berkeley RDI’s benchmark targets realistic professional workflows. Google describes 122 tasks, a five-hour window, and averaged rubric score for its Neon run. OpenAI discloses exclusions for fallback-model tasks in the cited comparison. [Benchmark owner][agents-exam] · [Paper][agents-paper] · [Neon methodology][gemini-method] · [OpenAI][openai-62] | Store workflow state, allowed tools, terminal artifact, duration, partial-credit criteria and provenance for each fallback. Preserve intermediate evidence and report failures independently of business quality. |
| AutomationBench | Zapier benchmarks connected-app workflows. It recurs in Anthropic, Google, DeepSeek and Mistral reporting. [Zapier][automation] · [Anthropic][claude-fable] · [Google][gemini-neon] · [DeepSeek][deepseek] · [Mistral][mistral] | Use resettable synthetic app tenants with a virtual clock and typed app-level actions. Check target state, scope guards, exactly-once effects, and forbidden writes. |
| OSWorld 2.1 | Versioned desktop tasks use operating-system environments. Anthropic reports offline partial scoring; Carbon reports an offline subset. [OSWorld releases][osworld] · [Anthropic][claude-fable] · [Google][gemini-carbon] | A replayable VM profile needs a desktop build, local application fixtures, action modality, and assertions on persistent output. Save visual evidence separately from score. |
| τ²-bench | Sierra’s simulated user and agent share a tool-mediated environment. Google’s Gemini 3.1 Pro and OpenAI’s GPT-5.5 publish domain and prompt conditions. [Sierra project][tau] · [Google][gemini31] · [OpenAI][openai55] | Test permissions, order requirements, identity verification and completed state transitions. Hold user simulator identity, tool rules and application state constant. |
| MCP Atlas | Scale’s benchmark studies completing tasks with real MCP tool surfaces. Gemini 3.1 Pro and GPT-5.5 report it, and OpenAI notes an evaluation update. [Scale][mcp-atlas] · [Google][gemini31] · [OpenAI][openai55] | Bind tool names and schemas, action results and permission scope. Run benign workflows on controlled replicas when service state or third-party rights are variable. |
| Vending-Bench 2 | Andon Labs measures an agent’s year-long simulated business outcome. DeepMind reports the terminal balance. [Andon Labs][vending] · [Google][gemini-carbon] | Support a simulated clock, checkpoint and reset, constrained action space, end-state score, and accounting ledger. Preserve constraints and failure paths alongside reward. |
| GDPval and GDPval-AA v2.1 | OpenAI’s original occupational-work benchmark and Artificial Analysis’ rating implementation use distinct scoring systems. OpenAI’s internally disclosed GDPval v2 is another distinct tier. Anthropic discusses the AA version in its Opus 5.5 release. [OpenAI benchmark][gdp] · [AA method][aa-method] · [Anthropic][claude-opus] · [OpenAI GPT-6.2][openai-62] | Grade supported deliverables with a criterion-level rubric tied to snapshots and evidence. Report pairwise preference/rating separately from task correctness. |
| AA-Briefcase v1.1 | Anthropic publishes rubric and Elo results. Mistral reports Elo for professional deliverables. [Anthropic][claude-fable] · [Mistral][mistral] | Capture input and submitted artifact formats, output requirements, polish versus correctness, judge version, and pairwise sample identities. |
| APEX-Agents 1.1 | Mercor’s 1.1 revision hardens tasks and stops rewarding noncommittal answers. DeepSeek and Google report related APEX benchmark variants. [Mercor][apex] · [DeepSeek][deepseek] · [Google][gemini31] | Draft plausible and meaningful partial outputs, require a decision when the task does, and audit reference validity before promoting any revised scorer. |
| Harvey LAB-AA v1.1 | Harvey publishes the original legal agent benchmark. OpenAI describes the AA variant’s stricter headline pass condition; Mistral lists the original family. [Harvey][harvey] · [OpenAI][openai-62] · [Mistral][mistral] | For authorized or fictional professional assignments, grade factual grounding, compliance with required criteria, source pointers and critical errors. A polished unsupported conclusion should fail critical correctness. |
| Finch / FinWorkBench | Finance and accounting workflow evaluation centered on spreadsheet editing, reported by Mistral. [Finch project][finch] · [Mistral][mistral] | Compare cells, formulas, totals, unchanged tabs, and required formatting as separate checks. Define numeric tolerances and recalculate with a pinned engine. |
| AA-AnalystAgent | Artificial Analysis runs each private quantitative study question five times and separately reports any-attempt and all-attempt success. OpenAI reports the all-five measure. [Benchmark owner][aa-analyst] · [OpenAI][openai-62] | Preserve repeated attempt identities and group uncertainty by task. Separate evidence extraction, numeric derivation and final response, and report consistency alongside success on any attempt. |
| LifeVal | OpenAI evaluates personalized everyday work using mocked online environments and notes residual drift for changing web data. [Authors’ paper][lifeval] · [OpenAI][openai-62] | Model preferences and source snapshots explicitly. Use offline sandbox or frozen replay for comparability, and identify any live lookup as a source of drift. |

### Search, quantitative reasoning and multimodal inputs

| Benchmark | Observed evaluation design and reported use | Transferable requirement |
| --- | --- | --- |
| BrowseComp | OpenAI’s search benchmark uses hard questions with short answers. Google and Anthropic report distinct browsing setups. [OpenAI][browsecomp] · [Google][gemini31] · [Anthropic system card][claude48] | Bind the question, trusted source snapshot, answer equivalences, allowed search environment and time budget. Score evidence retrieval separately when provenance is part of the construct. |
| WANDR | Perplexity measures wide and deep data collection. Anthropic reports a relaxed score and discloses an offline tool configuration that differs from Perplexity’s setup. [Perplexity][wandr] · [Anthropic][claude-fable] · [Opus configuration][claude-opus] | Separate per-field accuracy, completeness, evidence links, duplicates and abstentions. Frozen sources and fact timestamps enable reruns. |
| Humanity’s Last Exam and HLE-Diamond | The creators publish a distinct 1,000-question Diamond subset. Google reports Diamond through Artificial Analysis. Anthropic and DeepSeek report HLE under explicit tools or modality variants. [Benchmark owner][hle] · [Diamond release][diamond] · [Google][gemini-method] · [Anthropic][claude-fable] · [DeepSeek][deepseek] | Store accepted answers, ambiguity review, modality and modes. A tools-enabled attempt and a closed-book attempt answer different scientific questions. |
| GPQA Diamond | Graduate-level multiple-choice expert questions with curated difficulty. Google and Anthropic document it in prior release suites. [Authors’ paper][gpqa] · [Google][gemini31] · [Anthropic system card][claude48] | Build original benign exam items with expert annotation, plausible distractors, and documented answer variants. Keep selected options and exact scores separate from free-response scoring. |
| ARC-AGI-2 | ARC Prize benchmarks grid transformations. Earlier frontier releases explicitly report the ARC Prize verified condition. [ARC Prize][arc] · [Google][gemini31] · [Anthropic][claude46] | Expose demonstrations and input grids, keep target fixtures hidden, and score output structure exactly under explicit attempt limits. Group related transformation families across splits. |
| FrontierMath Tier 4 v2 | Epoch’s advanced mathematics suite has a distinct version and strict reported condition. OpenAI reports it in the GPT-5.6 release. [Epoch AI][frontiermath] · [OpenAI][openai56] | Use exact numeric/symbolic values where possible and register an evaluator for proofs separately. Withhold hidden solution derivations and track computational verification limits. |
| GraphWalks | OpenAI publishes BFS and parent-query variants. Gemini 4 Neon reports the long-context slice and BFS F1. [OpenAI dataset][graph] · [Google][gemini-method] | Record sequence length, tokenization method, graph-generator version and split. Score sets/F1 with formal duplicate, ambiguity and empty-set rules. |
| Chartography | Surge AI collects specialized professional charts and has several independent domain experts verify the questions. Google and Anthropic report no-tool results; DeepSeek reports tool-enabled results. [Surge paper][charts] · [Google][gemini-method] · [Anthropic][claude-fable] · [DeepSeek][deepseek] | Bind image bytes, render settings, units, numeric tolerance and evidence regions. Include chart views where pure text leakage cannot substitute for vision. |
| ChartQAPro | Anthropic and Mistral report this chart-related benchmark independently of Chartography. [Benchmark paper][chartqa] · [Anthropic system card][claude48] · [Mistral][mistral] | Keep visual task families separate when answer type, allowed calculators, chart assets, or scoring differs. |
| MMMU-Pro | The authors publish visual reasoning test variants with different presentation choices. Gemini 3.1 Pro and GPT-5.5 distinguish settings. [Authors’ paper][mmmu] · [Google][gemini31] · [OpenAI][openai55] | Preserve all input images and option-order rules. Select standard and vision-only variants explicitly. |
| LVBench | Evaluates reasoning over extended video. Gemini 4 Neon’s methodology states differing frame constraints for compared models. [Project][lvbench] · [Google][gemini-method] | Record source file, timestamps, preprocessing and frame selection. A video benchmark requires a media adapter even if the final score is exact answer or choice matching. |

Several model cards also track security and biological-risk evaluation. This census treats that as risk-reporting context. The implementation path is ordinary software correctness, benign workflow policy compliance, data transformation, and safe rejection or abstention. Model disclosures about high-risk evaluations do not imply that their tasks should be cloned, imported, generated, or operationalized here.

## Historical anchors that still matter

Earlier frontier disclosures document benchmarks that remain useful as simple diagnostics, baselines, or contamination exercises. They often separate capabilities more cleanly than an ambitious agent task, while measuring a narrower construct. Compare the model’s older disclosed settings only with like-for-like reproductions.

| Benchmark | Evidence of use | Design observation |
| --- | --- | --- |
| MMLU and MMLU-Pro | GPT-4’s technical report includes MMLU. Qwen2 names and reports both MMLU variants with specified few-shot conditions. [GPT-4 report][gpt4] · [Alibaba Qwen2][qwen2] · [MMLU-Pro authors][mmlu-pro] | Keep variants and few-shot prompts explicit. Score accuracy by subject and support benchmark revisions without mixing scores. |
| BIG-Bench Hard and HellaSwag | Qwen2 reports both with different few-shot counts. [Alibaba Qwen2][qwen2] | Refuse comparability when the prompt examples or answer extraction differ. Keep tasks with narrow capabilities visible instead of folding them into an opaque composite score. |
| GSM8K and AIME | OpenAI released GSM8K and separately reported AIME results in its reasoning research. GPT-4 reported GSM8K in its technical report. [GSM8K release][gsm8k] · [GPT-4 report][gpt4] · [OpenAI reasoning research][o1] | Numeric grading requires independent gold, units where applicable, declared accepted formatting, and attempt and aggregation modes. An exact final answer says little about reasoning quality without further checks. |
| HumanEval and LiveCodeBench | OpenAI’s GPT-4 report uses HumanEval. Google’s Gemini 3.1 Pro card separately reports LiveCodeBench Pro Elo, while the underlying LiveCodeBench project publishes its own time-aware evaluation setup. [HumanEval][humaneval] · [GPT-4 report][gpt4] · [LiveCodeBench][livecode] · [Google][gemini31] | Run innocent function submissions in bounded execution environments. Preserve tests, language, dependency and cutoff date. Distinguish a related leaderboard variant from the base implementation. |
| IFEval | GPT-4.1 and Qwen2 report verifiable instruction following. [IFEval paper][ifeval] · [GPT-4.1][gpt41] · [Alibaba Qwen2][qwen2] | Include checks for formatting, length, protected text and structural requirements. Report per-constraint and whole-task adherence separately. |
| SimpleQA and SimpleQA Verified | OpenAI and Anthropic jointly reported SimpleQA in a closed-book condition. DeepMind publishes the separately audited Verified dataset. [Joint evaluation][simpleqa-joint] · [DeepMind benchmark][simpleqa-verified] | Track incorrect responses and abstentions separately. A policy rewarding justified abstention must distinguish a missing answer from an unsupported answer. |

## Workflow conversion requirements

1. **Capture provenance and authority.** Record what the operator is authorized to use, source date, asset and snapshot digests, rights, an immutable record of sanitized workflow notes or traces, and intended data visibility. Live sheets, app accounts and incident logs are sources to transform into synthetic or reviewed snapshots. Import approval and disclosure authorization are distinct.
2. **Define the experiment before the solver.** A task identifies its starting state, user intent, allowed actions, environment profile, resource limits, target state or artifact, forbidden side effects, and known ambiguity. Its draft answers which part of the workflow the score is supposed to measure.
3. **Keep AI assistance evidence-linked.** The AI suggests bounded candidate tasks, expected invariant types, failure modes and ambiguity questions from operator-cleared evidence. Every proposed claim needs a source reference or an explicit hypothesis. Insufficient evidence yields a draft or an abstention, with unresolved questions kept for the owner. Freeze an approved scope before model comparisons.
4. **Separate verifier authority.** A deterministic reference establishes exact structure, numeric tolerance, state transitions or rubric dimensions. Scenario observations can suggest criteria. Operators validate independent witnesses and positive/negative controls. Subjective rubric outputs carry grader identity, rubric version, evidence, uncertainty and disagreements. The execution agent never sees withheld gold materials.
5. **Select the correct runtime.** The existing text-tree runner can represent a bounded workflow when reviewed file snapshots encode all outcomes that matter. Dedicated adapters are necessary for repository/shell execution, stateful application interactions, desktop views, long-video inputs, spreadsheet formula evaluation and external judge rubrics. Retain draft plans for these types without labeling them executable until runtime qualification.
6. **Stress and compare correctly.** Use intervention, negative examples, alternative valid completion paths, and exactly-once or no-op checks where applicable. Split by source/workflow/template identity, record candidate families and approved changes, and freeze time, budget and harness before protected trials. Report suite, environment and oracle versions, attempt and cost accounting, and abstained or excluded runs.
7. **Distinguish reference reuse from implementation parity.** Current package support at the start of this research is versioned text-tree scenarios, local/remote candidate adapters, audits, and reproducible observation ledgers. Priority native extensions are typed Q&A and numeric comparison, declarative artifact or state invariants, and authorized snapshot/replay connectors. Official-suite compatibility requires rights review plus contract tests and verified parity against the named release. This census contains no such endorsement.

## Acceptance ladder for new workflow converters

| Layer | Evidence to request |
| --- | --- |
| Parse and plan | Capture digest, structured source citations, schema validation, rejected malformed or ungrounded proposals, and a visible unresolved-evidence list. |
| Compile | An approved plan produces an immutable task with a separately supplied and independently checked outcome. Unsupported runtime profiles stay visible as drafts. |
| Execute | Positive, no-op, partial, malformed, timeout and unauthorized-side-effect controls exercise the declared profile. Fresh-state and environment digests reproduce, with no production credentials. |
| Evaluate | Agreement with a human-labeled panel, evidence by assertion, a budget and runtime receipt, and separate agent versus infrastructure failure. |
| Compare and improve | Matched configuration and frozen holdout across multiple systems. Output includes denominators, time, cost, reviewer minutes, uncertainty, and false acceptance/rejection when estimable. AI-assisted authoring is useful if a measured study shows reviewer or quality improvements. |

[openai-index]: https://openai.com/research/index/release/
[openai-62]: https://openai.com/index/introducing-gpt-6-2-astra-sol/
[openai55]: https://openai.com/index/introducing-gpt-5-5/
[openai56]: https://openai.com/index/gpt-5-6/
[claude-release]: https://www.anthropic.com/claude-fable-and-mythos-5-2
[claude-fable]: https://www.anthropic.com/claude/fable
[claude-cards]: https://www.anthropic.com/system-cards
[claude-opus]: https://www.anthropic.com/claude-opus-5-5
[claude48]: https://www-cdn.anthropic.com/0f0c97ad20d8005706296bd92aa1c27c6b2f4f61/Claude%20Opus%204.8%20System%20Card.pdf
[claude-history]: https://www-cdn.anthropic.com/c886650a2e96fc0925c805a1a7ca77314ccbf4a6.pdf#page=42
[claude46]: https://www.anthropic.com/news/claude-sonnet-4-6
[gemini-cards]: https://deepmind.google/models/model-cards/
[gemini-carbon]: https://deepmind.google/models/model-cards/gemini-4-carbon/
[gemini-neon]: https://deepmind.google/models/model-cards/gemini-4-neon/
[gemini-method]: https://storage.googleapis.com/deepmind-media/gemini/gemini_4_neon_model_evaluation.pdf
[gemini31]: https://deepmind.google/models/model-cards/gemini-3-1-pro/
[deepseek]: https://huggingface.co/deepseek-ai/DeepSeek-V4.1-Flash-1017
[deepseek-history]: https://huggingface.co/deepseek-ai/DeepSeek-V4.1-Flash-1017/commits/main
[mistral]: https://mistral.ai/news/mistral-large-4/
[terminal]: https://www.tbench.ai/?version=4
[frontiercode]: https://cognition.com/blog/frontier-code-2.0
[cursor]: https://cursor.com/en-US/cursorbench
[swe-verified]: https://openai.com/index/introducing-swe-bench-verified/
[swe-pro]: https://arxiv.org/abs/2509.16941
[deepswe]: https://deepswe.datacurve.ai/blog/deepswe-v1-1
[program]: https://arxiv.org/abs/2605.03546
[paper]: https://openai.com/index/paperbench/
[mle]: https://openai.com/index/mle-bench/
[terminal-science]: https://github.com/harbor-framework/terminal-bench-science/releases/tag/v0.1.0
[agents-exam]: https://agents-last-exam.org/leaderboard
[agents-paper]: https://arxiv.org/abs/2606.05405
[automation]: https://zapier.com/blog/introducing-automationbench/
[osworld]: https://github.com/xlang-ai/OSWorld-V2/releases
[tau]: https://github.com/sierra-research/tau2-bench
[mcp-atlas]: https://labs.scale.com/leaderboard/mcp_atlas
[vending]: https://andonlabs.com/evals/vending-bench-2
[gdp]: https://openai.com/index/gdpval/
[aa-method]: https://artificialanalysis.ai/methodology/intelligence-benchmarking
[apex]: https://www.mercor.com/blog/introducing-apex-agents-1-1/
[harvey]: https://www.harvey.ai/blog/introducing-harveys-legal-agent-benchmark
[finch]: https://github.com/FinWorkBench/Finch
[aa-analyst]: https://artificialanalysis.ai/evaluations/aa-analyst-agent
[lifeval]: https://arxiv.org/abs/2611.06687
[browsecomp]: https://openai.com/index/browsecomp/
[wandr]: https://www.perplexity.ai/en-GB/hub/blog/wandr-benchmark-evaluating-research-agents-that-must-search-wide-and-deep
[hle]: https://lastexam.ai/
[diamond]: https://lastexam.ai/blog/hle-diamond
[gpqa]: https://arxiv.org/abs/2311.12022
[arc]: https://arcprize.org/competitions/2026/arc-agi-2
[frontiermath]: https://epoch.ai/benchmarks/frontiermath-tier-4
[graph]: https://huggingface.co/datasets/openai/graphwalks/blob/main/README.md
[charts]: https://arxiv.org/abs/2608.10677
[chartqa]: https://arxiv.org/abs/2504.05506
[mmmu]: https://arxiv.org/abs/2409.02813
[lvbench]: https://lvbench.github.io/

[frontierswe]: https://www.frontierswe.com/blog/v2
[gpt4]: https://cdn.openai.com/papers/gpt-4.pdf
[gpt41]: https://openai.com/index/gpt-4-1/
[qwen2]: https://qwenlm.github.io/blog/qwen2/
[mmlu-pro]: https://papers.neurips.cc/paper_files/paper/2024/file/ad236edc564f3e3156e1b2feafb99a24-Paper-Datasets_and_Benchmarks_Track.pdf
[gsm8k]: https://openai.com/index/solving-math-word-problems/
[o1]: https://openai.com/index/learning-to-reason-with-llms/
[humaneval]: https://github.com/openai/human-eval
[livecode]: https://github.com/LiveCodeBench/LiveCodeBench
[ifeval]: https://arxiv.org/abs/2311.07911
[simpleqa-joint]: https://openai.com/index/openai-anthropic-safety-evaluation/
[simpleqa-verified]: https://www.kaggle.com/benchmarks/deepmind/simpleqa-verified
