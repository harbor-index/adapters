# Sources and reconstruction choices

This adapter implements the ProteinMPNN abstract-only condition using public
resources. It does not claim the authors' exact data, evaluator, or published
scores. Machine-readable source hashes and transformations are in
`provenance.json`.

## Prompt

The source is `prompts/pmpnn_abstract_only.txt` in the user-supplied source archive
for [ReproBAIT v1](https://arxiv.org/abs/2610.19810v1), by Shiv Muthupandiyan,
Tolga H. Dur, Mac Walker, Timo Flesch, Mahmoud Ghanem, Steph Suddell,
Giles Harper-Donnelly, Sophie Rose, Jasper Götting, Coleman Breen, and Jake Pencharz.
The arXiv record links to [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
Source archive SHA-256:
`2b87c97c9b4c630a8a029da5a055e6d2dd8e4c0d34cef376848ef46290c83125`.
Prompt SHA-256:
`796418d68b12ad846538ec495ed8f30a8de9d8c4c90c66232d1c9ed7b3b5b09c`.

The adapter receives the prompt as an external input. It adds its own interface,
training-layout, scoring, and runtime-scope descriptions. The comparison's rendered
instruction SHA-256 is
`d2e1ae0494426a93403fc5ce2a72a4112ee6ce12fa553ae083b293bfa209f832`.
All six runs used these same rendered instructions and Codex base instructions.
The source prompt's abstract section is benchmark input; this adapter does not
independently certify it as the verbatim abstract of the ProteinMPNN publication.
Third-party material embedded in the paper retains its applicable rights; the
paper's license is not represented as a new license grant for every quoted source.
The complete paper and prompt are not included in the adapter package.

## Public data

The external tensor archive is linked by the
[pinned ProteinMPNN training README](https://github.com/dauparas/ProteinMPNN/blob/8907e6671bfbfc92303b5f79c4b5e6ce47cdef57/training/README.md),
which credits Ivan Anishchanko for training-set curation. The archive is downloaded
from `https://files.ipd.uw.edu/pub/training_sets/pdb_2021aug02.tar.gz`; its SHA-256 is
`84d51d0b9224011db8deeab8b83e96f092830aaf6a1f538b1d94b0144f295714`.

[wwPDB](https://www.wwpdb.org/about/usage-policies) publishes PDB archive data under
CC0 1.0 and encourages attribution of the original structure authors. The upstream
ProteinMPNN software/documentation is MIT licensed. These statements have separate
scopes: the MIT software notice is not asserted as a blanket license for the tensor
archive or curated cluster annotations. No separate archive-specific grant was
identified in the inspected documentation. This contribution distributes adapter
code and preparation recipes, not that archive or its derived tensor bundles.
Any later hosted dataset redistribution needs its own source/terms assessment.

The archive contains repeated index entries. Preparation uses the final index:
555,720 chains. The agent receives 519,261 training and 18,322 validation chains;
all PDBs associated with official test clusters are excluded. Scoring contains
18,059 usable public cases; the reported development comparison uses 128 cases
selected independently of agent outputs. An audit found zero chain or PDB overlap
between these 128 cases and the actual agent input index.

Appendix A describes 51,000 CATH monomers in mmCIF with CATH-superfamily splitting,
whereas the supplied prompt describes the upstream tensor layout. We explicitly
choose the publicly reproducible tensor/sequence-cluster protocol. This is a
documented reconstruction choice, not a claim that those datasets are equivalent.

## Code, weights, and hardware

The interface, grader, worker, and from-scratch baselines are independent local
implementations developed with Codex assistance. The agent did not receive the
upstream ProteinMPNN implementation or pretrained weights. The successful agent
checkpoint is a separately recorded output, not a bundled pretrained solver.
Neither tensors nor model checkpoints are included in the adapter wheel.

The comparison used one H100 NVL instead of the paper's 24 GB A10G. The container
image digest, Harbor version, source hashes, and scoring condition are recorded in
`provenance.json`. These results are not a paper-matched hardware comparison.
