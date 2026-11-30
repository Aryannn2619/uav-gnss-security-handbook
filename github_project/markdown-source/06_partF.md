# Part VI — GNSS Spoofing Prevention and Protection

## 6.A Hardware-Level Protection

**A.1 Antenna selection.** Right-hand circularly polarised (RHCP) patch or helical antennas matched to the tracked bands are standard; antenna gain pattern and axial ratio affect rejection of signals arriving from below the horizon or with non-RHCP polarisation, which is a partial but not absolute discriminator against ground-based spoofers whose signal may arrive from a low elevation angle or with imperfect polarisation **[Verified — vendor datasheet/manual general principle; GNSS antenna engineering literature]**.

**A.2 Antenna placement and ground planes.** A proper ground plane improves low-elevation and multipath rejection and shapes the gain pattern; placement away from the airframe's own RF emitters (video transmitters, ESC switching noise) reduces desensitisation that could otherwise make a weaker genuine signal lose out to a spoofing source more easily.

**A.3 RF filtering and SAW filters.** Front-end SAW/band-pass filtering rejects out-of-band energy and raises the power an out-of-band or adjacent-band attacker would need; it does nothing against an in-band, correctly structured counterfeit signal, which is the case for essentially all the techniques in Part III.

**A.4 Front-end protection (AGC/overload handling).** Monitoring automatic-gain-control (AGC) level as an interference/overload indicator is a cheap, often-overlooked signal: an anomalous AGC excursion can correlate with an incoming strong counterfeit signal even before any C/N0-based detector fires, though as with C/N0 it must be calibrated against the weak/strong-signal baselines of Part IV to avoid false alarms from ordinary strong-signal conditions (e.g., open sky with excellent geometry).

**A.5 Directional and multi-antenna approaches.** A receiver with two or more spatially separated antennas can, in principle, detect that all "satellite" signals appear to originate from a single direction/location — the core idea behind controlled-reception-pattern antenna (CRPA) and angle-of-arrival techniques **[Research-based]** — but this is **not available on any single-antenna configuration of the NEO-M8N, NEO-M6N or SE100** as fitted to typical small UAVs; implementing it would require a second RF front end and antenna and is listed here as an architecture-level upgrade path, not a configuration change to the existing modules.

**A.6 Multi-band and multi-constellation receivers.** As established in Part II/V, multi-constellation tracking (available on the NEO-M8N/SE100, not the NEO-M6N) raises attacker complexity (Technique 5) but is defeated by a sufficiently thorough attacker; multi-*frequency* reception (not available on any of the three study receivers) would add the dual-frequency consistency check of Section 4.10, meaning a genuine step-change in protection posture for this UAV platform would require moving to a dual-frequency module such as a u-blox F9/F10-series part — a hardware decision beyond the scope of retrofitting the three receivers studied, but worth recording as the clearest single hardware upgrade available.

**A.7 CRPA and controlled reception concepts.** CRPA arrays use multiple antenna elements with adaptive beamforming/nulling to suppress signals from directions inconsistent with the expected satellite geometry **[Verified — public standard/defense-GNSS literature]**. These are specialist, costly systems disproportionate to a hobby/research-scale NEO-M8N/SE100 platform and are included here for completeness and comparative context, not as a near-term recommendation for this specific hardware.

## 6.B Software-Level Protection

**B.1 GNSS data validation.** Every consumed NMEA/UBX message should be checksum-validated and field-range-checked (Section 4.12) before being passed to the navigation estimator, regardless of whether the data path is believed trustworthy — this is the direct countermeasure to Technique 10.

**B.2 Position plausibility checks.** Bound maximum acceptable jump between consecutive fixes by vehicle-realistic kinematics (Section 4.6); combine with a fix-age/confidence gate so a freshly reacquired fix (Technique 7 window) is trusted more cautiously than an established, continuously tracked one.

**B.3 Velocity and acceleration limits.** Apply the same plausibility logic to reported velocity/ground speed and to the second-derivative (acceleration) implied by consecutive velocity reports.

**B.4 Satellite consistency checks.** Apply the cross-constellation and, where raw data is exposed, pseudorange-residual checks of Sections 4.9 and 4.3.

**B.5 Clock anomaly detection.** Apply Section 4.7–4.8's clock-bias/drift and independent-time-reference checks as an always-on background monitor, since it is one of the few checks effective against carry-off and pure time-targeted attacks.

