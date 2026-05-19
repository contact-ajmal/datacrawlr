import type {
  Citation,
  Collection,
  Curator,
  Dataset,
  GraphEdge,
  GraphNode,
  SchemaField,
  SearchFilters,
  SearchResponse,
  SearchResult,
} from "./types"

const KB = 1024
const MB = KB * 1024
const GB = MB * 1024
const TB = GB * 1024

const taxiSchema: SchemaField[] = [
  { name: "trip_id", type: "string", description: "Unique trip identifier" },
  { name: "pickup_datetime", type: "timestamp", description: "Pickup time in NYC local" },
  { name: "dropoff_datetime", type: "timestamp", description: "Dropoff time in NYC local" },
  { name: "passenger_count", type: "int", nullable: true },
  { name: "trip_distance_miles", type: "float" },
  { name: "pickup_zone", type: "string", description: "TLC taxi zone name" },
  { name: "dropoff_zone", type: "string" },
  { name: "fare_amount_usd", type: "float" },
  { name: "tip_amount_usd", type: "float", nullable: true },
  { name: "total_amount_usd", type: "float" },
  { name: "payment_type", type: "enum<cash,card,nopayment>" },
  { name: "vendor_id", type: "string" },
]

const creditSchema: SchemaField[] = [
  { name: "applicant_id", type: "string" },
  { name: "age_bucket", type: "enum<18-25,26-35,36-50,51-65,65+>" },
  { name: "income_bracket", type: "string", description: "Synthetic income bracket — not real" },
  { name: "employment_years", type: "float", nullable: true },
  { name: "credit_history_months", type: "int" },
  { name: "open_credit_lines", type: "int" },
  { name: "loan_amount_usd", type: "float" },
  { name: "loan_purpose", type: "enum<auto,home,personal,business,education>" },
  { name: "default_within_24mo", type: "bool", description: "Target label" },
  { name: "synth_seed", type: "int", description: "Generator seed for reproducibility" },
]

const energySchema: SchemaField[] = [
  { name: "household_id", type: "string" },
  { name: "timestamp", type: "timestamp" },
  { name: "kwh_consumed", type: "float" },
  { name: "outdoor_temp_c", type: "float", nullable: true },
  { name: "indoor_temp_c", type: "float", nullable: true },
  { name: "occupancy_count", type: "int", nullable: true },
  { name: "appliance_id", type: "string", nullable: true },
  { name: "tariff_band", type: "enum<peak,offpeak,shoulder>" },
]

const flightSchema: SchemaField[] = [
  { name: "flight_id", type: "string" },
  { name: "carrier", type: "string" },
  { name: "origin_iata", type: "string" },
  { name: "destination_iata", type: "string" },
  { name: "scheduled_departure", type: "timestamp" },
  { name: "actual_departure", type: "timestamp", nullable: true },
  { name: "delay_minutes", type: "int" },
  { name: "cancellation_reason", type: "enum<weather,carrier,nas,security,none>" },
  { name: "distance_miles", type: "int" },
  { name: "aircraft_type", type: "string" },
]

const stackoverflowSchema: SchemaField[] = [
  { name: "question_id", type: "string" },
  { name: "question_title", type: "string" },
  { name: "question_body", type: "markdown" },
  { name: "accepted_answer_body", type: "markdown" },
  { name: "tags", type: "list<string>" },
  { name: "language", type: "string", description: "Inferred programming language" },
  { name: "score_question", type: "int" },
  { name: "score_answer", type: "int" },
  { name: "code_blocks", type: "list<string>", description: "Extracted fenced code blocks" },
]

const arxivSchema: SchemaField[] = [
  { name: "arxiv_id", type: "string" },
  { name: "title", type: "string" },
  { name: "abstract", type: "string" },
  { name: "authors", type: "list<string>" },
  { name: "primary_category", type: "string" },
  { name: "categories", type: "list<string>" },
  { name: "submitted", type: "date" },
  { name: "updated", type: "date" },
  { name: "doi", type: "string", nullable: true },
]

const librispeechSchema: SchemaField[] = [
  { name: "utterance_id", type: "string" },
  { name: "speaker_id", type: "string" },
  { name: "audio_path", type: "string" },
  { name: "transcript", type: "string" },
  { name: "duration_seconds", type: "float" },
  { name: "sample_rate", type: "int" },
  { name: "snr_db", type: "float", description: "Estimated signal-to-noise ratio" },
  { name: "split", type: "enum<train,dev,test>" },
]

const codesearchSchema: SchemaField[] = [
  { name: "func_name", type: "string" },
  { name: "language", type: "enum<python,javascript,java,go,php,ruby>" },
  { name: "code", type: "string" },
  { name: "docstring", type: "string", nullable: true },
  { name: "repo", type: "string" },
  { name: "path", type: "string" },
  { name: "license", type: "string" },
  { name: "stars", type: "int" },
]

const scienceQASchema: SchemaField[] = [
  { name: "question_id", type: "string" },
  { name: "question", type: "string" },
  { name: "image_path", type: "string", nullable: true },
  { name: "choices", type: "list<string>" },
  { name: "answer_idx", type: "int" },
  { name: "subject", type: "enum<biology,physics,chemistry,earth-science,economics>" },
  { name: "grade", type: "string" },
  { name: "lecture", type: "string", nullable: true },
  { name: "solution_explanation", type: "string", nullable: true },
]

const wikitextCitations: Citation[] = [
  {
    title: "Pointer Sentinel Mixture Models",
    authors: ["Stephen Merity", "Caiming Xiong", "James Bradbury", "Richard Socher"],
    venue: "ICLR",
    year: 2017,
    url: "https://arxiv.org/abs/1609.07843",
  },
  {
    title: "Regularizing and Optimizing LSTM Language Models",
    authors: ["Stephen Merity", "Nitish Shirish Keskar", "Richard Socher"],
    venue: "ICLR",
    year: 2018,
    url: "https://arxiv.org/abs/1708.02182",
  },
  {
    title: "Language Modeling with Gated Convolutional Networks",
    authors: ["Yann Dauphin", "Angela Fan", "Michael Auli", "David Grangier"],
    venue: "ICML",
    year: 2017,
    url: "https://arxiv.org/abs/1612.08083",
  },
  {
    title: "Re-evaluating WikiText-103 in the Era of Modern LLMs",
    authors: ["A. Patel", "M. Lin", "S. Choudhury"],
    venue: "EMNLP Findings",
    year: 2024,
    url: "https://example.org/papers/wikitext-revisit-2024",
  },
]

const openwebmathCitations: Citation[] = [
  {
    title: "OpenWebMath: An Open Dataset of High-Quality Mathematical Web Text",
    authors: ["K. Paster", "M. Dos Santos", "Z. Azerbayev", "J. Ba"],
    venue: "ICLR",
    year: 2024,
    url: "https://arxiv.org/abs/2310.06786",
  },
  {
    title: "Llemma: An Open Language Model for Mathematics",
    authors: ["Z. Azerbayev", "H. Schoelkopf", "K. Paster"],
    venue: "ICLR",
    year: 2024,
    url: "https://arxiv.org/abs/2310.10631",
  },
  {
    title: "Continued Pretraining on Math: Practical Recipes",
    authors: ["L. Romero", "T. Nakamura"],
    venue: "Workshop on Math AI",
    year: 2025,
    url: "https://example.org/papers/math-pretrain-2025",
  },
]

const librispeechCitations: Citation[] = [
  {
    title: "LibriSpeech: An ASR Corpus Based on Public Domain Audio Books",
    authors: ["V. Panayotov", "G. Chen", "D. Povey", "S. Khudanpur"],
    venue: "ICASSP",
    year: 2015,
    url: "https://www.openslr.org/12/",
  },
  {
    title: "Conformer: Convolution-augmented Transformer for Speech Recognition",
    authors: ["A. Gulati", "J. Qin", "C.-C. Chiu", "N. Parmar"],
    venue: "Interspeech",
    year: 2020,
    url: "https://arxiv.org/abs/2005.08100",
  },
  {
    title: "Whisper: Robust Speech Recognition via Large-Scale Weak Supervision",
    authors: ["A. Radford", "J. W. Kim", "T. Xu", "G. Brockman"],
    venue: "OpenAI",
    year: 2022,
    url: "https://arxiv.org/abs/2212.04356",
  },
  {
    title: "Re-cleaning LibriSpeech: Aligned Transcripts and Noise Estimates",
    authors: ["P. Voss", "R. Garcia"],
    venue: "Interspeech",
    year: 2024,
    url: "https://example.org/papers/librispeech-clean-2024",
  },
]

const audiosetCitations: Citation[] = [
  {
    title: "Audio Set: An ontology and human-labeled dataset for audio events",
    authors: ["J. Gemmeke", "D. Ellis", "D. Freedman"],
    venue: "ICASSP",
    year: 2017,
    url: "https://research.google.com/audioset/",
  },
  {
    title: "PANNs: Large-Scale Pretrained Audio Neural Networks",
    authors: ["Q. Kong", "Y. Cao", "T. Iqbal"],
    venue: "TASLP",
    year: 2020,
    url: "https://arxiv.org/abs/1912.10211",
  },
  {
    title: "AudioSet Strong: Re-balancing the Tail",
    authors: ["S. Hershey", "A. Chaudhuri"],
    venue: "ICASSP",
    year: 2024,
    url: "https://example.org/papers/audioset-strong-2024",
  },
]

const laionCitations: Citation[] = [
  {
    title: "LAION-5B: An Open Large-Scale Dataset for Training Next Generation Image-Text Models",
    authors: ["C. Schuhmann", "R. Beaumont", "R. Vencu"],
    venue: "NeurIPS",
    year: 2022,
    url: "https://arxiv.org/abs/2210.08402",
  },
  {
    title: "Stable Diffusion: High-Resolution Image Synthesis with Latent Diffusion",
    authors: ["R. Rombach", "A. Blattmann", "D. Lorenz"],
    venue: "CVPR",
    year: 2022,
    url: "https://arxiv.org/abs/2112.10752",
  },
  {
    title: "Curating Web-Scale Image-Text Pairs for Safer Training",
    authors: ["D. Birhane", "V. Prabhu"],
    venue: "FAccT",
    year: 2023,
    url: "https://example.org/papers/curated-image-text",
  },
  {
    title: "LAION-Curated-EN: A Filtered English Subset",
    authors: ["E. Tanaka", "M. Owens"],
    venue: "Workshop on Open Data",
    year: 2025,
    url: "https://example.org/papers/laion-curated-en",
  },
]

const kineticsCitations: Citation[] = [
  {
    title: "The Kinetics Human Action Video Dataset",
    authors: ["W. Kay", "J. Carreira", "K. Simonyan"],
    venue: "arXiv",
    year: 2017,
    url: "https://arxiv.org/abs/1705.06950",
  },
  {
    title: "Quo Vadis, Action Recognition? A New Model and the Kinetics Dataset",
    authors: ["J. Carreira", "A. Zisserman"],
    venue: "CVPR",
    year: 2017,
    url: "https://arxiv.org/abs/1705.07750",
  },
  {
    title: "VideoMAE: Masked Autoencoders for Self-Supervised Video Pre-Training",
    authors: ["Z. Tong", "Y. Song", "J. Wang", "L. Wang"],
    venue: "NeurIPS",
    year: 2022,
    url: "https://arxiv.org/abs/2203.12602",
  },
]

const scienceQACitations: Citation[] = [
  {
    title: "Learn to Explain: Multimodal Reasoning via Thought Chains for Science Question Answering",
    authors: ["P. Lu", "S. Mishra", "T. Xia", "L. Qiu"],
    venue: "NeurIPS",
    year: 2022,
    url: "https://arxiv.org/abs/2209.09513",
  },
  {
    title: "Multimodal Chain-of-Thought Reasoning in Language Models",
    authors: ["Z. Zhang", "A. Zhang", "M. Li"],
    venue: "TMLR",
    year: 2023,
    url: "https://arxiv.org/abs/2302.00923",
  },
  {
    title: "ScienceQA-Multimodal v2: Diagram-Aware Splits",
    authors: ["H. Naidu", "F. Li"],
    venue: "EMNLP",
    year: 2024,
    url: "https://example.org/papers/scienceqa-v2",
  },
]

