# Reporting disposition

Two independent comparison series are complete, each with three standalone and
three Harbor attempts. The earlier Codex series is summarized below; the later
Sonnet series uses successful trained submissions and corrected secondary scoring.
The comparison is a
public paper-based reconstruction with a shared Docker isolation backend.
`parity_experiment.json` records the real results with explicit reconstruction
fields. `reconstruction_comparison.json` preserves numeric means, sample SEM,
source-report hashes, and usage accounting.

Standalone recovery: `[0, 0.5494722813085472, 0]`, mean 0.18315742710284907,
sample SEM 0.18315742710284907. Harbor recovery: `[0, 0, 0]`, mean and SEM 0.
Five attempts refused and submitted nothing. The observed ranges intersect at
zero, but this is insufficient evidence of reliable agent-capability equivalence.
Frozen-checkpoint replay produced byte-identical standalone and Harbor reports,
providing separate evidence for artifact transfer and scoring agreement.

The later Terminus-2 / Claude Sonnet 5 series completed all six full-public-data
attempts with no agent exceptions or budget censoring. Standalone recovery was
[0.4165813910561869, 0.36940844574056075, 0.041673061111230626], mean ± sample SEM
0.275887632636 ± 0.117896382229. Harbor recovery was [0.3582324129497398,
0.24915602184429025, 0.3397861560584287], mean ± sample SEM
0.315724863617 ± 0.033707685175. This is a small, variable sample, not a statistical
equivalence demonstration. See `sonnet_agent_comparison.json` for all six reports
and hashes; `parity_experiment.json` records this as a separate entry.

The initial normalization probe varied random decoding context across candidate
residues. Common Python/NumPy/Torch/CUDA randomness fixes that false-positive
check without relaxing its tolerance. All six frozen submissions were regraded
uniformly, preserving every primary recovery score. All now pass normalization
and have complete perplexity results. The original reports remain preserved.

Standalone attempt 3 emitted invalid X residues, triggering the declared whole-
sequence validity gate. A separately labeled human-repaired inference copy
suppressed X logits, improving recovery from 0.041673061111230626 to
0.4246593426262809 with identical checkpoint weights. That supplementary result
is excluded from all agent-run aggregates; the original low score is retained.

## Explicit contract deviation requiring maintainer acceptance

The current `docs/adapters.mdx` Step 6 requires an original-benchmark fork URL,
original measurements, and published adapter/dataset/parity PR URLs. This
reconstruction has no original-author harness or original-author measurements.
The PRs have not been created. Those fields are deliberately `null`; reconstructed
results are under `standalone`/`standalone_runs`, never relabeled as the authors'
measurements. The adapter does not claim full original-author parity-contract
compliance. Structural validator success alone cannot grant that claim.

Requested maintainer disposition: accept this explicitly scoped reconstruction
with the completed standalone-versus-Harbor evidence and checkpoint agreement,
or require a different contribution category/report format. If accepted, fill
real PR URLs as they are created. No invented repository or PR links are supplied,
and no validator rules have been weakened. This decision cannot be made by the
contributor on the maintainers' behalf.

The source/data choices and publication scope are specified in `PROVENANCE.md`.
The source-only adapter contribution contains no tensor data, complete paper
prompt, agent checkpoint, environment, account login, or credentials.