**B.6 Signal-quality monitoring.** Maintain the running C/N0-distribution and AGC baseline from Part IV Experiment B1/B2 and flag statistically significant departures, using variance/uniformity across satellites (Section 4.3) rather than absolute thresholds alone.

**B.7 Navigation-solution verification / fix-age gating.** Require a minimum continuous-tracking duration and a minimum number of consecutive consistent fixes before raising a GNSS solution's trust level to "high," specifically to narrow the acquisition-stage attack window (Technique 7).

**B.8 GNSS integrity monitoring algorithms.** The simplified RAIM-like residual check (Section 4.14) and the combined weighted scoring of B1–B7 above feed directly into the Integrity Monitoring application specified in Part VII.

## 6.C Sensor Fusion

**C.1 GNSS + IMU integration.** The primary defence against carry-off-class attacks (Part III, Section 4.15): an Extended Kalman Filter (EKF) or complementary filter should treat GNSS position/velocity as a *measurement update* to an inertial propagation, not as ground truth, so that a GNSS measurement inconsistent with the inertial prediction can be flagged as an **innovation** (measurement-minus-prediction) anomaly rather than blindly fused **[Theoretical/engineering reasoning; standard EKF innovation-monitoring practice, Research-based in spoofing-detection literature]**.

**C.2 GNSS + barometer integration.** Barometric altitude provides an independent vertical reference; a GNSS-reported altitude change inconsistent with barometric trend is a cheap, already-available cross-check on most flight controllers.

**C.3 GNSS + magnetometer integration.** Heading from GNSS course-over-ground (derived from velocity, valid only above a minimum speed) can be cross-checked against magnetometer heading; note the SE100's integrated compass (Part II) makes this comparison convenient on that specific module, but also means a magnetic-disturbance fault and a GNSS-spoofing event can be superficially similar symptoms (both produce a heading/position disagreement) and must be disambiguated using the velocity-vs-compass-only distinction (a GNSS spoofing attack typically also disturbs position/velocity together, whereas a pure magnetic disturbance does not).

**C.4 Dead reckoning and its limited time window.** As Experiment S9 (Part IV) is designed to quantify empirically, inertial dead reckoning drifts over time without GNSS aiding; it is a bridge that buys seconds-to-tens-of-seconds of trustworthy cross-checking on a typical low-cost MEMS IMU, not an indefinite GNSS replacement. Any protection architecture built on this report must state its assumed dead-reckoning validity window explicitly and treat exceeding it as its own failure mode requiring a safe-mode response (Section 6.D).

**C.5 Independent navigation references (non-inertial).** Optical flow, visual-inertial odometry, or ground-based ranging (e.g., UWB) can extend the effective cross-check window beyond pure inertial dead reckoning where the platform and mission justify the added cost/complexity; these are noted as an extension path rather than assumed present on a baseline NEO-M8N/SE100 build.

**C.6 EKF-based anomaly detection and sensor-disagreement monitoring.** Formalise C.1–C.3 as an explicit innovation/residual monitor on each measurement source feeding the EKF, with its own threshold and persistence logic (a single noisy epoch should not trip a mode change; sustained disagreement should).

## 6.D Flight-Controller-Level Protection

**D.1 Betaflight and INAV limitations.** Betaflight's GPS support is primarily oriented toward Return-to-Home and basic position-hold features for small multirotors; INAV adds more complete navigation modes, but neither is documented as implementing GNSS spoofing-specific integrity monitoring or EKF innovation-based GPS-glitch rejection comparable to ArduPilot's (below) — operators relying on these flight stacks should treat any detection/mitigation logic in this report as needing to be added at the companion-computer level (Part VII), not assumed present in stock firmware **[Verified — general flight-stack documentation; confirm against the specific firmware version in use]**.

**D.2 ArduPilot GPS and EKF monitoring.** ArduPilot's EKF (EKF2/EKF3) includes innovation-consistency checks on GPS position/velocity measurements and a documented GPS "glitch" detection and rejection mechanism that can refuse to fuse a GPS measurement whose innovation exceeds a configured gate, falling back to inertial-only propagation for a bounded time **[Verified — vendor datasheet/manual: ArduPilot official documentation describes EKF innovation gating and GPS glitch-protection parameters; exact parameter names and defaults must be confirmed against the firmware version in use]**. This is the closest built-in analogue, among the common open-source flight stacks, to the sensor-fusion protection described in Section 6.C — but it was designed primarily against ordinary GPS glitches and multipath, not an adversarial, sustained, coherent spoofing attack, and its glitch-rejection window is bounded by the same inertial-drift limitation as Section 6.C.4.