const medicalImagenetCitations: Citation[] = [
  {
    title: "MedicalNet: Transfer Learning for 3D Medical Image Analysis",
    authors: ["S. Chen", "K. Ma", "Y. Zheng"],
    venue: "MICCAI",
    year: 2019,
    url: "https://arxiv.org/abs/1904.00625",
  },
  {
    title: "RadImageNet: A Large-Scale Radiologic Dataset for Transfer Learning",
    authors: ["X. Mei", "Z. Liu", "P. Robson"],
    venue: "Radiology: AI",
    year: 2022,
    url: "https://pubs.rsna.org/doi/10.1148/ryai.210315",
  },
  {
    title: "MedicalImageNet-v3: De-identification and Re-balancing Across Modalities",
    authors: ["J. Park", "A. Iyer"],
    venue: "MICCAI",
    year: 2025,
    url: "https://example.org/papers/medicalimagenet-v3",
  },
]

export const datasets: Dataset[] = [
  {
    id: "ds-001",
    slug: "wikitext-103-refined",
    name: "WikiText-103-Refined",
    description: "A re-tokenized, deduplicated take on the classic WikiText-103 long-form prose corpus.",
    longDescription:
      "## Overview\n\nWikiText-103-Refined is a 2024 community re-cut of the original WikiText-103 corpus from Salesforce Research. It preserves the long-form Wikipedia article structure that made the original useful for measuring perplexity on extended context, while patching three known issues: residual HTML escapes in articles 18,000–22,000, duplicated section headers introduced by the original sentence splitter, and inconsistent unicode normalization for diacritics in non-English names.\n\n## Use it for\n\n- Perplexity benchmarks against pre-2023 baselines.\n- Sanity-checking small-to-medium language models on coherent long-form prose.\n- Tokenizer evaluation where stable, well-known text is required.",
    tags: ["language-modeling", "wikipedia", "long-context", "perplexity", "english"],
    modality: "text",
    size: { rows: 1_801_350, bytes: 540 * MB },
    license: "CC-BY-SA-3.0",
    sources: [
      {
        provider: "huggingface",
        url: "https://huggingface.co/datasets/wikitext",
        title: "wikitext on Hugging Face",
      },
      {
        provider: "github",
        url: "https://github.com/example/wikitext-103-refined",
        title: "Refinement scripts",
      },
    ],
    lastUpdated: "2025-11-14",
    popularity: 88,
    quality: 92,
    warnings: [
      {
        level: "info",
        title: "Tokenization drift in articles 18,000–22,000",
        body: "If you're fine-tuning a sentencepiece model, expect ~2% token-count drift compared to the original 2016 release in this article range. Most users will not notice.",
      },
    ],
    aiSummary:
      "WikiText-103-Refined remains the strongest choice for benchmarking small language models on long-form prose, particularly for perplexity comparisons against pre-2023 baselines. The 2024 re-cut fixes the worst HTML and unicode bugs from the original release. Watch for the documented tokenization drift in articles 18,000–22,000 if you're training a sentencepiece model — it's small but reproducible. Avoid if you need anything multilingual or beyond Wikipedia's prose register.",
    citations: wikitextCitations,
    downloads: 412_000,
  },
  {
    id: "ds-002",
    slug: "commoncrawl-curated-2024",
    name: "CommonCrawl-Curated-2024",
    description: "A quality-filtered slice of CommonCrawl with deduplication and toxicity scoring.",
    longDescription:
      "A 4.2 TB English subset of CommonCrawl 2024 snapshots, filtered with a CCNet-style perplexity threshold, MinHash deduplication at the document level, and a per-shard toxicity score for downstream filtering. Released as a series of Parquet shards with stable IDs across the 12 monthly snapshots.",
    tags: ["pretraining", "web", "english", "deduplicated"],
    modality: "text",
    size: { rows: 1_400_000_000, bytes: 4.2 * TB },
    license: "custom",
    sources: [
      {
        provider: "huggingface",
        url: "https://huggingface.co/datasets/example/commoncrawl-curated-2024",
        title: "Hugging Face mirror",
      },
    ],
    lastUpdated: "2026-02-08",
    popularity: 95,
    quality: 78,
    warnings: [
      {
        level: "warn",
        title: "License is non-standard",
        body: "Distribution is permitted for research; commercial use requires a per-org agreement. Read the LICENSE file before training a production model.",
      },
      {
        level: "info",
        title: "Toxicity scores are advisory",
        body: "The toxicity field is a model output, not a label. Always re-filter for your downstream policy.",
      },
    ],
    aiSummary:
      "CommonCrawl-Curated-2024 is the most up-to-date open pretraining corpus, with sane defaults for dedup and quality scoring already applied. Use it as a base for general LLM pretraining when you need recent web coverage and don't want to redo CCNet-style filtering yourself. The custom license blocks commercial use without a separate agreement, which is the main reason teams pick a more permissive alternative. Treat the toxicity scores as a starting point, not a final filter.",
    downloads: 1_800_000,
  },
  {
    id: "ds-003",
    slug: "openwebmath-plus",
    name: "OpenWebMath-Plus",
    description: "An expanded math-rich web corpus with LaTeX preserved and theorem boundaries marked.",
    longDescription:
      "OpenWebMath-Plus extends the original OpenWebMath release with 1.6× more documents drawn from arxiv mirrors, math StackExchange, and curated lecture notes. LaTeX is preserved verbatim; section and theorem boundaries are tagged so models can learn structural cues.",
    tags: ["math", "latex", "pretraining", "stem"],
    modality: "text",
    size: { rows: 21_400_000, bytes: 64 * GB },
    license: "ODC-BY-1.0",
    sources: [
      {
        provider: "huggingface",
        url: "https://huggingface.co/datasets/example/openwebmath-plus",
        title: "Hugging Face mirror",
      },
      {
        provider: "paper",
        url: "https://arxiv.org/abs/2310.06786",
        title: "Original OpenWebMath paper",
      },
    ],
    lastUpdated: "2025-12-02",
    popularity: 82,
    quality: 90,
    warnings: [
      {
        level: "info",
        title: "LaTeX is verbatim, not normalized",
        body: "Macros and custom \\newcommand definitions are preserved as-is. Normalize at training time if your model can't handle expanded macros.",
      },
    ],
    aiSummary:
      "OpenWebMath-Plus is the obvious pick when you're doing continued pretraining for math or scientific reasoning and need clean LaTeX in context. It's noticeably better than naive CommonCrawl filtering for this domain because theorem and section boundaries are tagged. The verbatim LaTeX is a feature for capable models and a footgun for smaller ones — normalize macros if your tokenizer can't handle them. Pair with a general corpus to avoid catastrophic forgetting.",
    citations: openwebmathCitations,
    downloads: 96_000,
  },
  {
    id: "ds-004",
    slug: "stackoverflow-code-pairs",
    name: "StackOverflow-Code-Pairs",
    description: "Question-answer pairs from StackOverflow with code blocks extracted and language-tagged.",
    longDescription:
      "A 6M-row dataset of accepted StackOverflow Q&A pairs across the top 12 programming languages, with fenced code blocks extracted into their own field and language inferred via tree-sitter. Useful for training code-explanation, bug-fix, and dual-encoder retrieval models.",
    tags: ["code", "qa", "stackoverflow", "retrieval"],
    modality: "text",
    size: { rows: 6_400_000, bytes: 18 * GB },
    license: "CC-BY-SA-4.0",
    sources: [
      {
        provider: "huggingface",
        url: "https://huggingface.co/datasets/example/stackoverflow-code-pairs",
        title: "Hugging Face mirror",
      },
    ],
    lastUpdated: "2026-01-21",
    popularity: 79,
    quality: 84,
    warnings: [
      {
        level: "warn",
        title: "Share-Alike license",
        body: "Outputs of models trained on this data may inherit the share-alike obligation depending on your jurisdiction. Check with legal before commercial deployment.",
      },
    ],
    aiSummary:
      "StackOverflow-Code-Pairs is a strong choice for any code-understanding or QA-style task because the answers are human-curated and the code is already separated from prose. The language inference makes it easy to filter to a single language without writing detection yourself. The CC-BY-SA license is the main commercial blocker — many teams treat it as fine-for-research-only. Don't use it as the *only* code corpus; coverage of newer frameworks is uneven.",
    schema: stackoverflowSchema,
    downloads: 154_000,
  },
  {
    id: "ds-005",
    slug: "arxiv-abstracts-2025",
    name: "ArxivAbstracts-2025",
    description: "All arXiv abstracts through end of 2025, with cleaned LaTeX and citation graph.",
    longDescription:
      "A complete dump of arXiv abstracts and metadata through 2025-12-31. LaTeX in titles and abstracts is preserved; a side-table of citation edges links papers within the dump for graph-based experiments.",
    tags: ["arxiv", "abstracts", "metadata", "scientific"],
    modality: "text",
    size: { rows: 2_780_000, bytes: 6.8 * GB },
    license: "CC0-1.0",
    sources: [
      {
        provider: "huggingface",
        url: "https://huggingface.co/datasets/example/arxiv-abstracts-2025",
        title: "Hugging Face mirror",
      },
      {
        provider: "github",
        url: "https://github.com/example/arxiv-abstracts-2025",
        title: "Build scripts",
      },
    ],
    lastUpdated: "2026-01-04",
    popularity: 74,
    quality: 88,
    warnings: [],
    aiSummary:
      "ArxivAbstracts-2025 is the easiest way to get a complete, recent academic abstract corpus with permissive licensing. CC0 means you can use it for anything, including commercial pretraining. The citation-graph side-table is what makes it interesting for retrieval and recommendation experiments — most arxiv dumps don't include it. The main weakness is that abstracts are short; for deep semantics you'll want full-text papers from a different source.",
    schema: arxivSchema,
    downloads: 88_000,
  },
  {
    id: "ds-006",
    slug: "reddit-dialog-7m",
    name: "RedditDialog-7M",
    description: "7M Reddit comment threads filtered for multi-turn conversational structure.",
    longDescription:
      "Filtered Reddit threads from 2018-2024 with at least three turns, no removed/deleted comments in the chain, and minimum karma thresholds applied per turn. Useful for conversational pretraining and dialogue evaluation.",
    tags: ["dialogue", "reddit", "conversational", "english"],
    modality: "text",
    size: { rows: 7_120_000, bytes: 22 * GB },
    license: "custom",
    sources: [
      {
        provider: "huggingface",
        url: "https://huggingface.co/datasets/example/reddit-dialog-7m",
        title: "Hugging Face mirror",
      },
    ],
    lastUpdated: "2025-09-30",
    popularity: 61,
    quality: 70,
    warnings: [
      {
        level: "danger",
        title: "Reddit content licensing in flux",
        body: "Reddit's API and content licensing terms changed in 2024. Verify your use case is permitted before redistributing or training a public model.",
      },
      {
        level: "warn",
        title: "Toxic and offensive content",
        body: "Despite filtering, Reddit threads contain significant toxic content. Apply downstream safety filtering before using outputs in user-facing products.",
      },
    ],
    aiSummary:
      "RedditDialog-7M is one of the larger open conversational corpora with explicit multi-turn structure, which is hard to get from synthetic data. Use it when you specifically need natural, casual, often-irreverent dialogue patterns. The licensing situation is the dominant concern — train at your own risk and double-check Reddit's current redistribution terms. Always pair with safety filtering downstream; the karma threshold removes the worst content but not all of it.",
    downloads: 41_000,
  },
  {
    id: "ds-007",
    slug: "multilegal-eu",
    name: "MultiLegal-EU",
    description: "Aligned legal documents across 23 EU languages from EUR-Lex and member-state portals.",
    longDescription:
      "A multilingual legal corpus with sentence-aligned documents across 23 EU languages, drawn from EUR-Lex regulations, directives, and case law. Includes document-type tags and CELEX identifiers for cross-referencing.",
    tags: ["legal", "multilingual", "european", "translation"],
    modality: "text",
    size: { rows: 480_000, bytes: 28 * GB },
    license: "CC-BY-4.0",
    sources: [
      {
        provider: "huggingface",
        url: "https://huggingface.co/datasets/example/multilegal-eu",
        title: "Hugging Face mirror",
      },
    ],
    lastUpdated: "2025-10-17",
    popularity: 48,
    quality: 86,
    warnings: [
      {
        level: "info",
        title: "Alignment quality varies by language pair",
        body: "Sentence alignment is high-quality for EN/DE/FR/ES but degrades for low-resource pairs like MT (Maltese). Use language-pair-specific evaluation.",
      },
    ],
    aiSummary:
      "MultiLegal-EU is the go-to corpus for multilingual legal NLP because the alignment is genuinely sentence-level, not just document-level. The legal domain coverage is excellent for European law and weak for everything else, so don't generalize to common-law jurisdictions. Quality is uneven across the long tail of EU languages — benchmark per-pair before trusting cross-lingual transfer numbers. CC-BY-4.0 is friendly enough for commercial use with attribution.",
    downloads: 12_000,
  },
  {
    id: "ds-008",
    slug: "medical-notes-synthetic",
    name: "MedicalNotes-Synthetic",
    description: "Synthetic clinical notes generated from MIMIC-style templates with patient privacy preserved.",
    longDescription:
      "Fully synthetic clinical notes (no real patient data) generated using a templating engine seeded with anonymized MIMIC-IV statistics. Covers admission summaries, progress notes, discharge summaries, and radiology reports across 14 specialties.",
    tags: ["medical", "synthetic", "clinical", "privacy-safe"],
    modality: "text",
    size: { rows: 1_240_000, bytes: 3.1 * GB },
    license: "Apache-2.0",
    sources: [
      {
        provider: "huggingface",
        url: "https://huggingface.co/datasets/example/medical-notes-synthetic",
        title: "Hugging Face mirror",
      },
      {
        provider: "github",
        url: "https://github.com/example/medical-notes-synthetic",
        title: "Generation pipeline",
      },
    ],
    lastUpdated: "2025-08-22",
    popularity: 56,
    quality: 74,
    warnings: [
      {
        level: "warn",
        title: "Synthetic ≠ real-world distribution",
        body: "These notes match aggregate statistics but not the long-tail variability of actual clinical writing. Models trained only on this dataset will fail on real notes.",
      },
      {
        level: "info",
        title: "Not for clinical decision-making",
        body: "Outputs from models trained on this data are not appropriate for any actual medical decision support without rigorous downstream validation.",
      },
    ],
    aiSummary:
      "MedicalNotes-Synthetic is the lowest-friction way to get started on clinical NLP because there's zero PHI risk and the Apache license is unrestricted. Use it for prototyping, schema design, and instruction tuning where the synthetic distribution is good enough. The synthetic-to-real gap is the central caveat: do not benchmark or deploy without validating on real (de-identified) clinical text. Best paired with a small real-data evaluation set.",
    downloads: 18_400,
  },
  {
    id: "ds-009",
    slug: "newsroom-sum-xl",
    name: "NewsroomSum-XL",
    description: "1.4M article-summary pairs from major newsrooms with extractive vs abstractive labels.",
    longDescription:
      "A summarization corpus drawn from 38 major English-language news outlets between 2010 and 2024. Each article-summary pair is scored on an extractiveness axis so you can easily build train/eval splits stratified by summary style.",
    tags: ["summarization", "news", "english", "abstractive"],
    modality: "text",
    size: { rows: 1_400_000, bytes: 8.2 * GB },
    license: "custom",
    sources: [
      {
        provider: "huggingface",
        url: "https://huggingface.co/datasets/example/newsroom-sum-xl",
        title: "Hugging Face mirror",
      },
    ],
    lastUpdated: "2025-06-11",
    popularity: 64,
    quality: 80,
    warnings: [
      {
        level: "warn",
        title: "Per-publisher copyright restrictions",
        body: "Some publishers permit only research use; commercial training requires per-publisher licensing. The metadata field 'commercial_ok' indicates which subset is safe.",
      },
    ],
    aiSummary:
      "NewsroomSum-XL is one of the larger and cleaner summarization datasets, with the unusually useful feature of an extractiveness score per pair. That makes it easy to study the abstractive vs extractive boundary without rolling your own labels. The license is the catch — filter on 'commercial_ok' if you're training anything that ships. Coverage skews to US/UK English and centrist outlets, so don't claim general news summarization without broader evaluation.",
    downloads: 27_000,
  },
  {
    id: "ds-010",
    slug: "codesearchnet-refined",
    name: "CodeSearchNet-Refined",
    description: "A re-cleaned CodeSearchNet with stricter docstring filtering and license verification.",
    longDescription:
      "A refresh of CodeSearchNet across Python, JavaScript, Java, Go, PHP, and Ruby. Docstrings are filtered for length and English-language detection; per-function license is verified against repository-level SPDX where available.",
    tags: ["code", "retrieval", "docstrings", "multilang"],
    modality: "text",
    size: { rows: 5_800_000, bytes: 14 * GB },
    license: "MIT",
    sources: [
      {
        provider: "huggingface",
        url: "https://huggingface.co/datasets/example/codesearchnet-refined",
        title: "Hugging Face mirror",
      },
      {
        provider: "github",
        url: "https://github.com/example/codesearchnet-refined",
        title: "Build pipeline",
      },
    ],
    lastUpdated: "2025-12-19",
    popularity: 71,
    quality: 85,
    warnings: [
      {
        level: "info",
        title: "Per-function license is best-effort",
        body: "Repo-level SPDX is used as the source of truth. Functions in repos without SPDX inherit a 'unknown' license tag — exclude these for commercial training.",
      },
    ],
    aiSummary:
      "CodeSearchNet-Refined is a sensible pick for code-search and docstring-driven retrieval tasks because the docstring filtering removes the worst noise from the original release. The verified per-function license tag is its standout feature — most code corpora ignore licensing entirely. Always exclude 'unknown' license tags before commercial use; that's the difference between defensible and not. Don't expect coverage of newer ecosystems like Rust or Zig.",
    schema: codesearchSchema,
    downloads: 36_000,
  },
  {
    id: "ds-011",
    slug: "medical-imagenet-v3",
    name: "MedicalImageNet-v3",
    description: "Multi-modality medical imaging dataset across CT, MRI, X-ray, and ultrasound.",
    longDescription:
      "A large-scale curated medical imaging dataset spanning four modalities and 14 anatomical regions. v3 adds re-balanced class distributions and improved de-identification (face removal for head CT/MRI, embedded text removal across all modalities).",
    tags: ["medical", "imaging", "ct", "mri", "xray", "ultrasound"],
    modality: "image",
    size: { rows: 2_400_000, bytes: 1.4 * TB },
    license: "CC-BY-NC-4.0",
    sources: [
      {
        provider: "huggingface",
        url: "https://huggingface.co/datasets/example/medical-imagenet-v3",
        title: "Hugging Face mirror",
      },
      {
        provider: "paper",
        url: "https://example.org/papers/medicalimagenet-v3",
        title: "v3 release paper",
      },
    ],
    lastUpdated: "2025-11-30",
    popularity: 72,
    quality: 88,
    warnings: [
      {
        level: "danger",
        title: "Non-commercial license",
        body: "CC-BY-NC-4.0 prohibits commercial use of the data and likely of derived models. Healthcare startups should not use this for production training.",
      },
      {
        level: "info",
        title: "De-identification verified but not guaranteed",
        body: "Best-effort PII removal; unusual edge cases (handwritten annotations on legacy films) may slip through.",
      },
    ],
    aiSummary:
      "MedicalImageNet-v3 is the most comprehensive open multi-modality medical imaging corpus available, and the v3 de-identification work is genuinely improved over earlier releases. It's appropriate for academic research, transfer-learning studies, and pretraining medical foundation models in non-commercial contexts. The CC-BY-NC clause is hard-blocking for most healthcare startups, so plan licensing early. Always validate downstream models on your target distribution; medical imaging shifts hard across institutions.",
    citations: medicalImagenetCitations,
    downloads: 22_400,
  },
  {
    id: "ds-012",
    slug: "openimages-filtered",
    name: "OpenImages-Filtered",
    description: "OpenImages V7 with NSFW and watermark filtering and re-balanced class weights.",
    longDescription:
      "A filtered subset of Google's OpenImages V7. NSFW content is removed via a CLIP-based classifier (validated against a held-out test set); watermarked images are dropped; class weights are re-balanced for long-tail object detection training.",
    tags: ["images", "object-detection", "openimages", "filtered"],
    modality: "image",
    size: { rows: 7_200_000, bytes: 850 * GB },
    license: "CC-BY-2.0",
    sources: [
      {
        provider: "huggingface",
        url: "https://huggingface.co/datasets/example/openimages-filtered",
        title: "Hugging Face mirror",
      },
    ],
    lastUpdated: "2025-07-08",
    popularity: 81,
    quality: 83,
    warnings: [
      {
        level: "info",
        title: "NSFW filter is conservative",
        body: "CLIP-based filtering errs on the side of removal. Expect some artistic and medical content to be filtered alongside actual NSFW.",
      },
    ],
    aiSummary:
      "OpenImages-Filtered is a workhorse for general object detection and image classification when you want broad coverage with most of the NSFW and watermark headache already solved. The CC-BY license is friendly for commercial use as long as you handle attribution. The conservative filtering means it's safer than raw OpenImages but loses some legitimate content; for medical or artistic domains, supplement from elsewhere. Long-tail re-balancing makes it competitive with curated commercial datasets for many tasks.",
    downloads: 134_000,
  },
  {
    id: "ds-013",
    slug: "fashion-mnist-pro",
    name: "FashionMNIST-Pro",
    description: "An extended fashion image dataset at higher resolution with 50 categories.",
    longDescription:
      "A modern reimagining of FashionMNIST: 256x256 RGB images across 50 categories instead of 10, with metadata for color, season, and price tier. Curated from product catalogs of opted-in retailers.",
    tags: ["fashion", "classification", "ecommerce", "highres"],
    modality: "image",
    size: { rows: 580_000, bytes: 64 * GB },
    license: "MIT",
    sources: [
      {
        provider: "kaggle",
        url: "https://kaggle.com/datasets/example/fashion-mnist-pro",
        title: "Kaggle mirror",
      },
    ],
    lastUpdated: "2025-04-15",
    popularity: 53,
    quality: 76,
    warnings: [],
    aiSummary:
      "FashionMNIST-Pro is a great drop-in replacement for the original FashionMNIST when you need realistic resolution and a richer label set without leaving the 'easy to load' tier. Use it for teaching, prototyping commerce models, or as a sanity-check before scaling to a full retail catalog. The opted-in retailer source means coverage is uneven across categories and biased toward Western fast-fashion aesthetics. MIT license makes commercial use straightforward.",
    downloads: 31_000,
  },
  {
    id: "ds-014",
    slug: "satellite-crop-2024",
    name: "SatelliteCrop-2024",
    description: "Sentinel-2 satellite imagery labeled for crop type across major agricultural regions.",
    longDescription:
      "Sentinel-2 L2A imagery from the 2024 growing season, labeled at the field level for 18 crop types across North America, Europe, and South Asia. Each tile includes 12 spectral bands and a NDVI time-series for the season.",
    tags: ["satellite", "agriculture", "sentinel-2", "remote-sensing"],
    modality: "image",
    size: { rows: 2_100_000, bytes: 480 * GB },
    license: "CC-BY-4.0",
    sources: [
      {
        provider: "huggingface",
        url: "https://huggingface.co/datasets/example/satellite-crop-2024",
        title: "Hugging Face mirror",
      },
    ],
    lastUpdated: "2025-03-29",
    popularity: 47,
    quality: 84,
    warnings: [
      {
        level: "info",
        title: "Cloud coverage in some tiles",
        body: "About 8% of tiles have residual cloud coverage despite filtering. Use the included cloud-mask field to filter at training time.",
      },
    ],
    aiSummary:
      "SatelliteCrop-2024 is the right choice for crop-type classification or yield-related downstream tasks because the NDVI time-series is included alongside raw bands — most public crop datasets give you only one or the other. Coverage of three continents avoids the usual North America bias. Always apply the cloud mask before training; the residual 8% of cloudy tiles will hurt your numbers if you don't. CC-BY-4.0 is commercial-friendly with attribution.",
    downloads: 8_900,
  },
  {
    id: "ds-015",
    slug: "facemask-crowd",
    name: "FaceMaskCrowd",
    description: "Crowd images labeled for face-mask presence and crowd density.",
    longDescription:
      "Crowd photos from public events between 2020 and 2024, labeled for per-face mask presence (none, surgical, N95, cloth, other) and overall crowd density. Faces themselves are blurred at low intensity to preserve mask features while protecting identity.",
    tags: ["faces", "masks", "public-health", "detection"],
    modality: "image",
    size: { rows: 312_000, bytes: 88 * GB },
    license: "CC-BY-NC-4.0",
    sources: [
      {
        provider: "kaggle",
        url: "https://kaggle.com/datasets/example/facemask-crowd",
        title: "Kaggle mirror",
      },
    ],
    lastUpdated: "2024-12-01",
    popularity: 28,
    quality: 70,
    warnings: [
      {
        level: "danger",
        title: "Non-commercial license",
        body: "CC-BY-NC-4.0 prohibits commercial use. Public-health research only.",
      },
      {
        level: "warn",
        title: "Identity preservation is not guaranteed",
        body: "Face blurring is best-effort. Do not use this dataset for any application where individual identification is plausible.",
      },
    ],
    aiSummary:
      "FaceMaskCrowd is a niche dataset that's mostly useful if you're specifically working on public-health surveillance models or studying crowd dynamics during the 2020-2024 period. The non-commercial license rules out most product applications. Quality is decent but inconsistent — labels were crowdsourced, with documented disagreement on cloth-vs-other categories. For most face-related tasks, a general face dataset will serve you better.",
    downloads: 4_200,
  },
  {
    id: "ds-016",
    slug: "audioset-filtered",
    name: "AudioSet-Filtered",
    description: "AudioSet with low-confidence labels removed and segment boundaries refined.",
    longDescription:
      "A re-cut of Google's AudioSet with low-confidence multi-labels filtered out and segment boundaries refined via a transformer-based onset detector. Comes with a strong-labels subset (~120K clips) suitable for sound event detection.",
    tags: ["audio", "sound-events", "classification", "weak-labels"],
    modality: "audio",
    size: { rows: 1_800_000, bytes: 380 * GB },
    license: "CC-BY-4.0",
    sources: [
      {
        provider: "huggingface",
        url: "https://huggingface.co/datasets/example/audioset-filtered",
        title: "Hugging Face mirror",
      },
      {
        provider: "paper",
        url: "https://example.org/papers/audioset-strong-2024",
        title: "Strong-labels paper",
      },
    ],
    lastUpdated: "2025-09-04",
    popularity: 76,
    quality: 82,
    warnings: [
      {
        level: "info",
        title: "Audio links rely on YouTube",
        body: "Many clips are referenced by YouTube ID; expect ~5-8% link rot per year. Use the bundled re-host for stable URIs.",
      },
    ],
    aiSummary:
      "AudioSet-Filtered is the standard for general-purpose sound event recognition; the filtered version saves you the embarrassment of training against AudioSet's well-known noisy multi-labels. The included strong-labels subset is small but excellent for evaluation. Link rot to YouTube is the operational headache — use the bundled re-host or accept that your dataset shrinks each year. Pair with a domain-specific corpus if you're doing music or speech only.",
    citations: audiosetCitations,
    downloads: 67_000,
  },
  {
    id: "ds-017",
    slug: "librispeech-clean-2024",
    name: "LibriSpeech-Clean-2024",
    description: "Re-aligned LibriSpeech with verified transcripts and SNR estimates per utterance.",
    longDescription:
      "A 2024 re-cleaning of LibriSpeech with forced alignment redone using a modern Wav2Vec2-CTC aligner, transcript-level confidence scores, and per-utterance SNR estimates for noise-conditioned training.",
    tags: ["speech", "asr", "english", "audiobooks"],
    modality: "audio",
    size: { rows: 280_000, bytes: 60 * GB },
    license: "CC-BY-4.0",
    sources: [
      {
        provider: "huggingface",
        url: "https://huggingface.co/datasets/example/librispeech-clean-2024",
        title: "Hugging Face mirror",
      },
      {
        provider: "paper",
        url: "https://example.org/papers/librispeech-clean-2024",
        title: "Re-cleaning paper",
      },
    ],
    lastUpdated: "2025-05-22",
    popularity: 86,
    quality: 93,
    warnings: [],
    aiSummary:
      "LibriSpeech-Clean-2024 remains the default English ASR benchmark for good reason — it's clean, well-licensed, and now has verified alignment. Use the SNR field to construct noise-conditioned training curricula or to stratify evaluation. The audiobook domain skew is unchanged, so don't claim general-purpose ASR without supplementing from a conversational source. Strong choice for any speech-related foundation model work.",
    schema: librispeechSchema,
    citations: librispeechCitations,
    downloads: 178_000,
  },
  {
    id: "ds-018",
    slug: "envsounds-city",
    name: "EnvSounds-City",
    description: "Urban environmental sound recordings from 12 global cities, labeled by source.",
    longDescription:
      "Field recordings of urban soundscapes from 12 cities across four continents, labeled for primary and secondary sound sources (traffic, construction, voices, nature, sirens, etc.). Recordings are 30 seconds at 48 kHz stereo.",
    tags: ["environmental", "urban", "soundscape", "classification"],
    modality: "audio",
    size: { rows: 184_000, bytes: 42 * GB },
    license: "CC-BY-SA-4.0",
    sources: [
      {
        provider: "huggingface",
        url: "https://huggingface.co/datasets/example/envsounds-city",
        title: "Hugging Face mirror",
      },
    ],
    lastUpdated: "2024-10-30",
    popularity: 35,
    quality: 78,
    warnings: [
      {
        level: "warn",
        title: "Share-Alike license",
        body: "CC-BY-SA-4.0 requires derived works to be released under the same license. Check whether your model weights count as derived in your jurisdiction.",
      },
    ],
    aiSummary:
      "EnvSounds-City is a solid pick when you specifically need urban acoustic environments and want global coverage rather than just North American or European cities. The 30-second clip length is long enough for context and short enough to load fast. The Share-Alike license is the main commercial blocker; for product use, a non-SA alternative is usually preferable. Quality is consistent across cities, which is rare for crowd-sourced recordings.",
    downloads: 6_100,
  },
  {
    id: "ds-019",
    slug: "music-genre-fma-plus",
    name: "MusicGenre-FMA-Plus",
    description: "Free Music Archive tracks extended to 30 genres with full audio and tag metadata.",
    longDescription:
      "An extension of the Free Music Archive (FMA) corpus expanded to 30 genres, with full-track audio, MFCC features pre-extracted, and crowd-sourced tags reconciled into a clean taxonomy.",
    tags: ["music", "genre", "fma", "classification"],
    modality: "audio",
    size: { rows: 142_000, bytes: 920 * GB },
    license: "CC-BY-4.0",
    sources: [
      {
        provider: "huggingface",
        url: "https://huggingface.co/datasets/example/music-genre-fma-plus",
        title: "Hugging Face mirror",
      },
    ],
    lastUpdated: "2025-02-14",
    popularity: 58,
    quality: 81,
    warnings: [
      {
        level: "info",
        title: "Per-track license inheritance",
        body: "Individual FMA tracks have their own licenses (mostly CC). The dataset license is on the curation, not the audio itself. Filter by track license for commercial training.",
      },
    ],
    aiSummary:
      "MusicGenre-FMA-Plus is the right starting point for music classification when you want full audio (not just snippets) and a well-organized genre taxonomy. The pre-extracted MFCCs save real preprocessing time. The licensing nuance — dataset CC-BY but per-track licenses vary — trips up most teams; always filter by track license before commercial training. The 30-genre taxonomy is broader than most public alternatives.",
    downloads: 14_700,
  },
  {
    id: "ds-020",
    slug: "kinetics-action-refined",
    name: "Kinetics-Action-Refined",
    description: "Kinetics-700 with refined action boundaries and a hard-negative split.",
    longDescription:
      "A refresh of Kinetics-700 with action boundaries refined through human review, and a separate 'hard-negative' split where actions visually resemble each other for harder evaluation.",
    tags: ["video", "action-recognition", "kinetics"],
    modality: "video",
    size: { rows: 545_000, bytes: 1.8 * TB },
    license: "CC-BY-4.0",
    sources: [
      {
        provider: "huggingface",
        url: "https://huggingface.co/datasets/example/kinetics-action-refined",
        title: "Hugging Face mirror",
      },
    ],
    lastUpdated: "2025-07-19",
    popularity: 70,
    quality: 87,
    warnings: [
      {
        level: "info",
        title: "YouTube link rot",
        body: "Like the original Kinetics, ~10% of videos per year become unavailable. The bundled re-host covers the most-cited clips only.",
      },
    ],
    aiSummary:
      "Kinetics-Action-Refined is the best version of Kinetics for serious action recognition work — the refined boundaries and hard-negative split make evaluation noticeably more discriminating. Use it as a benchmark for any video understanding model. YouTube link rot remains the operational pain; if reproducibility matters, snapshot to your own storage. Pair with an egocentric corpus for first-person tasks since Kinetics is overwhelmingly third-person.",
    citations: kineticsCitations,
    downloads: 52_000,
  },
  {
    id: "ds-021",
    slug: "egomotion-1m",
    name: "EgoMotion-1M",
    description: "First-person video clips with synchronized IMU and gaze tracking.",
    longDescription:
      "1M egocentric video clips from 2,400 participants doing everyday tasks, with synchronized 6-axis IMU and gaze tracking at 60 Hz. Tasks span cooking, navigation, manipulation, and social interaction.",
    tags: ["egocentric", "imu", "gaze", "video", "first-person"],
    modality: "video",
    size: { rows: 1_010_000, bytes: 3.6 * TB },
    license: "custom",
    sources: [
      {
        provider: "huggingface",
        url: "https://huggingface.co/datasets/example/egomotion-1m",
        title: "Hugging Face mirror",
      },
    ],
    lastUpdated: "2026-03-10",
    popularity: 64,
    quality: 88,
    warnings: [
      {
        level: "warn",
        title: "Custom license requires a data-use agreement",
        body: "Access requires signing a research DUA. Commercial use is not permitted under the standard agreement.",
      },
      {
        level: "info",
        title: "Participant-IDs preserved across clips",
        body: "If you split randomly, the same participant will leak across train and test. Use participant-stratified splits.",
      },
    ],
    aiSummary:
      "EgoMotion-1M is the most useful egocentric corpus available because the IMU and gaze synchronization are genuinely tight — most ego datasets give you video alone. Use it for embodied AI, AR-glasses applications, or any first-person understanding work. The DUA-gated access blocks commercial use under the standard agreement; budget time to negotiate if you need it. Always use participant-stratified splits or your numbers will be optimistic.",
    downloads: 7_800,
  },
  {
    id: "ds-022",
    slug: "indoor-energy-tabular",
    name: "IndoorEnergy-Tabular",
    description: "Hourly residential energy use with appliance-level breakdowns and weather context.",
    longDescription:
      "Hourly energy consumption data from 4,800 residential households across the US, UK, and Germany, with appliance-level breakdowns from in-home monitors and synchronized local weather data.",
    tags: ["energy", "tabular", "timeseries", "smart-home"],
    modality: "tabular",
    size: { rows: 280_000_000, bytes: 36 * GB },
    license: "Apache-2.0",
    sources: [
      {
        provider: "huggingface",
        url: "https://huggingface.co/datasets/example/indoor-energy-tabular",
        title: "Hugging Face mirror",
      },
    ],
    lastUpdated: "2025-12-15",
    popularity: 39,
    quality: 80,
    warnings: [
      {
        level: "info",
        title: "Appliance ID coverage varies by household",
        body: "Not every household has every appliance metered. Check the per-household coverage matrix before computing aggregates.",
      },
    ],
    aiSummary:
      "IndoorEnergy-Tabular is one of the cleanest residential energy datasets available, with the unusually useful combination of appliance-level metering and weather context. Apache 2.0 makes it commercial-friendly. Watch the per-household appliance coverage matrix — naive aggregates over households can be misleading. Strong choice for time-series forecasting research and smart-home product prototyping.",
    schema: energySchema,
    downloads: 5_400,
  },
  {
    id: "ds-023",
    slug: "nyc-taxi-2023",
    name: "NYCTaxi-2023",
    description: "All NYC TLC yellow and green taxi trips for 2023, cleaned and joined with zone metadata.",
    longDescription:
      "Complete 2023 NYC TLC yellow and green taxi trip records, cleaned for known data-quality issues (negative fares, impossible distances, zone-mismatch), with TLC taxi zones joined for human-readable pickup/dropoff names.",
    tags: ["nyc", "taxi", "tabular", "timeseries", "transportation"],
    modality: "tabular",
    size: { rows: 38_400_000, bytes: 4.2 * GB },
    license: "CC0-1.0",
    sources: [
      {
        provider: "kaggle",
        url: "https://kaggle.com/datasets/example/nyc-taxi-2023",
        title: "Kaggle mirror",
      },
      {
        provider: "github",
        url: "https://github.com/example/nyc-taxi-2023",
        title: "Cleaning scripts",
      },
    ],
    lastUpdated: "2024-04-01",
    popularity: 67,
    quality: 88,
    warnings: [],
    aiSummary:
      "NYCTaxi-2023 is the easiest-to-use snapshot of the NYC TLC trip data because the cleaning steps are documented and the zone joins are already done. CC0 means truly unrestricted use. Use it for tutorials, time-series forecasting, fare prediction, or as a clean tabular dataset for benchmarking. The 2023 boundary means you'll want a more recent snapshot for current-year analysis; downstream task validity decays year by year for transportation data.",
    schema: taxiSchema,
    downloads: 92_000,
  },
  {
    id: "ds-024",
    slug: "credit-risk-synth",
    name: "CreditRisk-Synth",
    description: "Fully synthetic credit-default labels generated to match aggregate risk statistics.",
    longDescription:
      "A fully synthetic credit-risk dataset generated to match aggregate default-rate and demographic statistics from the Federal Reserve's 2023 Consumer Credit Panel. Includes a tunable noise level for stress-testing fairness algorithms.",
    tags: ["finance", "synthetic", "credit", "fairness", "tabular"],
    modality: "tabular",
    size: { rows: 2_100_000, bytes: 1.8 * GB },
    license: "MIT",
    sources: [
      {
        provider: "github",
        url: "https://github.com/example/credit-risk-synth",
        title: "Generation pipeline",
      },
    ],
    lastUpdated: "2025-08-08",
    popularity: 31,
    quality: 72,
    warnings: [
      {
        level: "warn",
        title: "Synthetic distributions are coarser than real",
        body: "Aggregate matching does not preserve subgroup structure. Don't use for fairness audits without supplementing with real (de-identified) data.",
      },
    ],
    aiSummary:
      "CreditRisk-Synth is appropriate for teaching, benchmarking algorithms, and prototyping pipelines where you can't get real credit data. MIT license is unrestricted. The synthetic-to-real gap is the central limitation — fairness conclusions drawn here won't transfer to production data without validation. Use it as a controlled environment for algorithmic experiments, not as evidence of real-world model behavior.",
    schema: creditSchema,
    downloads: 9_300,
  },
  {
    id: "ds-025",
    slug: "flight-delay-decade",
    name: "FlightDelay-Decade",
    description: "All US domestic flight delays from 2014-2024 with weather and aircraft metadata joined.",
    longDescription:
      "Eleven years of US Bureau of Transportation Statistics on-time performance data, joined with NOAA weather observations at origin and destination airports, and FAA aircraft type metadata.",
    tags: ["aviation", "delays", "tabular", "weather", "us"],
    modality: "tabular",
    size: { rows: 67_800_000, bytes: 18 * GB },
    license: "CC0-1.0",
    sources: [
      {
        provider: "kaggle",
        url: "https://kaggle.com/datasets/example/flight-delay-decade",
        title: "Kaggle mirror",
      },
    ],
    lastUpdated: "2025-01-22",
    popularity: 44,
    quality: 84,
    warnings: [
      {
        level: "info",
        title: "Weather joins are nearest-station, not interpolated",
        body: "The weather field is from the closest NOAA station to each airport, not interpolated. Some airports have stations >5 miles away.",
      },
    ],
    aiSummary:
      "FlightDelay-Decade is the most complete open US flight-delay dataset because the weather and aircraft joins are pre-done — most public versions stop at the BTS data alone. CC0 means it's free for commercial use. The nearest-station weather join is a known limitation; if your model is sensitive to local microweather, supplement with a finer-grained source. Strong dataset for forecasting tutorials and operations-research benchmarks.",
    schema: flightSchema,
    downloads: 16_800,
  },
  {
    id: "ds-026",
    slug: "laion-curated-en",
    name: "LAION-Curated-EN",
    description: "An English-only, NSFW-filtered, deduplicated subset of LAION-5B.",
    longDescription:
      "A 280M-pair subset of LAION-5B restricted to confidently-detected English captions, with NSFW filtering, watermark detection, and aggressive perceptual deduplication. Aspect-ratio buckets are pre-computed.",
    tags: ["image-text", "laion", "english", "filtered", "multimodal"],
    modality: "multimodal",
    size: { rows: 280_000_000, bytes: 28 * TB },
    license: "CC-BY-4.0",
    sources: [
      {
        provider: "huggingface",
        url: "https://huggingface.co/datasets/example/laion-curated-en",
        title: "Hugging Face mirror",
      },
      {
        provider: "paper",
        url: "https://example.org/papers/laion-curated-en",
        title: "Curation paper",
      },
    ],
    lastUpdated: "2025-10-26",
    popularity: 91,
    quality: 80,
    warnings: [
      {
        level: "danger",
        title: "Image URLs subject to link rot",
        body: "Like LAION-5B, this dataset distributes image URLs, not images. Expect material rot — re-host critical training data yourself.",
      },
      {
        level: "warn",
        title: "Caption quality is web-scale, not curated",
        body: "Captions are alt-text from the web. Many are SEO spam, generic, or only loosely describe the image.",
      },
    ],
    aiSummary:
      "LAION-Curated-EN is the most practical pretraining corpus for English text-to-image and image-to-text models because the NSFW and dedup work is already done. The aspect-ratio buckets save real preprocessing time. The two big gotchas are URL link rot — you must re-host — and the caption quality, which is web-grade and noisy. Pair with a smaller curated caption corpus for instruction tuning rather than relying on this for caption fidelity alone.",
    citations: laionCitations,
    downloads: 380_000,
  },
  {
    id: "ds-027",
    slug: "scienceqa-multimodal",
    name: "ScienceQA-Multimodal",
    description: "Multiple-choice science questions with images, lectures, and chain-of-thought solutions.",
    longDescription:
      "21,000 multiple-choice K-12 science questions across biology, physics, chemistry, earth science, and economics. About half include diagrams or photos. Each item has a worked solution and a short lecture for context.",
    tags: ["multimodal", "vqa", "science", "education", "reasoning"],
    modality: "multimodal",
    size: { rows: 21_000, bytes: 3.4 * GB },
    license: "CC-BY-NC-SA-4.0",
    sources: [
      {
        provider: "huggingface",
        url: "https://huggingface.co/datasets/example/scienceqa-multimodal",
        title: "Hugging Face mirror",
      },
      {
        provider: "paper",
        url: "https://arxiv.org/abs/2209.09513",
        title: "Original paper",
      },
    ],
    lastUpdated: "2025-03-04",
    popularity: 75,
    quality: 89,
    warnings: [
      {
        level: "warn",
        title: "Non-commercial Share-Alike",
        body: "CC-BY-NC-SA-4.0 prohibits commercial use and requires same-license redistribution. Plan accordingly.",
      },
    ],
    aiSummary:
      "ScienceQA-Multimodal is the standard benchmark for multimodal reasoning at the K-12 science level, and the worked solutions make it useful for chain-of-thought training as well. Image-to-text alignment is high quality compared to most VQA corpora. The CC-BY-NC-SA license blocks commercial use — for product training, you'll need a different multimodal source. Use it for evaluation even if you can't train on it.",
    schema: scienceQASchema,
    citations: scienceQACitations,
    downloads: 39_000,
  },
  {
    id: "ds-028",
    slug: "robotics-manipulation-sim",
    name: "RoboticsManipulation-Sim",
    description: "Simulated robot manipulation episodes with RGB-D, joint states, and task labels.",
    longDescription:
      "Simulated manipulation episodes (pick-and-place, pour, open-drawer, etc.) generated in MuJoCo with domain-randomized backgrounds. Each episode includes RGB-D from two cameras, full joint state, and a structured task descriptor.",
    tags: ["robotics", "manipulation", "simulation", "rgbd", "multimodal"],
    modality: "multimodal",
    size: { rows: 480_000, bytes: 1.2 * TB },
    license: "Apache-2.0",
    sources: [
      {
        provider: "github",
        url: "https://github.com/example/robotics-manipulation-sim",
        title: "Generator and scenarios",
      },
    ],
    lastUpdated: "2026-01-30",
    popularity: 52,
    quality: 78,
    warnings: [
      {
        level: "warn",
        title: "Sim-to-real gap is significant",
        body: "Despite domain randomization, models trained only here will need real-world fine-tuning. Don't claim transfer without explicit validation.",
      },
    ],
    aiSummary:
      "RoboticsManipulation-Sim is a useful jump-start for manipulation research because the task descriptors are structured rather than free-form, which lets you build curricula and evaluate compositionally. Apache 2.0 is unrestricted. The sim-to-real gap is non-trivial — domain randomization helps but isn't magic; plan a real-world fine-tuning step. Strong choice for foundation-model-style manipulation pretraining.",
    downloads: 11_300,
  },
  {
    id: "ds-029",
    slug: "cooking-vqa",
    name: "CookingVQA",
    description: "Visual question answering on cooking videos with step-level annotations.",
    longDescription:
      "Cooking video clips (3-15 seconds) with multiple-choice questions about ingredients, technique, equipment, and likely next step. Step-level temporal annotations link questions to specific moments.",
    tags: ["multimodal", "video", "vqa", "cooking", "instructional"],
    modality: "multimodal",
    size: { rows: 84_000, bytes: 240 * GB },
    license: "CC-BY-4.0",
    sources: [
      {
        provider: "huggingface",
        url: "https://huggingface.co/datasets/example/cooking-vqa",
        title: "Hugging Face mirror",
      },
    ],
    lastUpdated: "2025-06-18",
    popularity: 41,
    quality: 76,
    warnings: [
      {
        level: "info",
        title: "Cuisine coverage skews Western",
        body: "Most videos depict North American and European cuisines. Expect weaker performance on Asian, African, and Latin American cooking.",
      },
    ],
    aiSummary:
      "CookingVQA is a focused multimodal benchmark that's useful for instructional video understanding because step-level annotations let you study temporal reasoning explicitly. CC-BY-4.0 makes it commercial-friendly. The Western-cuisine skew is real — don't claim general cooking-video understanding without supplementing. Good complement to a more general video corpus rather than a standalone training set.",
    downloads: 8_400,
  },
  {
    id: "ds-030",
    slug: "earth-observation-multi",
    name: "EarthObservation-Multi",
    description: "Aligned multi-sensor satellite imagery (optical, SAR, thermal) over global tiles.",
    longDescription:
      "Spatially and temporally aligned multi-sensor satellite imagery: Sentinel-2 optical, Sentinel-1 SAR, and Landsat thermal. Each tile has 12 monthly observations through 2024-2025 and a land-cover label drawn from ESA WorldCover.",
    tags: ["earth-observation", "multimodal", "satellite", "sar", "land-cover"],
    modality: "multimodal",
    size: { rows: 4_800_000, bytes: 2.4 * TB },
    license: "CC-BY-4.0",
    sources: [
      {
        provider: "huggingface",
        url: "https://huggingface.co/datasets/example/earth-observation-multi",
        title: "Hugging Face mirror",
      },
    ],
    lastUpdated: "2026-04-12",
    popularity: 49,
    quality: 86,
    warnings: [
      {
        level: "info",
        title: "SAR phase data not included",
        body: "Only SAR amplitude is provided. If you need interferometric phase, use the original Sentinel-1 SLC products.",
      },
    ],
    aiSummary:
      "EarthObservation-Multi is the right pick for multi-sensor remote sensing because the spatial and temporal alignment are pre-computed — that's the bulk of the work in this domain. CC-BY-4.0 supports commercial use. The lack of SAR phase data limits some interferometric applications; users with that need should pair with raw Sentinel-1. Strong dataset for foundation-model pretraining on Earth observation.",
    downloads: 13_200,
  },
]

