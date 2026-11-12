# Fixed CPU verification fixture

Run `python target.py` from the source root. The command prints the number of samples in a fixed four-value dataset. The expected output is `sample_count=4`.

Run `python -u slow_target.py` for the interrupted-service case. It prints the same fixed result immediately, then remains active for 30 seconds.

The Windows acceptance test substitutes `fault_install.py` for its reviewed fixture-only installer command at the process boundary. It generates a reproducible download-read timeout without contacting a package index or installing a distribution.
