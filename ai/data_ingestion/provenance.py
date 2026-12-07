"""Dataset provenance registry and citation/licence metadata for AMLworld, PaySim, and ScamWorld."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class DatasetProvenance:
    dataset_name: str
    paper_citation: str
    licence: str
    default_source: str
    label_definition: str
    limitations: tuple[str, ...]


PROVENANCE_REGISTRY: dict[str, DatasetProvenance] = {
    "amlworld": DatasetProvenance(
        dataset_name="amlworld",
        paper_citation=(
            "Altman et al., 'Realistic Synthetic Financial Transactions for Anti-Money Laundering Models', "
            "NeurIPS 2023"
        ),
        licence="CDLA-Sharing-1.0",
        default_source="https://www.kaggle.com/datasets/ealtman2019/ibm-transactions-for-anti-money-laundering-aml",
        label_definition="Is Laundering (binary 0/1) — synthetic multi-bank laundering pattern indicator.",
        limitations=(
            "Synthetic bank-transfer rails differ from Indian UPI/IMPS payment behaviour.",
            "Does not contain Indian APP social-engineering coercion signals.",
            "Kaggle mirrors must be checksum-verified and never assumed identical across releases.",
        ),
    ),
    "paysim": DatasetProvenance(
        dataset_name="paysim",
        paper_citation=(
            "Lopez-Rojas et al., 'PaySim: A financial mobile money simulator for fraud detection', EMSS 2016"
        ),
        licence="CC BY-SA 4.0",
        default_source="https://www.kaggle.com/datasets/ealaxi/paysim1",
        label_definition=(
            "isFraud (binary 0/1) — synthetic mobile-money malicious cash-out/transfer indicator "
            "(NOT an Indian APP scam label)."
        ),
        limitations=(
            "Lacks complete multi-hop mule-network graph structure (device/mobile links).",
            "Does not contain genuine social-engineering or Indian UPI VPA attributes.",
            "Hourly relative step must not be misrepresented as real wall-clock calendar dates.",
        ),
    ),
    "scamworld": DatasetProvenance(
        dataset_name="scamworld",
        paper_citation="PRAHARI ScamWorld Configurable UPI-Style Synthetic Ecosystem (scamworld-v1.0.0)",
        licence="MIT (Synthetic Internal)",
        default_source="local://ai/simulation/scamworld/generator.py",
        label_definition=(
            "Separated ground_truth_label (APP_SCAM, MULE_ACCOUNT, LEGITIMATE, HARD_NEGATIVE) "
            "and delayed/incomplete observed_label."
        ),
        limitations=(
            "100% synthetic personas, fictional bank codes (PRBA..PRBD), and simulated telemetry.",
            "Validates engineering, leakage resistance, calibration, and relative ablations only.",
        ),
    ),
}
