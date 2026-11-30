# Part V — GNSS Spoofing Detection

This part evaluates fourteen detection-indicator classes and, for each, states explicitly whether it is realistically implementable using only what the NEO-M8N and SE100 expose (Part II), what additional hardware it requires if not, and what its false-alarm behaviour looks like against the baseline experiments of Part IV.

## 26. C/N0 Monitoring

**Principle.** Carrier-to-noise-density ratio (C/N0) reflects received signal power relative to noise. A spoofer that overpowers the genuine signal (necessary for capture, Part III Technique 1/3) typically produces an anomalous C/N0 pattern: unusually high values, unusually uniform values across all tracked satellites (a single ground-based or nearby source illuminates all channels similarly, unlike the naturally varying geometry-dependent C/N0 of genuine satellites), or a step change at the moment of capture **[Research-based]**.

**Feasibility on NEO-M8N/SE100.** Per-satellite C/N0 is directly available: `UBX-NAV-SAT` on the NEO-M8N, and the C/N0 field of NMEA `GSV` sentences on both. This is the single most readily implementable detector on these receivers.

**False-alarm behaviour.** Must be calibrated against Experiment B2 (weak-signal baseline): genuine signal attenuation lowers C/N0 but does so gradually and does not typically produce the cross-satellite uniformity signature; a threshold-only detector without a uniformity/variance check will false-alarm under normal partial obstruction.

## 27. Satellite Geometry Analysis

**Principle.** A spoofer broadcasting from a single location cannot reproduce the true angular diversity of a genuine multi-satellite constellation as seen from the receiver's actual sky view; the reported satellite azimuth/elevation set (available via `UBX-NAV-SAT` or NMEA `GSV`) can in principle be checked against an almanac-predicted visible-satellite set for the claimed position/time **[Research-based; feasibility depends on maintaining a current almanac]**.

