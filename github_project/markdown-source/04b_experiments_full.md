
## 26. Full Experiment Worksheets (Objective / Equipment / Software / Configuration / Procedure / Observations / Data / Evaluation / Conclusions)

This section restates every experiment introduced in Sections 21–24 in the complete worksheet format specified by the governing research brief, so each can be executed directly from this report without cross-referencing Part III.

### Experiment B1 — Open-Sky Baseline

**Objective.** Establish nominal C/N0, DOP, fix-type stability and position-scatter statistics for each DUT, to set thresholds used throughout Part V/VII.
**Required equipment.** DUT (NEO-M8N, NEO-M6N or SE100) on breakout board; open-sky-rated patch or helical antenna; stable 5 V/3.3 V bench supply per datasheet; logging host.
**Software requirements.** u-center (Windows) or `pyubx2`/`pynmea2`-based Python logger; spreadsheet or Python/Pandas for post-processing.
**Experimental configuration.** DUT static, antenna with unobstructed view of at least 120° of sky, away from large reflective structures; default firmware configuration unless otherwise noted.
**Procedure.** (1) Power on and allow receiver to reach stable 3D fix. (2) Log continuously for 30 minutes at the receiver's maximum configured update rate. (3) Record ambient conditions (location, approximate obstruction, time of day, approximate satellite geometry from any almanac tool if available).
**Expected observations.** Stable 3D fix after initial acquisition; C/N0 values clustering by elevation angle (higher-elevation satellites generally stronger); HDOP/VDOP/PDOP within typical open-sky ranges for the receiver generation; position scatter on the order of a few metres.
**Data to record.** Per-epoch: fix type, position, velocity, HDOP/VDOP/PDOP, per-satellite C/N0 and elevation/azimuth where available, clock bias if exposed.
**Evaluation criteria.** Compute mean and standard deviation of C/N0 (overall and per-satellite), DOP, and position scatter; these become $\sigma_{\text{baseline}}$ and related constants referenced in Section 45.
**Conclusions to draw.** A quantitative, receiver-specific nominal-operation profile against which every later anomaly score is normalised; without this experiment, every detector threshold in Part V/VII is an unvalidated guess.

### Experiment B2 — Weak-Signal / Partial-Obstruction Baseline

