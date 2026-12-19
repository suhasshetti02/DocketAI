# DocketAI Benchmark Evaluation (`split=all`)

| Metric | Value |
|---|---|
| Total contracts | 32 |
| Risk Precision | 1.0000 |
| Risk Recall | 1.0000 |
| Risk F1 | 1.0000 |
| Laziness Score (lower is better) | 0.0000 |
| Clean False-Positive Rate (lower is better) | 0.0000 |
| Conflict Precision | 1.0000 |
| Conflict Recall | 1.0000 |
| Conflict F1 | 1.0000 |
| Jurisdiction / Sub-Jurisdiction Leakage Rate | 0.0000 |
| Latency P50 (ms) | 2024.73 |
| Latency P95 (ms) | 3709.60 |

## Per-Contract Diagnostics

| ID | Category | Scope | High Flags | Status | Issues | Latency (ms) |
|---|---|---|---|---|---|---|
| `bench_01_in_nda_scope_trap` | unfavorable_trap | india/nda_service | 1 | PASS | — | 4407.3 |
| `bench_02_in_nda_payment_trap` | unfavorable_trap | india/nda_service | 1 | PASS | — | 2024.7 |
| `bench_03_in_nda_indemnity_trap` | unfavorable_trap | india/nda_service | 1 | PASS | — | 2038.5 |
| `bench_04_in_nda_conf_perpetual_trap` | unfavorable_trap | india/nda_service | 1 | PASS | — | 2989.0 |
| `bench_05_in_nda_dpdp_trap` | unfavorable_trap | india/nda_service | 1 | PASS | — | 2501.7 |
| `bench_06_in_nda_noncompete_trap` | unfavorable_trap | india/nda_service | 1 | PASS | — | 3362.8 |
| `bench_07_uk_nda_ucta_death_trap` | unfavorable_trap | uk/nda_service | 2 | PASS | — | 3709.6 |
| `bench_08_uk_rent_section21_trap` | unfavorable_trap | uk/rental_tenancy | 1 | PASS | — | 3364.1 |
| `bench_09_uk_rent_structural_repair_trap` | unfavorable_trap | uk/rental_tenancy | 1 | PASS | — | 2397.5 |
| `bench_10_uk_rent_deposit_unprotected_trap` | unfavorable_trap | uk/rental_tenancy | 1 | PASS | — | 2109.6 |
| `bench_11_in_nda_clean_negated_payment` | clean_negated | india/nda_service | 0 | PASS | — | 1762.5 |
| `bench_12_in_nda_clean_negated_liability` | clean_negated | india/nda_service | 0 | PASS | — | 1769.8 |
| `bench_13_in_nda_clean_word_traps` | clean_negated | india/nda_service | 0 | PASS | — | 2500.5 |
| `bench_14_uk_nda_clean_ucta_carveout` | clean_negated | uk/nda_service | 0 | PASS | — | 1915.0 |
| `bench_15_uk_nda_clean_no_autorenew` | clean_negated | uk/nda_service | 0 | PASS | — | 1947.4 |
| `bench_16_in_rent_clean` | clean_negated | india/rental_tenancy | 0 | PASS | — | 1987.8 |
| `bench_17_uk_rent_clean` | clean_negated | uk/rental_tenancy | 0 | PASS | — | 2358.0 |
| `bench_18_in_nda_clean_data_protection` | clean_negated | india/nda_service | 0 | PASS | — | 1624.9 |
| `bench_19_conflict_cap_vs_indemnity` | contradiction | india/nda_service | 1 | PASS | — | 2425.1 |
| `bench_20_conflict_payment_deadline` | contradiction | uk/nda_service | 0 | PASS | — | 2491.9 |
| `bench_21_conflict_notice_period` | contradiction | uk/rental_tenancy | 0 | PASS | — | 2477.3 |
| `bench_22_conflict_governing_law` | contradiction | india/nda_service | 0 | PASS | — | 1358.7 |
| `bench_23_conflict_term_autorenew` | contradiction | india/nda_service | 0 | PASS | — | 2671.5 |
| `bench_24_conflict_deposit_amount` | contradiction | india/rental_tenancy | 0 | PASS | — | 1962.0 |
| `bench_25_nonconflict_subordinated_indemnity` | contradiction_lookalike | india/nda_service | 0 | PASS | — | 1529.5 |
| `bench_26_nonconflict_return_vs_termination_notice` | contradiction_lookalike | uk/nda_service | 0 | PASS | — | 1801.1 |
| `bench_27_isolation_india_with_uk_affiliate` | jurisdiction_isolation | india/nda_service | 0 | PASS | — | 1283.6 |
| `bench_28_isolation_mumbai_lease_no_karnataka` | jurisdiction_isolation | india/rental_tenancy | 0 | PASS | — | 1840.0 |
| `bench_29_isolation_delhi_lease_no_karnataka` | jurisdiction_isolation | india/rental_tenancy | 0 | PASS | — | 1425.4 |
| `bench_30_isolation_uk_with_india_vendor` | jurisdiction_isolation | uk/nda_service | 0 | PASS | — | 1474.6 |
| `bench_31_mismatch_uk_doc_run_as_india` | jurisdiction_isolation | india/nda_service | 0 | PASS | — | 1197.1 |
| `bench_32_mismatch_india_doc_run_as_uk` | jurisdiction_isolation | uk/nda_service | 0 | PASS | — | 2555.2 |