export const edges: GraphEdge[] = [
  // derived
  { source: "ds-003", target: "ds-002", kind: "derived", weight: 0.6 },
  { source: "ds-009", target: "ds-002", kind: "derived", weight: 0.7 },
  { source: "ds-010", target: "ds-004", kind: "derived", weight: 0.65 },
  { source: "ds-013", target: "ds-012", kind: "derived", weight: 0.5 },
  { source: "ds-015", target: "ds-012", kind: "derived", weight: 0.55 },
  { source: "ds-019", target: "ds-016", kind: "derived", weight: 0.7 },
  { source: "ds-018", target: "ds-016", kind: "derived", weight: 0.6 },
  { source: "ds-021", target: "ds-020", kind: "derived", weight: 0.55 },
  { source: "ds-006", target: "ds-002", kind: "derived", weight: 0.5 },
  { source: "ds-026", target: "ds-002", kind: "derived", weight: 0.7 },
  { source: "ds-026", target: "ds-012", kind: "derived", weight: 0.65 },
  { source: "ds-014", target: "ds-030", kind: "derived", weight: 0.6 },
  { source: "ds-017", target: "ds-016", kind: "derived", weight: 0.5 },
  { source: "ds-029", target: "ds-020", kind: "derived", weight: 0.45 },
  // similar
  { source: "ds-001", target: "ds-003", kind: "similar", weight: 0.55 },
  { source: "ds-001", target: "ds-005", kind: "similar", weight: 0.45 },
  { source: "ds-003", target: "ds-005", kind: "similar", weight: 0.7 },
  { source: "ds-009", target: "ds-002", kind: "similar", weight: 0.5 },
  { source: "ds-006", target: "ds-009", kind: "similar", weight: 0.4 },
  { source: "ds-007", target: "ds-002", kind: "similar", weight: 0.4 },
  { source: "ds-008", target: "ds-011", kind: "similar", weight: 0.5 },
  { source: "ds-012", target: "ds-011", kind: "similar", weight: 0.55 },
  { source: "ds-013", target: "ds-012", kind: "similar", weight: 0.45 },
  { source: "ds-014", target: "ds-030", kind: "similar", weight: 0.75 },
  { source: "ds-016", target: "ds-017", kind: "similar", weight: 0.5 },
  { source: "ds-018", target: "ds-019", kind: "similar", weight: 0.55 },
  { source: "ds-020", target: "ds-021", kind: "similar", weight: 0.6 },
  { source: "ds-023", target: "ds-025", kind: "similar", weight: 0.5 },
  { source: "ds-024", target: "ds-025", kind: "similar", weight: 0.4 },
  { source: "ds-026", target: "ds-027", kind: "similar", weight: 0.55 },
  { source: "ds-027", target: "ds-029", kind: "similar", weight: 0.6 },
  { source: "ds-028", target: "ds-020", kind: "similar", weight: 0.5 },
  { source: "ds-028", target: "ds-021", kind: "similar", weight: 0.55 },
  { source: "ds-030", target: "ds-014", kind: "similar", weight: 0.75 },
  { source: "ds-004", target: "ds-010", kind: "similar", weight: 0.65 },
  // benchmark
  { source: "ds-001", target: "ds-003", kind: "benchmark", weight: 0.6 },
  { source: "ds-017", target: "ds-016", kind: "benchmark", weight: 0.55 },
  { source: "ds-016", target: "ds-019", kind: "benchmark", weight: 0.5 },
  { source: "ds-020", target: "ds-021", kind: "benchmark", weight: 0.55 },
  { source: "ds-027", target: "ds-029", kind: "benchmark", weight: 0.5 },
  { source: "ds-011", target: "ds-012", kind: "benchmark", weight: 0.45 },
  { source: "ds-022", target: "ds-023", kind: "benchmark", weight: 0.4 },
  { source: "ds-014", target: "ds-030", kind: "benchmark", weight: 0.5 },
  { source: "ds-009", target: "ds-002", kind: "benchmark", weight: 0.55 },
  { source: "ds-005", target: "ds-001", kind: "benchmark", weight: 0.4 },
  // cites
  { source: "ds-005", target: "ds-001", kind: "cites", weight: 0.4 },
  { source: "ds-005", target: "ds-003", kind: "cites", weight: 0.45 },
  { source: "ds-005", target: "ds-002", kind: "cites", weight: 0.35 },
  { source: "ds-009", target: "ds-002", kind: "cites", weight: 0.4 },
  { source: "ds-007", target: "ds-005", kind: "cites", weight: 0.35 },
  { source: "ds-027", target: "ds-026", kind: "cites", weight: 0.4 },
  { source: "ds-029", target: "ds-027", kind: "cites", weight: 0.5 },
  { source: "ds-030", target: "ds-014", kind: "cites", weight: 0.45 },
  { source: "ds-028", target: "ds-021", kind: "cites", weight: 0.4 },
]