**D.3 GPS failsafe mechanisms.** Standard failsafe logic (switch to a safer mode or initiate landing/RTH-abort on GPS loss) is well-developed for the *loss-of-fix* case but, by the nature of spoofing (Part I), a spoofed receiver typically continues reporting a valid-looking fix — so a GPS-loss failsafe alone does **not** trigger on spoofing, reinforcing that the integrity-monitoring logic of Parts V/VII must generate its own explicit "GNSS untrusted" state distinct from "GNSS unavailable," and route failsafe logic from that state, not only from loss-of-fix.

**D.4 Position hold and return-to-home limitations during spoofing.** If Return-to-Home is itself seeded from a spoofed "home" position or executed using a spoofed current position, it can actively fly the aircraft toward an attacker-chosen location rather than away from a threat; this is a direct, serious operational consequence of treating GNSS as trusted ground truth and is the clearest illustration of why Section 6.C's innovation gating and Section 6.D.2's glitch rejection must be active specifically during automated navigation modes, not only logged for post-flight analysis.

**D.5 Autonomous flight safety and GNSS loss/spoofing response logic.** A complete response policy should distinguish at least three GNSS health states — *trusted*, *degraded* (some anomaly indicators present, not yet conclusive), and *untrusted/rejected* — each mapped to a specific, pre-defined flight-mode response (continue navigation; tighten validation and prefer inertial-only guidance; refuse further GNSS-dependent autonomy and transition to a manual/loiter/controlled-descent fallback appropriate to the platform). This three-state model is developed into the full architecture in Part VII.

**Residual risk restated.** None of the hardware, software, sensor-fusion or flight-controller measures in this Part, individually or combined, make the NEO-M8N, SE100 or NEO-M6N immune to a sufficiently capable, sustained, coherent, multi-constellation spoofing attack; they raise the attacker's required sophistication and reduce the window and severity of an undetected attack, and they convert many realistic attacks from "silently accepted" to "flagged and handled," which is the achievable and intended goal of this report.

## 6.E Worked Example: Combining Section 6.A–6.D Into a Layered Defence for a NEO-M8N/SE100 Platform

To make the preceding subsections concrete, this section walks through how the measures combine on a representative small multirotor using a NEO-M8N (or SE100) paired with a Pixhawk-class flight controller running ArduPilot, and a companion computer running the GIM of Part VII.

**Layer 1 (hardware, Section 6.A).** RHCP patch antenna with ground plane, mounted away from the video transmitter and ESC wiring; SAW-filtered front end as provided by the module; no CRPA (cost/complexity not justified at this platform scale, Section 6.A.5/6.A.7) — this layer raises the bar against unintentional interference and naive attacks but, as stated throughout, does nothing against a well-formed in-band counterfeit signal.

**Layer 2 (software validation, Section 6.B).** Checksum and field-plausibility validation applied to every NMEA/UBX message before it reaches either ArduPilot's EKF or the GIM's own detectors — this layer specifically closes the Technique 10 (data-path injection) gap that Layer 1 cannot touch.

**Layer 3 (sensor fusion, Section 6.C, implemented as ArduPilot's own EKF plus the companion-computer GIM of Part VII operating in parallel).** ArduPilot's built-in EKF innovation gating provides a first, in-flight-controller line of defence with no added hardware; the GIM provides a second, richer-diagnostic layer (C/N0 uniformity, cross-constellation, clock-drift, simplified RAIM) that ArduPilot's own EKF does not implement, feeding an advisory back to the flight controller.

**Layer 4 (flight-controller response, Section 6.D).** A documented, pre-flight-reviewed failsafe policy mapping the three-state model (Trusted/Degraded/Untrusted) to specific mode changes — e.g., Degraded suppresses automatic Return-to-Home activation and requires manual confirmation; Untrusted forces a loiter-in-place or controlled-descent response appropriate to the operating environment, rather than continuing any GNSS-dependent autonomous navigation.

**What this layered design does and does not achieve.** It converts the scenario demonstrated in Experiment S3 (carry-off, Part III/IV) from "silent navigation failure, aircraft flies to an attacker-chosen location without any alert" into, at minimum, "Degraded-state alert raised within the EKF's innovation-gate sensitivity, aircraft defaults to a conservative failsafe mode" — a materially better but still imperfect outcome, consistent with the residual-risk statement that closes Section 6.D and the binding notice in Section 0.
