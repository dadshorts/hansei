# Attribution & Data Hygiene Policy

## Master Evaluation Dataset

- **Dataset:** Incident management process enriched event log (UCI Machine Learning Repository, Dataset ID 498)
- **Citation:** Amaral, Fantinato, Peres. *Incident management process enriched event log*. UCI Machine Learning Repository.
- **DOI:** [`10.24432/C57S4H`](https://doi.org/10.24432/C57S4H)
- **Source URL:** https://archive.ics.uci.edu/dataset/498/incident+management+process+enriched+event+log
- **License:** Creative Commons Attribution 4.0 International (CC BY 4.0) — https://creativecommons.org/licenses/by/4.0/

## Anonymization Note

The UCI 498 event log is published by the dataset authors with anonymized identifiers and operational incident attributes. Hansei does not enrich the dataset with external personally identifiable information (PII) and operates strictly on synthetic/derived case identifiers during evaluation runs.

## Local-Only Data Policy

1. **No raw dataset commits:** The master CSV (`agent-loop-data/uci-498/incident_event_log.csv`) and any downloaded `.zip` archives are excluded via `.gitignore` (`*.csv`, `*.zip`, `data/*.csv`, `data/*.zip`) and must never appear in `git ls-files`.
2. **No Google Drive uploads:** Raw UCI 498 files stay strictly on the local Windows workstation and are never uploaded to Google Drive or mounted inside Google Colab runtimes.
3. **Ephemeral job payloads only:** Remote Colab execution receives only minimal, self-contained task payloads under `/content/hansei_job/` and discards runtime state on teardown.