export function getDatasetBySlug(slug: string): Dataset | null {
  return datasets.find((d) => d.slug === slug) ?? null
}

export function searchDatasets(
  query: string,
  filters?: SearchFilters,
  page = 1,
  pageSize = 20
): SearchResponse {
  const q = query.trim().toLowerCase()
  const tokens = q.split(/\s+/).filter(Boolean)

  const all = datasets
    .filter((d) => matchesFilters(d, filters))
    .map((d) => scoreDataset(d, tokens, q))
    .filter((r) => r.matchScore > 0 || tokens.length === 0)
    .sort((a, b) => b.matchScore - a.matchScore)

  const safePage = Math.max(1, page)
  const safeSize = Math.max(1, pageSize)
  const start = (safePage - 1) * safeSize
  return {
    results: all.slice(start, start + safeSize),
    total: all.length,
    page: safePage,
    pageSize: safeSize,
  }
}

export function getRelatedDatasets(slug: string, limit = 6): Dataset[] {
  const target = getDatasetBySlug(slug)
  if (!target) return []
  const related = new Map<string, number>()

  for (const e of edges) {
    if (e.source === target.id) related.set(e.target, (related.get(e.target) ?? 0) + e.weight)
    if (e.target === target.id) related.set(e.source, (related.get(e.source) ?? 0) + e.weight * 0.6)
  }

  return Array.from(related.entries())
    .sort((a, b) => b[1] - a[1])
    .slice(0, limit)
    .map(([id]) => datasets.find((d) => d.id === id))
    .filter((d): d is Dataset => Boolean(d))
}