**Feasibility.** Implementable only with an external almanac/ephemeris reference (e.g., downloaded separately or cross-checked via the receiver's own decoded almanac if trusted) — this is a companion-computer-level check, not something the receiver does itself.

## 28. Pseudorange Consistency

**Principle.** Cross-checking raw pseudoranges between satellites for geometric consistency (residual analysis in the position solution) can reveal a subset of measurements inconsistent with the rest **[Research-based]**.

**Feasibility.** The NEO-M8N exposes raw measurements via `UBX-RXM-RAWX` (model/firmware dependent); the SE100's public documentation does not confirm raw-measurement output in its default NMEA configuration. This check is therefore **NEO-M8N-feasible with firmware/configuration verification, SE100-feasibility uncertain** and must be confirmed per unit.

## 29. Doppler Shift Consistency

**Principle.** Doppler shift should be consistent with receiver dynamics and satellite motion; an inconsistent or non-physical Doppler/pseudorange-rate relationship across channels can flag spoofing, particularly early in a carry-off when a spoofer has not perfectly matched true relative dynamics **[Research-based]**.

**Feasibility.** Requires raw Doppler per satellite (`UBX-NAV-SAT` provides it on the NEO-M8N); again dependent on SE100 configuration.

## 30. Carrier-to-Noise Density Variation Over Time

A time-domain elaboration of Section 26: rather than a single-epoch threshold, track the *rate of change* and *cross-satellite correlation* of C/N0. This is more robust against the false-alarm problem identified in Section 26 and is implementable with the same data already available; it requires only additional companion-computer logic, not additional receiver capability.

## 31. Position and Velocity Discontinuity Detection

**Principle.** Flag physically implausible jumps in position or velocity between consecutive epochs, using maximum-credible-acceleration bounds for the vehicle type **[Theoretical/engineering reasoning, standard practice]**.

**Feasibility.** Fully implementable from `UBX-NAV-PVT`/NMEA RMC output on both receivers; this is the detector demonstrated effective against Technique 1 and explicitly ineffective against Technique 3 (carry-off) in Part III/IV — it must never be the sole detector.

## 32. Clock Bias and Drift Monitoring

**Principle.** The receiver's estimated clock bias/drift should evolve smoothly, consistent with a free-running crystal oscillator; meaconing (Technique 2) and some targeted-offset attacks (Technique 6) can introduce a clock-bias anomaly even when position looks plausible **[Research-based]**.

**Feasibility.** `UBX-NAV-CLOCK` on the NEO-M8N; derivable from NMEA RMC time field on both but with less resolution. This is a comparatively under-used but cheap detector given these receivers already output the needed field.

## 33. GNSS Time Anomalies

Closely related to Section 32: compare receiver-reported UTC time against an independent reference (e.g., host system time disciplined by NTP before the test, or a second, physically separated receiver) to catch a pure or near-pure time attack (Technique 6) that position-only checks would miss entirely.

## 34. Multi-Constellation Comparison

**Principle.** Compute independent position solutions per constellation (GPS-only, GLONASS-only, etc., where the receiver's firmware/API allows subset solutions) or compare per-constellation satellite subsets for geometric consistency; a discrepancy indicates either a partial spoofing attack (Part III Technique 5) or a genuine but separately diagnosable fault **[Research-based]**.

**Feasibility.** The NEO-M8N and SE100 can both track multiple constellations, enabling at minimum a satellite-subset consistency check from the combined `UBX-NAV-SAT`/`GSV` data even without full independent per-constellation PVT solutions, which may require specific firmware configuration to expose. The NEO-M6N cannot support this check at all (Part II), which is a structural, receiver-choice-level limitation, not a software gap.

## 35. Multi-Frequency Consistency

**Principle.** Comparing dual-frequency pseudoranges can detect ionospheric-delay-related spoofing artefacts and certain attack signatures **[Research-based]**.

**Feasibility.** **Not implementable on any of the three study receivers** — all are single-frequency (L1-only, Part II). This check requires a different (dual-frequency) receiver entirely and is listed here, as the master plan requires, specifically to document that limitation plainly rather than omit it.

## 36. Receiver Status and Diagnostic Monitoring

Monitor `UBX-NAV-STATUS`, fix-type transitions, and any available flags (e.g., differential-correction age, DGPS status) as a general health input feeding the integrity-scoring logic of Part VII, even though neither receiver exposes a dedicated spoofing flag (Part II).

## 37. NMEA and UBX Message Validation

**Principle.** Validate checksum integrity, message cadence/timing regularity, and field-level plausibility (e.g., latitude/longitude within Earth-surface bounds, altitude within aircraft-plausible range) on every consumed message, independent of its true RF origin — this is the primary defence against Technique 10 (software-level data injection), since that technique can produce perfectly checksum-valid messages with falsified content, meaning checksum validation alone is necessary but not sufficient; plausibility checking on the decoded fields is what actually catches it **[Theoretical/engineering reasoning]**.

## 38. RAIM and Related Integrity-Monitoring Approaches

**Principle.** Receiver Autonomous Integrity Monitoring uses redundant satellite measurements (typically five or more) to perform a consistency (e.g., weighted least-squares residual or parity) test and, with enough redundancy, to identify and exclude a faulty measurement (fault detection and exclusion, FDE) **[Verified — public standard, aviation RAIM/ARAIM literature]**.

**Feasibility.** Neither the NEO-M8N nor the SE100 is documented to run RAIM/FDE internally; a simplified RAIM-like residual check (not a certified aviation RAIM implementation) can be implemented externally using the raw or computed pseudoranges where exposed (NEO-M8N via `UBX-RXM-RAWX`, configuration permitting), and is specified as part of the Integrity Monitoring application in Part VII. This simplified check should not be represented as equivalent to certified aviation RAIM/ARAIM, which has formal probability-of-missed-detection and probability-of-false-alarm requirements this bench-level implementation does not meet.

## 39. Detection Using an Independent Navigation Reference

Dead reckoning from wheel odometry (ground vehicles), airspeed/heading integration (fixed-wing), or any other non-GNSS position source provides a reference immune to GNSS-domain spoofing; its own drift characteristics (Experiment S9) bound how long it can be trusted alone.

## 40. IMU-Assisted GNSS Anomaly Detection

**Principle.** Short-term inertial dead reckoning (Section 39, specifically using an IMU) is the most broadly applicable cross-check against carry-off-type attacks (Technique 3/8) precisely because it does not rely on GNSS at all for its own short-term accuracy, and is already present on essentially every UAV flight controller as the EKF's other primary input **[Theoretical/engineering reasoning, consistent with Research-based literature on INS-aided spoofing detection]**. This is developed in full in Section 6.C and forms the core of the integrity-monitoring algorithm in Part VII.

## 41. Detection Feasibility Summary

| Detector | NEO-M8N | SE100 (default NMEA config) | NEO-M6N |
|---|---|---|---|
| C/N0 monitoring | Yes | Yes (via GSV) | Limited |
| Geometry analysis (needs almanac) | Yes, external | Yes, external | Single-constellation only |
| Pseudorange consistency | Yes, if RAWX enabled | Uncertain, verify | No |
| Doppler consistency | Yes | Uncertain, verify | Limited |
| Position/velocity discontinuity | Yes | Yes | Yes |
| Clock bias/drift | Yes | Limited (NMEA time only) | Limited |
| Time anomaly (vs. external ref.) | Yes | Yes | Yes |
| Multi-constellation comparison | Yes | Yes | **No — single constellation** |
| Multi-frequency consistency | **No — single frequency** | **No** | **No** |
| Simplified RAIM/FDE | Yes, if RAWX enabled | Uncertain | No |
| Checksum + plausibility validation | Yes | Yes | Yes |
| IMU cross-check | Yes (external IMU) | Yes (external IMU) | Yes (external IMU) |

*Table 5.1 — Detection feasibility matrix; "external" means implemented in a companion computer/flight-controller consuming the receiver's output, not inside the GNSS module itself.*

## 42. Implementation Notes and Worked Thresholds per Detector

This section gives concrete, bench-starting-point implementation guidance for the six detectors carried forward into the GIM design (Part VII), expressed as pseudocode fragments and example threshold logic. All numeric thresholds are illustrative starting points for Experiment B1/B2 calibration (Part IV), not validated operational limits.

**C/N0 uniformity (Section 26).**
```
cn0_values = [sat.cn0 for sat in tracked_satellites]
variance   = statistics.pvariance(cn0_values)
# Spoofing hypothesis: a single ground source illuminates all channels similarly
if variance < baseline_variance * 0.3 and mean(cn0_values) > baseline_mean + 6_dB:
    flag_candidate_spoofing("cn0_uniform_high")
```
The two-part condition (low variance *and* elevated mean) is deliberately conjunctive to reduce false alarms from the legitimate case of excellent open-sky geometry, which can also reduce C/N0 spread but does not typically also raise the mean substantially above the established baseline.

**Position/velocity discontinuity (Section 31).**
```
dt = current.timestamp - previous.timestamp
max_credible_displacement = vehicle_max_speed * dt + margin
if haversine(current.position, previous.position) > max_credible_displacement:
    flag_candidate_spoofing("position_jump")
if abs(current.velocity - previous.velocity) > vehicle_max_accel * dt + margin:
    flag_candidate_spoofing("velocity_jump")
```
`vehicle_max_speed`/`vehicle_max_accel` must be set per airframe type (e.g., a small multirotor's realistic bounds differ substantially from a fixed-wing platform's), and the margin should be derived empirically from Experiment B1's observed nominal position/velocity noise, not assumed to be zero.

**Clock bias/drift (Section 32).**
```
drift_rate = (current.clock_bias - previous.clock_bias) / dt
if abs(drift_rate - expected_oscillator_drift) > drift_tolerance:
    flag_candidate_spoofing("clock_drift_anomaly")
```
`expected_oscillator_drift` and `drift_tolerance` should be characterised from the specific receiver's crystal oscillator behaviour during Experiment B1, since this varies by unit and temperature.

**Cross-constellation comparison (Section 34).**
```
subsets = group_satellites_by_constellation(tracked_satellites)
positions = {c: solve_position(subsets[c]) for c in subsets if len(subsets[c]) >= 4}
if len(positions) >= 2:
    max_pairwise_disagreement = max(distance(p1, p2) for p1, p2 in pairs(positions.values()))
    if max_pairwise_disagreement > xcon_tolerance:
        flag_candidate_spoofing("cross_constellation_disagreement")
```
This requires enough satellites per constellation to form an independent subset solution (at least four each), which may not always be available with only 8–12 total tracked satellites on a standard-precision receiver — a practical constraint to document when this check cannot run on a given epoch.

**Simplified RAIM-like residual check (Section 38), where raw pseudoranges are exposed.**
Using a weighted least-squares position solution with $n > 4$ satellites, compute the post-fit residual vector $\mathbf{v}$ and its weighted sum-of-squares statistic:
$$T = \mathbf{v}^{T}\mathbf{W}\mathbf{v}$$
and compare $T$ against a chi-squared threshold for $(n-4)$ degrees of freedom at a chosen false-alarm probability; a statistic exceeding threshold indicates at least one measurement inconsistent with the rest, though with fewer than six satellites this simplified check cannot usually also identify *which* satellite is at fault (exclusion requires more redundancy than detection). This is explicitly a simplified bench construct, not a certified-RAIM implementation (Section 38).

**EKF innovation (Section 40/45).** See Part VII, Section 45 for the full innovation-based formulation used in the integrity-monitoring application.

## 43. Combining Detectors: Why No Single Indicator Suffices

Table 3.1 (Part III) already shows that each spoofing technique defeats a different subset of detectors — carry-off defeats discontinuity detection but not (fully) clock/EKF-innovation checks; complete multi-constellation spoofing defeats cross-constellation comparison but not necessarily C/N0 uniformity if the attacker's per-channel power control is imperfect; data-path injection defeats every RF-domain check but is caught by checksum/plausibility validation. This is the direct engineering justification for the multi-detector, weighted-combination architecture specified in Part VII rather than relying on any single technique from this Part in isolation, however well-implemented.
