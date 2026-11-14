# MO reviewed synthetic experiments

The reproduction service supplies a fingerprinted JSON protocol to `evaluator.py`. The program has no network, installation, shell, or input-file options. Standard-library methods use CPU only and require Python >= 3.10. Selecting the optional MABWiser adapter requires an existing installation.

Each plan includes its own generated `variant.py`. The candidate comes from a reviewed template with numeric parameters. The evaluator verifies its exact bytes against the approved fingerprint before importing the fixed module name. The evaluator, baseline and templates travel with the same immutable source snapshot for later inspection.

- The bandit study uses three Bernoulli arms and one abrupt change. The evaluator creates a common reward table for both methods for each repeat. Each method sees only the reward of the action it selected. Dynamic pseudo-regret uses the known synthetic means inside the evaluator.
- The coverage study compares intervals for the mean of an exponential population. Each outer draw yields one sample for both methods. The bootstrap method resamples only that sample. The evaluator compares each interval with the population mean of 1.
- The output is one `MO_RESEARCH_RESULT` evidence line. It contains measured values, repeat-level samples, and timing. Exiting successfully proves the reviewed comparison produced observations, regardless of which method performed better.