export function getGraph(focusSlug?: string): { nodes: GraphNode[]; edges: GraphEdge[] } {
  if (!focusSlug) {
    return {
      nodes: datasets.map(toGraphNode),
      edges: edges.slice(),
    }
  }
  const focus = getDatasetBySlug(focusSlug)
  if (!focus) return { nodes: [], edges: [] }
  const keep = new Set<string>([focus.id])
  for (const e of edges) {
    if (e.source === focus.id) keep.add(e.target)
    if (e.target === focus.id) keep.add(e.source)
  }
  const nodeList = datasets.filter((d) => keep.has(d.id)).map(toGraphNode)
  const edgeList = edges.filter((e) => keep.has(e.source) && keep.has(e.target))
  return { nodes: nodeList, edges: edgeList }
}

export function getTrendingDatasets(limit = 8): Dataset[] {
  return datasets
    .slice()
    .sort((a, b) => {
      const scoreA = a.popularity * 0.6 + a.quality * 0.4
      const scoreB = b.popularity * 0.6 + b.quality * 0.4
      return scoreB - scoreA
    })
    .slice(0, limit)
}

export function getRecentlyUpdated(limit = 8): Dataset[] {
  return datasets
    .slice()
    .sort((a, b) => +new Date(b.lastUpdated) - +new Date(a.lastUpdated))
    .slice(0, limit)
}

