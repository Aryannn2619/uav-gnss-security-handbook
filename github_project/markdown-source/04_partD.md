# Part IV — Practical Laboratory Experiment Framework

Part III embedded a laboratory-safe procedure within each technique. This part consolidates those into a reusable bench architecture and equipment list so the experiments can be run as a coherent programme rather than one-off tests, and adds the environmental/signal-quality baseline experiments needed before any spoofing trial is meaningful.

## 20. Reference Bench Architecture

A minimal, safe, reproducible bench consists of:

1. **Signal source**: either (a) a GNSS RF constellation simulator (hardware simulator or SDR running an open-source generator such as GPS-SDR-SIM against a scenario file) for synthetic trials, or (b) a passive recording antenna plus SDR for meaconing/replay capture, used only for *reception*, never transmission, outdoors.
2. **Conducted RF path**: coaxial cable, fixed attenuator(s) sized to bring simulator output into the receiver's rated input range, inside a shielded enclosure (e.g., a small screened box or Faraday bag rated for L1-band attenuation) whenever a simulator or replay source is active.
3. **Device under test (DUT)**: NEO-M8N, SE100 or NEO-M6N module, each on its own breakout with verified power supply and antenna-bias configuration per its datasheet.
4. **Logging host**: a laptop or single-board computer running u-center (for UBX), a serial logger, or `pyubx2`/`pynmea2`-based Python logging, time-stamped against the host clock and, where available, the receiver's own PPS output.
5. **Independent reference (for Experiments 10–12)**: a low-cost IMU (e.g., an MPU-6050/9250-class board) and, optionally, a second known-good GNSS receiver or a surveyed static benchmark position, to provide ground truth independent of the DUT.

*Figure 4.1 — Bench block diagram: [Signal source] → [Attenuator] → [Shielded enclosure containing DUT] → [Serial/UBX] → [Logging host] ← [IMU/reference, independent path].*

## 21. Baseline Experiments (Required Before Any Spoofing Trial)

**Experiment B1 — Open-sky baseline.** Objective: characterise each receiver's nominal C/N0 distribution, DOP, fix type stability and position scatter under normal operation, to give every later anomaly detector a reference against which to set thresholds. Equipment: DUT with a clear-sky antenna view, logging host. Procedure: log continuously for at least 30 minutes, static. Data to record: per-satellite C/N0 time series, HDOP/VDOP/PDOP, fix type, 2-D position scatter, reported horizontal/vertical accuracy. Evaluation: establish mean and standard deviation for each metric; these become the thresholds referenced throughout Part V.

**Experiment B2 — Weak-signal / partial-obstruction baseline.** Objective: distinguish ordinary signal degradation (attenuated antenna, partial sky obstruction) from spoofing symptoms, since both can lower C/N0 or raise DOP. Procedure: repeat B1 with a controlled attenuator inserted between antenna and receiver, or with a deliberate partial obstruction, at two or three known attenuation levels. Evaluation: confirm that weak-signal conditions raise DOP/lower C/N0 gradually and uniformly across satellites, in contrast to the discontinuous or selectively anomalous patterns expected from spoofing (Part III), establishing the discriminating signature used in Section 4.3–4.4.

**Experiment B3 — Receiver reset/reacquisition baseline.** Objective: characterise normal cold-start and warm-start time-to-first-fix and the fix-quality trajectory during reacquisition, which Part III Technique 7 exploits. Procedure: power-cycle the DUT under genuine open-sky signal five times, logging time-to-first-fix, fix-type progression (no fix → 2D → 3D) and initial accuracy estimate each time. Evaluation: establish a normal reacquisition-time distribution for later comparison against an acquisition-stage-attack trial.

## 22. Spoofing/Anomaly Experiments (Mapped to Part III Techniques)

Experiments S1–S7 below are the consolidated, numbered laboratory procedures already specified in Part III, restated here with standard experiment headers for direct use as a laboratory worksheet:

