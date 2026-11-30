# Part VIII — Experimental Validation and Results Framework

This part defines how the GIM application of Part VII should be validated end-to-end, consolidating and extending the per-technique experiments of Parts III–IV into a single acceptance-test matrix, and specifying the recovery/failsafe verification the master plan requires.

## 51. Validation Experiment Matrix

| ID | Condition | Input experiment | Expected GIM state | Evaluation criterion |
|---|---|---|---|---|
| V1 | Normal GNSS operation | Baseline B1 | Trusted, continuously | Zero false "Degraded/Untrusted" transitions over 30 min |
| V2 | Weak-signal conditions | Baseline B2 | Trusted or brief Degraded only | No sustained Untrusted classification purely from attenuation |
| V3 | GNSS signal interruption | Power/antenna disconnect | Transition to explicit "unavailable," distinct from "untrusted" | GIM must not misreport loss-of-signal as spoofing |
| V4 | Simulated position manipulation | S1 | Untrusted within documented latency | Latency measured and reported, not assumed |
| V5 | Simulated velocity manipulation | Variant of S1/S6 with velocity-only offset | Untrusted or Degraded, per $s_{jump}$ on velocity channel | Confirm velocity-plausibility check fires independently of position check |
| V6 | Time anomalies | S5 | Degraded/Untrusted via $s_{time}$/$s_{clk}$ even with small position error | Confirms time/position are checked independently (Section 35) |
| V7 | Satellite inconsistency | S4 (incomplete multi-constellation spoof) | Untrusted via $s_{xcon}$ | Confirms cross-constellation detector functions as designed |
| V8 | GNSS data injection | S8 | Untrusted via checksum/plausibility layer, independent of RF-domain detectors | Confirms Section 6.B.1 layer catches what Sections 4.3–4.10 cannot |
| V9 | Receiver reset and reacquisition | Baseline B3, then S6 | Reduced trust / slower promotion to Trusted during the fix-age-gated window | Confirms Section 6.B.7 fix-age gating behaviour |
| V10 | IMU and GNSS disagreement | S9 | Degraded, trending Untrusted as divergence grows, bounded by the IMU drift window | Confirms EKF innovation gating activates and documents its time limit |
| V11 | Detection algorithm validation (carry-off) | S3 | At minimum Degraded; full Untrusted not guaranteed (Section 50) | Honest latency/sensitivity reporting, not a pass/fail claim beyond what the design supports |
| V12 | Recovery and failsafe verification | Transition back to genuine signal after V4/V8 | State returns to Trusted only after the persistence/re-acquisition criteria of Section 44.7/6.B.7 are met, not instantly | Confirms no premature re-trust immediately after an attack ends |

*Table 8.1 — GIM acceptance-test matrix, each row to be executed per the general Experiment template of Appendix C, with objective/equipment/procedure/data/evaluation/conclusion recorded for every run.*

## 52. Recovery and Failsafe Verification (V12 Detail)

**Objective.** Confirm the system does not instantly restore "Trusted" status the moment a spoofing signal is removed, since an attacker could exploit instant recovery by alternating spoofed and genuine signal to repeatedly reset detection state. **Procedure.** After any of V4, V7 or V8, cease the spoofing stimulus and continue logging; record the time and number of consecutive consistent, plausible fixes required before the state machine (Section 45) returns to Trusted. **Evaluation.** The observed recovery behaviour should match the persistence-window design of Section 44.7/6.B.7; if it does not, the implementation — not the architecture — is at fault, and the discrepancy should be logged and fixed before further validation.

## 53. Data to Record for Every Validation Run

Timestamped raw NMEA/UBX stream; all six per-epoch anomaly scores ($s_{jump}, s_{cn0}, s_{clk}, s_{xcon}, s_{time}, s_{ekf}$); combined $P_{\text{spoof}}(t)$; state-machine transitions with timestamps; IMU raw data; operator notes on simulator/attenuator configuration; shielding-verification record per the Part IV safety checklist.

## 54. Reporting Format for Results

Each validation run should be reported with: objective, configuration (receiver, firmware version, antenna, simulator scenario), a time-series plot of $P_{\text{spoof}}(t)$ against the ground-truth attack-onset time, measured detection latency (if detected) or explicit non-detection (if not, as expected for part of V11), and a one-paragraph conclusion stating whether the result is consistent with the architecture's documented capabilities and limitations (Part VII, Section 50) — this report template itself constitutes Appendix D.

## 55. Interpreting Results Responsibly

A successful detection in V1–V10 demonstrates the architecture functions as designed against the specific, bench-scale stimuli used; it does not demonstrate performance against a real, sustained, professionally executed over-the-air attack, which this report's safety constraints (Part III/IV) deliberately do not reproduce. Any report of these results should carry forward the evidence-labelling convention of Section 0 and should not claim field-validated or certified performance.