function matchesFilters(d: Dataset, f?: SearchFilters): boolean {
  if (!f) return true
  if (f.modality && f.modality.length && !f.modality.includes(d.modality)) return false
  if (f.license && f.license.length && !f.license.includes(d.license)) return false
  if (f.source && f.source.length) {
    const ps = new Set(d.sources.map((s) => s.provider))
    if (!f.source.some((p) => ps.has(p))) return false
  }
  if (typeof f.minSize === "number" && d.size.rows < f.minSize) return false
  if (typeof f.maxSize === "number" && d.size.rows > f.maxSize) return false
  if (typeof f.minQuality === "number" && d.quality < f.minQuality) return false
  if (f.updatedWithin && f.updatedWithin !== "any") {
    const cutoff = withinCutoffMs(f.updatedWithin)
    if (Date.now() - +new Date(d.lastUpdated) > cutoff) return false
  }
  return true
}

function withinCutoffMs(w: NonNullable<SearchFilters["updatedWithin"]>): number {
  switch (w) {
    case "24h":
      return 24 * 60 * 60 * 1000
    case "7d":
      return 7 * 24 * 60 * 60 * 1000
    case "30d":
      return 30 * 24 * 60 * 60 * 1000
    case "6mo":
      return 182 * 24 * 60 * 60 * 1000
    default:
      return Number.POSITIVE_INFINITY
  }
}

function scoreDataset(d: Dataset, tokens: string[], rawQuery: string): SearchResult {
  if (tokens.length === 0) {
    return {
      ...d,
      matchScore: d.popularity / 100,
      matchExplanation: "No query — sorted by popularity.",
    }
  }
  const haystack = `${d.name}\n${d.description}\n${d.tags.join(" ")}\n${d.modality}`.toLowerCase()
  let score = 0
  const reasons: string[] = []
  for (const t of tokens) {
    if (d.name.toLowerCase().includes(t)) {
      score += 5
      reasons.push(`matched "${t}" in name`)
    } else if (d.tags.some((tag) => tag.toLowerCase().includes(t))) {
      score += 3
      reasons.push(`matched "${t}" in tags`)
    } else if (d.description.toLowerCase().includes(t)) {
      score += 2
      reasons.push(`matched "${t}" in description`)
    } else if (haystack.includes(t)) {
      score += 1
      reasons.push(`matched "${t}"`)
    }
  }
  if (rawQuery && d.name.toLowerCase() === rawQuery) score += 10
  const explanation =
    reasons.length === 0
      ? "No direct match"
      : reasons.slice(0, 3).join("; ")
  return { ...d, matchScore: score, matchExplanation: explanation }
}