| Experiment | Corresponds to | Objective (one line) |
|---|---|---|
| S1 — Un-synchronised counterfeit injection | Technique 1 | Demonstrate position/velocity discontinuity on capture by a stronger, un-synchronised counterfeit signal |
| S2 — Recorded-signal replay | Technique 2 | Demonstrate receiver cannot distinguish replayed-genuine from live-genuine signal |
| S3 — Synchronised carry-off | Technique 3/8 | Demonstrate smooth, non-discontinuous position drift defeating jump detectors |
| S4 — Single- vs multi-constellation spoofing | Technique 5 | Demonstrate cross-constellation check catches incomplete spoofing but not complete spoofing |
| S5 — Targeted small-offset / time-only attack | Technique 6 | Demonstrate time and position anomalies can be induced independently |
| S6 — Acquisition-window attack | Technique 7 | Demonstrate vulnerability specifically at cold-start/reacquisition |
| S7 — Navigation-message corruption | Technique 9 | Demonstrate position error from ephemeris manipulation alone |
| S8 — Serial data-path injection | Technique 10 | Demonstrate downstream acceptance of a checksum-valid, factually altered NMEA message |

For each, use the objective/equipment/procedure/expected-observations/data-to-record/evaluation-criteria/conclusions structure given in its Part III subsection; this table exists so the experimental programme can be run and reported against a single consistent worksheet template (reproduced in Appendix C).

## 23. IMU/GNSS Disagreement Experiment (Ground Truth for Detection Validation)

**Experiment S9 — IMU–GNSS cross-check under spoofing.** Objective: quantify how quickly and by how much an inertial dead-reckoning estimate diverges from a spoofed GNSS position, to size the time-window and threshold parameters for the sensor-fusion-based detector of Section 6.C and the Integrity Monitoring application of Part VII. Equipment: DUT, IMU, logging host capable of timestamp-aligning both streams (ideally via the DUT's PPS output). Procedure: run Experiment S1 or S3 while simultaneously running a simple strapdown dead-reckoning integration from the IMU (even a basic constant-velocity propagation is sufficient for this bench-scale test); log the GNSS-reported position and the dead-reckoning position side by side. Data to record: divergence (m) vs. time since spoofing onset, for both the discontinuous (S1) and gradual (S3) cases. Evaluation criteria: establish, empirically for this specific bench IMU, the divergence-vs-time curve that a later real-time detector must be sensitive enough to catch before divergence exceeds an operationally meaningful bound; document that IMU drift itself grows with time absent GNSS aiding, so this detector has its own limited time window (Section 6.C.4) — it is not a permanent substitute for GNSS integrity, only a bridge.

## 24. Receiver Comparative Experiment

**Experiment S10 — Cross-receiver vulnerability comparison.** Objective: directly compare NEO-M6N, NEO-M8N and SE100 responses to the same Experiment S1 (simplistic counterfeit) and S4 (multi-constellation) stimuli, to validate the comparative claims of Part II Table 2.1 empirically rather than by datasheet inference alone. Procedure: run S1 against all three DUTs under identical simulator/attenuation settings; run S4 against the NEO-M8N and SE100 only (NEO-M6N cannot track multiple constellations, so this experiment does not apply to it — record this as a structural, not a procedural, limitation). Evaluation: confirm or refute the datasheet-derived expectation that multi-constellation receivers show a detectable inconsistency under incomplete spoofing while the single-constellation NEO-M6N has no equivalent internal check available at all.

## 25. Laboratory Safety and Ethics Checklist

Before any experiment in this Part is run:

- [ ] Confirm no antenna is connected to any signal-generating equipment; confirm with a spectrum analyser or field-strength meter that no RF is detectable outside the shielded enclosure.
- [ ] Confirm the DUT's own antenna (if used for passive reception in Experiment S2's recording phase) is in a location with no risk of being mistaken for, or interfering with, an operational navigation receiver.
- [ ] Confirm local spectrum/telecom regulations (in India, the applicable Department of Telecommunications/WPC provisions) and any institutional RF-safety policy are satisfied for conducted RF generation at the power levels used, even though no signal leaves the shielded path.
- [ ] Record a signed test log identifying operator, date, equipment, and shielding verification for every session — this is both good experimental practice and the documentary basis for the "not independently tested in this report" disclosure in Section 0.
- [ ] Never connect this bench's signal source to any antenna, nor operate it in a location or configuration where it could affect an aircraft, vehicle or other operational GNSS user.