**Objective.** Characterise ordinary signal degradation to distinguish it from spoofing symptoms.
**Required equipment.** As B1, plus a calibrated RF attenuator (0–30 dB, step-selectable) inserted between antenna and receiver, or a physical partial obstruction (e.g., a building corner) usable at a fixed, repeatable geometry.
**Software requirements.** As B1.
**Experimental configuration.** Three conditions: (a) 0 dB (= B1 baseline), (b) 10 dB attenuation, (c) 20 dB attenuation; 10 minutes logging per condition.
**Procedure.** Insert attenuator at each step, allow re-stabilisation (watch for temporary fix-type regression), then log.
**Expected observations.** Gradual, roughly uniform C/N0 reduction across all tracked satellites proportional to attenuation; gradual DOP increase as weaker satellites drop below tracking threshold; no sudden position discontinuity.
**Data to record.** As B1, per attenuation condition.
**Evaluation criteria.** Confirm the uniform-but-gradual signature (used to set the "high mean AND low variance" conjunctive condition in Section 42's C/N0-uniformity pseudocode, which should NOT fire under this experiment).
**Conclusions to draw.** Defines the normal-degradation envelope that any spoofing-detection threshold must sit outside of to avoid false alarms under ordinary partial-obstruction flight conditions.

### Experiment B3 — Receiver Reset / Reacquisition Baseline

**Objective.** Characterise normal cold/warm-start behaviour, the window Technique 7 exploits.
**Required equipment.** As B1.
**Software requirements.** As B1, with timestamp logging from power-on.
**Experimental configuration.** Open-sky, genuine signal only.
**Procedure.** Power-cycle the DUT five times, each time logging from power-on until stable 3D fix with reported accuracy below a chosen stable threshold; separately, for warm-start, briefly disconnect/reconnect the antenna without removing power, five repetitions.
**Expected observations.** Cold start typically tens of seconds to first fix (receiver- and almanac/ephemeris-cache-dependent); warm start (antenna reconnect only) typically faster.
**Data to record.** Time-to-first-fix, fix-type progression timestamps, initial reported accuracy trajectory, for all ten runs.
**Evaluation criteria.** Establish the mean/distribution of normal reacquisition time, for comparison against Experiment S6.
**Conclusions to draw.** Sets the duration of the "freshly acquired, lower-trust" window used in the fix-age gating logic of Section 6.B.7/44.

### Experiment S1 — Un-Synchronised Counterfeit Injection (Technique 1)

**Objective.** Demonstrate position/velocity discontinuity when a stronger, un-synchronised counterfeit signal captures the receiver.
**Required equipment.** GNSS simulator (hardware or SDR + GPS-SDR-SIM-class software) with scenario-file capability; fixed attenuator(s); shielded enclosure; DUT; logging host.
**Software requirements.** Simulator scenario-generation tool; receiver logger as above.
**Experimental configuration.** DUT inside shielded enclosure, fed only by the simulator via coaxial/attenuated path (no live sky signal present, to make the capture event unambiguous for this first experiment).
**Procedure.** (1) Broadcast a genuine, static-position scenario for 5 minutes; confirm stable fix. (2) At a logged timestamp, switch the scenario file to a different static position 2 km away, same signal power. (3) Continue logging 5 minutes.
**Expected observations.** Discontinuous position jump at switch time; possible brief reacquisition event; C/N0 largely unchanged (same simulator, same power) — this is a deliberate control variable distinguishing S1 from the uniformity-focused signature discussed for over-the-air attacks.
**Data to record.** Full UBX-NAV-PVT/NMEA stream across the switch event; exact switch timestamp from simulator log.
**Evaluation criteria.** Position discontinuity magnitude and timing precisely match the commanded 2 km scenario change; $s_{jump}$ (Section 42) correctly flags the event.
**Conclusions to draw.** Confirms the most basic spoofing vulnerability and validates the position/velocity-jump detector's correct operation under a clean, controlled stimulus before using it as a reference in the more subtle experiments (S3, S6) that follow.

### Experiment S2 — Recorded-Signal Replay (Technique 2)

**Objective.** Demonstrate that the receiver cannot distinguish a replayed genuine signal from a live genuine signal.
**Required equipment.** Wideband SDR capable of L1 recording and coherent playback, with sufficient storage for the recording duration; antenna for the (passive, receive-only) recording phase; attenuator and shielded enclosure for playback.
**Software requirements.** SDR recording/playback software (e.g., GNU Radio or vendor-specific capture tools); receiver logger.
**Experimental configuration.** Recording phase: outdoor, open-sky, passive reception only, at a precisely surveyed or GNSS-logged reference location "Site A." Playback phase: indoors, shielded enclosure, DUT fed via cable from the recorded file.
**Procedure.** (1) Record 10 minutes of live L1 signal at Site A, noting Site A's own independently known coordinates. (2) In a separate session, play back the recording into the DUT and log its resulting fix. (3) Compare DUT's reported position/time against Site A's known coordinates and the true recording start time.
**Expected observations.** DUT reports Site A's coordinates and a time consistent with the recording epoch (plus any deliberately introduced playback delay), not the true bench location/time.
**Data to record.** DUT fix during playback; Site A reference coordinates; recording and playback timestamps; any deliberately introduced delay.
**Evaluation criteria.** Reported position matches Site A within ordinary standard-precision accuracy; reported time offset matches the introduced delay.
**Conclusions to draw.** Confirms meaconing defeats the receiver regardless of civil-signal "genuineness," motivating detection approaches (independent time reference, Section 33) that do not rely on the signal being synthetic.

### Experiment S3 — Synchronised Carry-Off (Technique 3/8)

**Objective.** Demonstrate smooth, non-discontinuous position drift that defeats simple jump detection.
**Required equipment.** Phase-coherent GNSS simulator capable of scenario-file code/Doppler ramping synchronised to a reference signal; attenuator; shielded enclosure; DUT; IMU (for the companion Experiment S9 run concurrently if desired).
**Software requirements.** Simulator scenario tool with ramp/trajectory scripting; receiver and IMU logging.
**Experimental configuration.** DUT tracking a stationary reference scenario; counterfeit signal introduced synchronised at zero offset, then ramped.
**Procedure.** (1) Establish stable fix on reference scenario. (2) Introduce synchronised counterfeit signal at slightly higher power, zero initial offset. (3) Ramp counterfeit's simulated position away from truth at a slow rate (e.g., 0.5–2 m/s equivalent) over 10+ minutes while logging UBX-NAV-PVT and UBX-NAV-SAT. (4) Identify the capture point and subsequent drift profile.
**Expected observations.** No discontinuity in reported position/velocity; smooth drift tracking the commanded ramp; possible transient C/N0 excursion at the capture moment only.
**Data to record.** Full PVT/satellite stream; commanded ramp profile from simulator log, for direct comparison.
**Evaluation criteria.** Reported trajectory tracks the commanded ramp with no discontinuity exceeding the Experiment B1 noise floor; $s_{jump}$ (Section 42) does **not** fire, demonstrating its documented limitation.
**Conclusions to draw.** The central finding motivating sensor fusion (Section 6.C) and EKF innovation gating (Section 45/51) as the primary defence against this technique, since discontinuity-based detection is shown here to fail by design.

### Experiment S4 — Single- vs. Multi-Constellation Spoofing (Technique 5)

**Objective.** Demonstrate that cross-constellation comparison catches incomplete spoofing but not complete, coherent multi-constellation spoofing.
**Required equipment.** Multi-constellation-capable simulator; attenuator; shielded enclosure; DUT (NEO-M8N or SE100 only — NEO-M6N cannot run this experiment, Section 24).
**Software requirements.** Simulator with per-constellation scenario control; receiver logger with constellation-tagging of tracked satellites.
**Experimental configuration.** Trial (a): simulator broadcasts spoofed GPS only; other constellations either genuine (if the simulator can mix sources) or simply not broadcast at all, producing an incomplete/inconsistent satellite set. Trial (b): simulator broadcasts a consistent false trajectory across all tracked constellations.
**Procedure.** Run each trial for 10 minutes, logging constellation-tagged satellite data throughout; implement the cross-constellation position-comparison check of Section 42 in post-processing if not available in real time.
**Expected observations.** Trial (a): per-constellation subset solutions (where enough satellites per constellation are available) disagree; Trial (b): no disagreement.
**Data to record.** Per-constellation satellite subsets and, where computable, per-constellation position solutions, for both trials.
**Evaluation criteria.** The cross-constellation check (Section 34/42) correctly flags Trial (a) and correctly does not flag Trial (b) given the data as constructed.
**Conclusions to draw.** Confirms both the value and the explicit limitation of multi-constellation tracking as a defence — valuable against incomplete attacks, ineffective against a sufficiently thorough one (Section 13).

### Experiment S5 — Targeted Small-Offset / Time-Only Attack (Technique 6)

**Objective.** Demonstrate that time and position anomalies can be induced independently of each other.
**Required equipment/software/configuration.** As S1, with scenario control over clock offset independent of position offset.
**Procedure.** Hold simulated position error constant at a small magnitude (e.g., 10–30 m, below the local jump-detection threshold established from B1/S1) while varying simulated clock offset; log PPS timing (where available) against UBX-NAV-TIMEUTC/UBX-TIM-TP, and position error, across several clock-offset steps.
**Expected observations.** Position-jump detector does not fire (offset deliberately kept small); time-anomaly detector (Section 33) does fire as clock offset is stepped.
**Data to record.** Position error, PPS/time-message timestamps vs. host reference clock, for each clock-offset step.
**Evaluation criteria.** Confirmed independence: $s_{time}$ responds to clock-offset steps while $s_{jump}$ remains near zero throughout.
**Conclusions to draw.** Justifies treating time-domain and position-domain anomaly detection as separate, non-substitutable channels in the combined scoring of Section 45.

### Experiment S6 — Acquisition-Window Attack (Technique 7)

**Objective.** Demonstrate vulnerability specifically during cold-start/reacquisition.
**Required equipment/software.** As S1, plus the ability to power-cycle or disconnect/reconnect the DUT's antenna while the counterfeit signal is already present.
**Experimental configuration.** Counterfeit simulator signal present throughout; DUT power-cycled or antenna-reconnected during exposure.
**Procedure.** Power-cycle (or disconnect/reconnect antenna on) the DUT five times with the counterfeit signal active throughout; log time-to-first-fix and whether the first valid fix matches the counterfeit trajectory.
**Expected observations.** DUT acquires the counterfeit signal on cold/warm start with no fix-quality indication distinguishing it from a genuine cold start; time-to-first-fix comparable to the Experiment B3 baseline.
**Data to record.** Time-to-first-fix, first-fix coordinates vs. commanded counterfeit position, for all five runs; comparison against B3 baseline distribution.
**Evaluation criteria.** First fix matches the counterfeit trajectory in all runs; time-to-first-fix statistically indistinguishable from B3.
**Conclusions to draw.** Confirms that fix-age/novelty alone is not a usable authenticity signal without an independent reference (Section 6.B.7's fix-age gating only reduces *trust*, it does not by itself *detect* an acquisition-stage attack — it must be paired with another detector).

### Experiment S7 — Navigation-Message Corruption (Technique 9)

**Objective.** Demonstrate position error attributable to ephemeris manipulation alone, holding ranging-code timing nominal.
**Required equipment/software.** Simulator capable of custom navigation-message content (modifiable ephemeris parameters) independent of ranging-code timing; attenuator; shielded enclosure; DUT.
**Experimental configuration.** Two trials with identical ranging-code timing: (a) genuine ephemeris, (b) deliberately altered ephemeris for one satellite (e.g., a modified orbital-radius term).
**Procedure.** Run each trial 10 minutes; log per-satellite pseudorange residuals (where exposed) and overall position error.
**Expected observations.** Trial (b) shows an elevated residual for the affected satellite and a measurable overall position error not present in Trial (a).
**Data to record.** Per-satellite residuals and position error, both trials.
**Evaluation criteria.** Position error in Trial (b) attributable to the ephemeris change via the residual pattern, confirmed by comparison with Trial (a)'s otherwise-identical configuration.
**Conclusions to draw.** Demonstrates ranging-code integrity is necessary but not sufficient; navigation-message-level validation (where raw data access permits a residual check, Section 38/42) is a distinct requirement.

### Experiment S8 — Serial Data-Path Injection (Technique 10)

**Objective.** Demonstrate downstream acceptance of a checksum-valid but factually altered NMEA message.
**Required equipment.** Genuine GNSS module and a test flight controller or companion computer; a microcontroller or SBC inserted in the UART path as a pass-through/man-in-the-middle for this bench test.
**Software requirements.** Pass-through firmware/script capable of parsing, altering, and re-checksumming NMEA GGA sentences at a controlled rate.
**Experimental configuration.** Isolated bench UART, no RF spoofing involved at all — this experiment uses a genuine, unspoofed GNSS signal throughout; only the serial data path is manipulated.
**Procedure.** Forward all traffic unmodified except deliberately alter selected GGA latitude/longitude fields at a controlled rate (e.g., one altered sentence per second), recomputing the checksum so the message remains well-formed; observe whether the downstream consumer (flight controller or test logger) accepts the altered position.
**Expected observations.** Downstream consumer accepts the altered, checksum-valid sentences without complaint if no plausibility check (Section 6.B.1–6.B.2) is implemented; with a plausibility check implemented, the implausible jump should be flagged.
**Data to record.** Original and altered message content; downstream consumer's logged accepted position; whether/when a plausibility check (if present) flags the alteration.
**Evaluation criteria.** Confirms both the vulnerability (without a plausibility layer) and the mitigation's effectiveness (with one), directly validating Section 6.B.1's necessity.
**Conclusions to draw.** Establishes that RF-domain defences (Section 6.A) are irrelevant to this attack class, and that software-level validation is the only effective countermeasure.

### Experiment S9 — IMU–GNSS Cross-Check Under Spoofing

**Objective.** Quantify divergence-vs-time between inertial dead reckoning and spoofed GNSS position, to size the GIM's persistence window and EKF gate.
**Required equipment.** As S1 or S3, plus an IMU and a logging host capable of timestamp-aligning both streams (ideally via the DUT's PPS output).
**Software requirements.** Simple strapdown dead-reckoning integration (even constant-velocity propagation is sufficient for this bench-scale test) running alongside GNSS logging.
**Experimental configuration.** Run concurrently with S1 (discontinuous case) and separately with S3 (gradual case).
**Procedure.** Log GNSS-reported position and independently computed dead-reckoning position side by side from spoofing onset.
**Expected observations.** In the S1 case, divergence appears immediately and grows as the counterfeit trajectory departs from the (now-stale) dead-reckoning estimate; in the S3 case, divergence grows more slowly, tracking the carry-off ramp rate.
**Data to record.** Divergence (metres) vs. time since spoofing onset, both cases.
**Evaluation criteria.** Establish the empirical divergence-vs-time curve for this specific bench IMU and ramp rate; use it to choose $\tau$ (persistence window, Section 45) such that genuine carry-off-rate attacks are caught before divergence exceeds an operationally meaningful bound, while ordinary IMU/GNSS noise does not trigger false alarms.
**Conclusions to draw.** Provides the numerical basis for tuning Section 45's thresholds on this specific hardware combination; also documents the IMU's own drift-limited validity window (Section 6.C.4), since divergence attributable to a stationary IMU's own bias/noise, absent any spoofing, must be subtracted out before attributing the measured divergence to spoofing.

### Experiment S10 — Cross-Receiver Vulnerability Comparison

**Objective.** Empirically validate Part II's comparative claims (Table 2.1) by running identical stimuli against all three receivers.
**Required equipment/software/configuration.** As S1 and S4, with NEO-M6N, NEO-M8N and SE100 as DUTs under identical simulator and attenuation settings.
**Procedure.** Run S1 against all three; run S4 against NEO-M8N and SE100 only (structural non-applicability to NEO-M6N, Section 24).
**Expected observations.** All three show the S1 vulnerability (none resist un-synchronised capture); only NEO-M8N and SE100 can even attempt the S4 cross-constellation check, and only because they track multiple constellations at all.
**Data to record.** S1 results for all three; S4 results for NEO-M8N/SE100.
**Evaluation criteria.** Confirm or refute the datasheet-derived Table 2.1 comparison empirically.
**Conclusions to draw.** Converts Part II's vendor-documentation-based comparative claims into bench-verified findings, closing the loop between the receiver-architecture analysis (Part II) and the detection-feasibility analysis (Part V).