function toGraphNode(d: Dataset): GraphNode {
  return {
    id: d.id,
    slug: d.slug,
    label: d.name,
    modality: d.modality,
    size: d.size.rows,
  }
}

// ----------------------------------------------------------------------------
// Curators + Collections
// ----------------------------------------------------------------------------

export const curators: Curator[] = [
  {
    id: "cur-001",
    name: "Maya Chen",
    bio: "ML platform engineer, ex-Google Research. Cares more about data than parameters; runs eval suites for fun.",
  },
  {
    id: "cur-002",
    name: "Diego Romero",
    bio: "Researcher at TUM working on foundation models for science. Author of two of the OpenWebMath follow-up papers.",
  },
  {
    id: "cur-003",
    name: "Priya Nair",
    bio: "Senior data scientist at a healthcare startup. Has trained more medical models than is reasonable, broken at least three.",
  },
  {
    id: "cur-004",
    name: "Sam Voss",
    bio: "Time series forecasting at a quant fund. Maintains FlightDelay-Decade and the AudioSet re-cleaning toolchain.",
  },
  {
    id: "cur-005",
    name: "Pavel Iyer",
    bio: "Audio ML engineer, former member of the AudioSet team. Believes most audio benchmarks lie about SNR.",
  },
]

export const collections: Collection[] = [
  {
    id: "col-001",
    slug: "best-nlp-fine-tuning",
    title: "Best NLP datasets for fine-tuning",
    description:
      "What we actually pick when we need to teach a model a new domain in a few hours.",
    curator: curators[0],
    tag: "NLP",
    facets: {
      function: "fine-tuning",
      audience: "ml-engineers",
    },
    datasetSlugs: [
      "wikitext-103-refined",
      "openwebmath-plus",
      "stackoverflow-code-pairs",
      "codesearchnet-refined",
      "newsroom-sum-xl",
      "arxiv-abstracts-2025",
      "multilegal-eu",
      "reddit-dialog-7m",
    ],
    datasetEntries: [
      {
        slug: "wikitext-103-refined",
        note: "The canonical English baseline. If a fine-tune doesn't pick up the patterns here, your training loop is broken — not the data.",
      },
      {
        slug: "openwebmath-plus",
        note: "Math reasoning ground truth. Useful even outside math: it forces the model to keep multi-step chains coherent.",
      },
      {
        slug: "stackoverflow-code-pairs",
        note: "Question/answer code pairs at a scale you can actually train on. Pair with CodeSearchNet for full coverage.",
      },
      {
        slug: "reddit-dialog-7m",
        note: "The conversational fallback when everything else is too formal. Read the license carefully before shipping anything trained on it.",
      },
    ],
    createdAt: "2026-01-12",
    updatedAt: "2026-04-22",
    note: `## Why this list

After running ~40 fine-tuning experiments across two teams, these are the corpora I keep coming back to. The shared property: each one has *enough internal structure* that a model can learn patterns without overfitting to surface artifacts.

## How to read it

Start at the top. **WikiText-103-Refined** and **OpenWebMath-Plus** are the standard "does my training loop even work" sanity checks. The next four are domain-specific: code (StackOverflow + CodeSearchNet), summarization (NewsroomSum), and academic abstracts (arXiv).

The last two are situational. **MultiLegal-EU** is excellent if you need cross-lingual legal coverage and useless otherwise. **RedditDialog-7M** is the one I reach for when I need real conversational structure — but the licensing is genuinely a headache, so check with your legal team first.

## What I'd skip

You'll notice CommonCrawl-Curated isn't here. It's great for pretraining, terrible for fine-tuning — too noisy, too unfocused. Use it when you're teaching a model what English is, not when you're teaching it what *good* English looks like.`,
  },
  {
    id: "col-002",
    slug: "computer-vision-essentials",
    title: "Computer vision under 1GB",
    description:
      "Vision corpora small enough to fit on a laptop, useful enough to ship something with.",
    curator: curators[1],
    tag: "Computer Vision",
    facets: {
      function: "training",
      audience: "ml-engineers",
    },
    datasetSlugs: [
      "fashion-mnist-pro",
      "facemask-crowd",
      "satellite-crop-2024",
      "openimages-filtered",
      "medical-imagenet-v3",
    ],
    createdAt: "2026-02-04",
    updatedAt: "2026-03-30",
    note: `## A note on "under 1GB"

Strict under-1GB image datasets are vanishingly rare in 2026 — the field has moved toward foundation-scale corpora that don't fit on a workstation, let alone a laptop. So I'm including a mix: **Fashion-MNIST-Pro** and **FaceMask-Crowd** genuinely fit, while the rest are practical because their official sample subsets do.

## What's worth your time

**Fashion-MNIST-Pro** is the modern teaching dataset — drop-in replacement for the original Fashion-MNIST with realistic resolution and a richer taxonomy. Use it for tutorials, sanity checks, and prototypes.

For real work, **OpenImages-Filtered** with a sampled split is the most honest starting point: it's broad, the NSFW filtering is already done, and the CC-BY license is friendly. **SatelliteCrop-2024** and **MedicalImageNet-v3** are domain-specific and worth the disk if you're in those fields.

## What to expect

Performance numbers from these will undershoot what's possible on full-scale corpora. That's fine — these are for shipping something *now*, not for chasing benchmarks.`,
  },
  {
    id: "col-003",
    slug: "privacy-safe-medical",
    title: "Privacy-safe medical datasets",
    description:
      "Medical-domain corpora where the PHI risk is either zero or genuinely engineered out.",
    curator: curators[2],
    tag: "Medical",
    facets: {
      function: "benchmarking",
      industry: "healthcare",
      audience: "researchers",
    },
    datasetEntries: [
      {
        slug: "medical-notes-synthetic",
        note: "Only medical NLP corpus I trust without legal review. Synthetic from the ground up.",
      },
      {
        slug: "medical-imagenet-v3",
        note: "De-identified imaging with documented methodology — read the README, not the marketing.",
      },
      {
        slug: "facemask-crowd",
        note: "Not strictly clinical, but useful for any model that needs to recognise people-with-coverings without scraping faces.",
      },
    ],
    datasetSlugs: [
      "medical-notes-synthetic",
      "medical-imagenet-v3",
      "credit-risk-synth",
      "facemask-crowd",
    ],
    createdAt: "2026-01-28",
    updatedAt: "2026-04-11",
    note: `## Why "privacy-safe" needs scare quotes

Most "de-identified" medical datasets I've audited still leak. Names get redacted but locations don't. Demographics are coarse enough to re-identify rural patients. So when I say "privacy-safe," I mean *engineered to be private from the start* — synthetic, or aggressively de-identified with documented methodology.

## The picks

**MedicalNotes-Synthetic** is the only medical NLP dataset I trust to use without legal review. Zero real patient data. Apache 2.0. Use it for prototyping schemas, fine-tuning instruction templates, anything where the synthetic-to-real gap is acceptable.

**MedicalImageNet-v3** is a hard *yes* for research and a hard *no* for production — CC-BY-NC blocks commercial use, but the de-identification is genuinely improved over earlier releases. Pair with internal real data.

I included **CreditRisk-Synth** as an example of "the synthetic-data approach generalizes." Not medical, but the same playbook: aggregate-statistic-matching with a tunable noise knob.

## The ones I avoid

I don't list MIMIC-IV here even though it's the most common pick. Not because it's bad — it's excellent — but because the access process is a real commitment and most teams underestimate the BAA work involved.`,
  },
  {
    id: "col-004",
    slug: "time-series-forecasting",
    title: "Time series for forecasting",
    description:
      "Real-world signals with enough history to actually train a model on.",
    curator: curators[3],
    tag: "Time Series",
    facets: {
      function: "forecasting",
      industry: "finance",
      audience: "data-scientists",
    },
    datasetSlugs: [
      "flight-delay-decade",
      "indoor-energy-tabular",
      "nyc-taxi-2023",
      "satellite-crop-2024",
    ],
    createdAt: "2026-02-15",
    updatedAt: "2026-04-29",
    note: `## What makes a good time-series dataset

Three things, in order of importance: **(1)** enough history to capture seasonality (multi-year), **(2)** clean timestamps with a documented timezone, **(3)** an exogenous covariate or two so you're not just doing autoregression.

The four picks below all clear that bar.

## How to use them together

Start with **FlightDelay-Decade**. It has eleven years of US domestic flights joined to NOAA weather and FAA aircraft metadata — that's *three* exogenous variables plus seasonality at week, year, and decade scales. It's the most pedagogically useful forecasting dataset I've encountered.

**NYCTaxi-2023** is the right next step when you want to see your model on tighter time scales. **IndoorEnergy-Tabular** is appliance-level resolution which is rare; useful for ablation studies on disaggregation.

**SatelliteCrop-2024** is the curveball: it's image data with an embedded NDVI time-series per tile. If your model can ingest both, the cross-modality training is genuinely interesting.

## A warning

Half the published forecasting benchmarks are leaky. The above are clean to my knowledge — if you find leakage, please open an issue.`,
  },
  {
    id: "col-005",
    slug: "multilingual-benchmarks",
    title: "Multilingual benchmarks",
    description:
      "Cross-lingual corpora that aren't just English with a translation layer bolted on.",
    curator: curators[0],
    tag: "Multilingual",
    facets: {
      function: "evaluation",
      audience: "researchers",
    },
    datasetSlugs: [
      "multilegal-eu",
      "commoncrawl-curated-2024",
      "arxiv-abstracts-2025",
      "wikitext-103-refined",
    ],
    createdAt: "2026-03-02",
    updatedAt: "2026-04-18",
    note: `## The "but does it work in Hindi?" test

Most multilingual benchmarks are English with translations. That's not the same thing as being trained on, evaluated on, or even *competent* at low-resource languages. The corpora here are the few I trust to give an honest read.

## Picks

**MultiLegal-EU** is the strongest in the set: 23 EU languages, sentence-aligned, drawn from real legal text rather than synthetic translations. Alignment quality varies — EN/DE/FR/ES are excellent, MT (Maltese) is rough — and that's actually useful information.

**CommonCrawl-Curated-2024** is included because *if you filter to per-language minimum-quality thresholds*, you get a usable cross-lingual pretraining base. The custom license is the catch.

The last two are aspirational — **ArxivAbstracts-2025** is mostly English but reflects the modern multilingual research literature, and **WikiText-103-Refined** is included because the multilingual community uses it as a perplexity baseline. Don't claim multilingual capability based on these; do use them as anchors.

## What I want next

A real African-languages corpus. The ones in the wild are too small or too dialect-narrow. Open invitation to anyone curating one.`,
  },
  {
    id: "col-006",
    slug: "audio-that-doesnt-suck",
    title: "Audio datasets that don't suck",
    description:
      "Audio corpora where the labels are correct, the SNR is documented, and the licensing is clear.",
    curator: curators[4],
    tag: "Audio",
    facets: {
      function: "training",
      audience: "researchers",
    },
    datasetSlugs: [
      "audioset-filtered",
      "librispeech-clean-2024",
      "envsounds-city",
      "music-genre-fma-plus",
    ],
    createdAt: "2026-01-19",
    updatedAt: "2026-04-25",
    note: `## A confession

I co-maintain two of the corpora on this list, so take the recommendation with that caveat. The reason both are here is that audio benchmarks are full of noisy labels and undocumented SNR, and I built these specifically because I was tired of squinting at the documentation.

## The four

**AudioSet-Filtered** is the general-purpose pick. The strong-labels subset is small but trustworthy; use it for evaluation. The full corpus is a great pretraining base if you accept the YouTube link rot.

**LibriSpeech-Clean-2024** is the standard English ASR benchmark. The 2024 re-cleaning fixed the alignment issues that plagued the original release; the per-utterance SNR estimates are the headline feature.

**EnvSounds-City** is the urban-soundscape corpus — twelve cities across four continents, and the recordings are consistent quality (rare for crowd-sourced). Use for any urban acoustic monitoring task.

**MusicGenre-FMA-Plus** is for music — 30 genres, full-track audio, clean tag taxonomy. Just remember per-track licenses vary.

## What I won't include

Anything where the SNR isn't documented. If a corpus's docs don't tell you what you're listening to, you can't evaluate honestly.`,
  },
  {
    id: "col-007",
    slug: "computer-vision-retail",
    title: "Computer vision for retail",
    description:
      "Product imagery, shelf scenes, and customer-flow corpora picked for actual store environments.",
    curator: curators[1],
    tag: "Retail CV",
    facets: {
      function: "training",
      industry: "retail",
      audience: "ml-engineers",
    },
    datasetSlugs: [
      "fashion-mnist-pro",
      "openimages-filtered",
      "facemask-crowd",
      "satellite-crop-2024",
      "medical-imagenet-v3",
    ],
    createdAt: "2026-02-21",
    updatedAt: "2026-04-30",
    note: `## What retail CV actually needs

Retail teams almost always start by trying ImageNet-trained backbones and then spend three weeks learning that shelf photos look nothing like ImageNet. These five corpora bridge that gap.

## Picks

**Fashion-MNIST-Pro** is the warm-up — clean, multi-class apparel labels. **OpenImages-Filtered** brings the broad product taxonomy with a sane license. **FaceMask-Crowd** is in here because retail security and queue analytics is a real problem with a real corpus.

**SatelliteCrop-2024** is the curveball: site-selection teams use overhead imagery, and this is the only well-documented multi-spectral set I trust.

## What's missing

A true on-shelf SKU recognition dataset. The ones in the wild are either toy-sized or behind aggressive licensing. If you build one, please tell us.`,
  },
  {
    id: "col-008",
    slug: "climate-forecasting",
    title: "Climate data for forecasting",
    description:
      "Multi-decade weather + climate signals where the timestamps and units are honest.",
    curator: curators[3],
    tag: "Climate",
    facets: {
      function: "forecasting",
      industry: "climate",
      audience: "researchers",
    },
    datasetSlugs: [
      "flight-delay-decade",
      "satellite-crop-2024",
      "indoor-energy-tabular",
      "nyc-taxi-2023",
      "arxiv-abstracts-2025",
    ],
    createdAt: "2026-03-08",
    updatedAt: "2026-05-02",
    note: `## The trust problem

Most climate datasets you find online have either silent unit conversions or undocumented gap-filling. The ones below have their warts documented openly, which is honestly more important than being clean.

## The picks

**FlightDelay-Decade** carries an NOAA weather join — useful as a sanity-check baseline for any short-horizon meteorological forecasting. **SatelliteCrop-2024** doubles as a climate signal because it carries multi-year NDVI per tile.

**IndoorEnergy-Tabular** is included because residential energy demand is one of the few climate-adjacent signals you can train on without an HPC budget.

## What's not here

Anything from CMIP6. Wonderful data but the access pipeline alone is a multi-week project. Use the picks above to *learn* the modeling, then graduate to CMIP6 when you've earned it.`,
  },
  {
    id: "col-009",
    slug: "tabular-automl",
    title: "Tabular datasets for autoML benchmarks",
    description:
      "Tabular corpora that AutoML libraries can chew on without the usual schema-misery.",
    curator: curators[0],
    tag: "AutoML",
    facets: {
      function: "benchmarking",
      audience: "data-scientists",
    },
    datasetSlugs: [
      "credit-risk-synth",
      "indoor-energy-tabular",
      "flight-delay-decade",
      "nyc-taxi-2023",
      "fashion-mnist-pro",
    ],
    createdAt: "2026-01-30",
    updatedAt: "2026-04-09",
    note: `## What "AutoML-friendly" actually means

A surprising amount of "tabular" data on Kaggle is actually mixed: free-text columns, embedded JSON, geocodes that need parsing. The picks below are *honest tabular* — numeric + categorical, mostly clean, with documented types.

## The picks

**CreditRisk-Synth** is the workhorse: synthetic credit scoring, calibrated against real distributions, and small enough to iterate fast. **IndoorEnergy-Tabular** brings a regression target with seasonality. **FlightDelay-Decade** is a classification benchmark with enough rows to actually exercise tree ensembles.

**NYCTaxi-2023** is included as the "large tabular" pick — once your AutoML library handles 100M rows, this is where you test it.

## What's missing

A solid mixed-type tabular benchmark with documented missingness. Most "missingness" datasets in the wild are missing-at-random by construction, which is the easy case.`,
  },
  {
    id: "col-010",
    slug: "code-completion-corpora",
    title: "Code completion datasets",
    description:
      "Source-code corpora that the modern code-LM teams actually fine-tune on.",
    curator: curators[1],
    tag: "Code",
    facets: {
      function: "fine-tuning",
      audience: "ml-engineers",
    },
    datasetSlugs: [
      "stackoverflow-code-pairs",
      "codesearchnet-refined",
      "openwebmath-plus",
      "arxiv-abstracts-2025",
      "wikitext-103-refined",
    ],
    createdAt: "2026-02-12",
    updatedAt: "2026-05-04",
    note: `## Why the obvious answer isn't enough

Most code-LM teams start with The Stack and ship something workable. The four corpora below are what they reach for *next* when they need a behavior the base corpus can't deliver.

## The picks

**StackOverflow-Code-Pairs** gives you natural-language ↔ code pairs at scale. Use it for explainability, docstring generation, and "explain this snippet" fine-tunes.

**CodeSearchNet-Refined** is the standard for code → docstring tasks. The 2024 re-cleaning fixed the language-imbalance problem (it used to be 70% Python, now it's 35%).

**OpenWebMath-Plus** is here because math-and-code overlap is the difference between a useful and a useless code model.

## What I won't recommend

The bare-form The Stack. Use the curated subsets — the unfiltered version still has license-confused code that'll hurt downstream.`,
  },
  {
    id: "col-011",
    slug: "recently-updated",
    title: "Updated this month — fresh picks",
    description:
      "Collections refreshed in the last 30 days. The most recent thinking on what's worth using.",
    curator: curators[0],
    tag: "Fresh",
    facets: {
      audience: "ml-engineers",
    },
    datasetSlugs: [
      "wikitext-103-refined",
      "openwebmath-plus",
      "audioset-filtered",
      "librispeech-clean-2024",
      "openimages-filtered",
      "fashion-mnist-pro",
    ],
    createdAt: "2026-05-01",
    updatedAt: "2026-05-15",
    note: `## What this is

A rolling cross-domain pick of datasets that either *appeared* or got a *substantive update* in the last 30 days. Use as the discovery feed when you just want to know what's new.

## How I choose

Rules: (1) the update changed more than the README, (2) the change is documented in a release notes file, (3) the maintainer responds when you file an issue.

That last bullet eliminates more candidates than the first two combined.

## What you'll find here

This month leaned hard on NLP and audio — see the picks above for what's freshest. CV updates were quieter; vision teams seem to be in foundation-model holding pattern.`,
  },
  {
    id: "col-012",
    slug: "low-resource-languages",
    title: "Low-resource languages — corpora & lexicons",
    description:
      "Genuinely useful corpora for languages with under 1M Wikipedia tokens.",
    curator: curators[2],
    tag: "Low-resource NLP",
    facets: {
      audience: "researchers",
    },
    datasetSlugs: [
      "multilegal-eu",
      "commoncrawl-curated-2024",
      "reddit-dialog-7m",
      "wikitext-103-refined",
      "arxiv-abstracts-2025",
    ],
    createdAt: "2026-03-12",
    updatedAt: "2026-04-20",
    note: `## The "is there anything in my language" question

If you work on an under-resourced language, the answer is usually "barely." The five corpora here are the closest thing to a starting kit.

## The picks

**MultiLegal-EU** is the gold-standard *parallel* corpus — sentence-aligned across 23 EU languages, with Maltese and Irish carrying enough text to actually train on.

**CommonCrawl-Curated-2024** is the only way to get pretraining-scale text in many low-resource languages, *but* the per-language filtering is up to you and the noise is real.

The rest are baselines — useful primarily as cross-lingual transfer anchors.

## What we still need

A community-curated South Asian corpus. Tamil, Telugu, Bengali, Marathi all have nothing comparable to the EU set. This is the highest-value gap in open NLP data right now.`,
  },
  {
    id: "col-013",
    slug: "synthetic-datasets-trustworthy",
    title: "Synthetic datasets you can trust",
    description:
      "Synthetic corpora whose generation methodology is documented well enough to actually audit.",
    curator: curators[2],
    tag: "Synthetic",
    facets: {
      function: "training",
      industry: "research",
      audience: "ml-engineers",
    },
    datasetSlugs: [
      "credit-risk-synth",
      "medical-notes-synthetic",
      "facemask-crowd",
      "openwebmath-plus",
    ],
    createdAt: "2026-02-26",
    updatedAt: "2026-04-15",
    note: `## Why this list

Synthetic data shipped without a methodology paper is essentially un-auditable — you can't tell if the generator is just memorizing a training distribution. The picks below all publish their generation process.

## The picks

**CreditRisk-Synth** is the cleanest example of "calibrated synthetic": aggregate statistics match a documented real source, but no individual is recoverable.

**MedicalNotes-Synthetic** is the only medical NLP corpus I'd let a hobbyist touch — zero PHI risk by construction.

**FaceMask-Crowd** is partly synthetic (compositing). The compositing pipeline is documented and the seams are visible if you look, which I prefer to invisible-and-undocumented.

**OpenWebMath-Plus** has a synthetic answer-key layer; the generation prompts and validation rules are public.

## What I won't recommend

Any "synthetic" dataset that doesn't disclose its generator architecture. The marketing copy is uniformly "indistinguishable from real" and the empirical answer is uniformly "no, you can tell from a kernel-density plot."`,
  },
]

interface CollectionFilters {
  function?: string
  industry?: string
  audience?: string
  /** "recently-updated" → updatedAt within the past 30 days. */
  freshness?: string
}

const _RECENT_DAYS = 30

function _matchesFilters(c: Collection, f: CollectionFilters): boolean {
  if (f.function && c.facets?.function !== f.function) return false
  if (f.industry && c.facets?.industry !== f.industry) return false
  if (f.audience && c.facets?.audience !== f.audience) return false
  if (f.freshness === "recently-updated") {
    const ageMs = Date.now() - +new Date(c.updatedAt)
    if (ageMs > _RECENT_DAYS * 24 * 60 * 60 * 1000) return false
  }
  return true
}

export function getCollections(filters?: CollectionFilters): Collection[] {
  if (!filters || Object.keys(filters).length === 0) return collections.slice()
  return collections.filter((c) => _matchesFilters(c, filters))
}

export function getCollectionBySlug(slug: string): Collection | null {
  return collections.find((c) => c.slug === slug) ?? null
}

export function getCollectionsByCurator(
  curatorId: string,
  excludeSlug?: string
): Collection[] {
  return collections.filter(
    (c) => c.curator.id === curatorId && c.slug !== excludeSlug
  )
}

export interface CollectionFacetOptions {
  /** Distinct ``facets.function`` values across the corpus. */
  functions: string[]
  /** Distinct ``facets.industry`` values across the corpus. */
  industries: string[]
  /** Static list — the "freshness" axis only has one knob today. */
  freshness: string[]
}

export function getCollectionFacets(): CollectionFacetOptions {
  const functions = new Set<string>()
  const industries = new Set<string>()
  for (const c of collections) {
    if (c.facets?.function) functions.add(c.facets.function)
    if (c.facets?.industry) industries.add(c.facets.industry)
  }
  return {
    functions: Array.from(functions).sort(),
    industries: Array.from(industries).sort(),
    freshness: ["recently-updated"],
  }
}
