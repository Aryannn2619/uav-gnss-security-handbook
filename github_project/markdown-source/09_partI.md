# Part IX — Conclusions, Future Research, References and Appendices

## 56. Conclusions

Civil GNSS's unauthenticated, publicly structured civil signal set makes every standard-precision receiver — including the u-blox NEO-M8N, NEO-M6N and RadioLink SE100 studied here — spoofable in principle; what differs between receivers is how much diagnostic information they expose for *detecting* an attempt, not whether they can be deceived at the RF/tracking level at all. Of the three, the NEO-M8N offers the richest externally usable diagnostic surface (UBX-NAV-SAT, optional raw measurements), the SE100 offers useful but comparatively limited NMEA-level diagnostics in its default configuration, and the NEO-M6N, being single-constellation and older-protocol, offers the least and cannot support cross-constellation checking at all. No receiver-level or software-level measure examined in this report — individually or in combination — eliminates spoofing risk; the realistic, achievable engineering goal demonstrated here is to convert a silent, unflagged navigation failure into a detected, bounded, and operationally manageable one, principally through sensor fusion (IMU cross-checking) backed by multi-layer plausibility and consistency checking external to the receiver module itself.

## 57. Summary of Key Findings

1. Carry-off-style attacks (Part III, Technique 3/8) are the hardest to detect because they are specifically designed to avoid the position/velocity-discontinuity check that is the easiest detector to implement — reinforcing that discontinuity detection alone is inadequate and sensor fusion is not optional.
2. None of the three study receivers implements a dedicated spoofing-indicator flag or RAIM/FDE internally; all meaningful detection logic must live in an external companion computer or flight-controller firmware.
3. Multi-constellation tracking (NEO-M8N, SE100) raises attacker complexity but is fully defeated by a sufficiently complete multi-constellation spoofing attack (Technique 5) — it is a speed bump, not a wall.
4. ArduPilot's EKF innovation gating is the closest existing open-source flight-stack feature to the protection architecture this report develops, but it was not designed against adversarial spoofing specifically and shares the same inertial-drift-bounded detection window as the purpose-built GIM design of Part VII.
5. Software-level data-path injection (Technique 10) is a distinct, RF-independent threat that every purely RF-domain hardware countermeasure in Section 6.A leaves completely unaddressed.

## 58. Limitations of This Report

This report does not include new flight-test data, RF-capture datasets, or bench-measurement results of its own; every experimental procedure is specified for the reader to execute and is labelled accordingly (Section 0). Vendor-specific figures for the SE100 in particular should be re-verified against the exact hardware/firmware revision in hand, since published material for that product has varied across revisions. The simplified RAIM-like and spoofing-probability-scoring methods in Part VII are engineering constructs for this report, not validated, published algorithms with established detection-probability guarantees.

## 59. Future Research Directions

- Bench validation of the full Experiment matrix (Part VIII) on physical NEO-M8N, NEO-M6N and SE100 hardware, with published latency and false-alarm-rate results.
- Formal (Bayesian or sequential-probability-ratio) replacement of the weighted-sum spoofing-probability estimator of Section 45.
- Extension to dual-frequency receivers (e.g., u-blox F9/F10 series) to evaluate the multi-frequency consistency check (Section 35) this report could only document as structurally unavailable on the three study receivers.
- Investigation of Galileo OSNMA support status and practical integration on low-cost consumer modules as they become available, as a genuine signal-authentication countermeasure rather than a detection-after-the-fact approach.
- Dual-antenna/angle-of-arrival experimentation as a lower-cost step toward the CRPA concept of Section 6.A.5/6.A.7, sized for hobby/research UAV budgets.

## 60. Acronyms and Abbreviations

AGC — Automatic Gain Control · ARAIM — Advanced RAIM · BER — Bit Error Rate · C/N0 — Carrier-to-Noise Density Ratio · C2 — Command and Control · CRPA — Controlled Reception Pattern Antenna · DGPS — Differential GPS · DLL — Delay-Lock Loop · DOP — Dilution of Precision · ECEF — Earth-Centred Earth-Fixed · EKF — Extended Kalman Filter · FDE — Fault Detection and Exclusion · FLL — Frequency-Lock Loop · GCS — Ground Control Station · GIM — GNSS Integrity Monitoring (this report's application, Part VII) · GNSS — Global Navigation Satellite System · GPS — Global Positioning System · HDOP/VDOP/PDOP — Horizontal/Vertical/Position Dilution of Precision · ICD — Interface Control Document · IMU — Inertial Measurement Unit · ION — Institute of Navigation · LNA — Low-Noise Amplifier · NMEA — National Marine Electronics Association (protocol) · OSNMA — Open Service Navigation Message Authentication · PLL — Phase-Lock Loop · PPS — Pulse Per Second · PRN — Pseudo-Random Noise (code) · PVT — Position, Velocity, Time · RAIM — Receiver Autonomous Integrity Monitoring · RF — Radio Frequency · RHCP — Right-Hand Circular Polarisation · RTK — Real-Time Kinematic · SAW — Surface Acoustic Wave · SBC — Single-Board Computer · UART — Universal Asynchronous Receiver/Transmitter · UAV — Unmanned Aerial Vehicle · UAS — Unmanned Aircraft System · UBX — u-blox proprietary binary protocol.

## 61. References

1. GPS.gov, *Official U.S. Government Information about the Global Positioning System*, https://www.gps.gov.
2. IS-GPS-200, *Navstar GPS Space Segment/Navigation User Interfaces*, GPS Directorate.
3. European Union Agency for the Space Programme (EUSPA), *Galileo Open Service Signal-in-Space Interface Control Document (OS SIS ICD)*.
4. T. E. Humphreys et al., "Assessing the Spoofing Threat: Development of a Portable GPS Civilian Spoofer," *Proceedings of ION GNSS*, Institute of Navigation.
5. M. L. Psiaki and T. E. Humphreys, "GNSS Spoofing and Detection," *Proceedings of the IEEE*, vol. 104, no. 6, 2016.
6. u-blox AG, *NEO-M8 Series Data Sheet* and *u-blox 8 / u-blox M8 Receiver Description Including Protocol Specification*.
7. u-blox AG, *NEO-6 Series Data Sheet*.
8. u-blox AG, *NEO-M10 Series Data Sheet* (referenced for the M10 receiver generation underlying the RadioLink SE100).
9. RadioLink Electronics, *SE100 GPS Module User Manual* (manufacturer product documentation; verify against the specific revision supplied with the unit).
10. ArduPilot Development Team, *ArduPilot Documentation — EKF and GPS*, https://ardupilot.org.
11. Betaflight and INAV open-source project documentation (GPS/navigation feature descriptions).
12. RTCA DO-229, *Minimum Operational Performance Standards for GPS/SBAS Airborne Equipment* (RAIM/integrity-monitoring reference standard).
13. Indian Department of Telecommunications / Wireless Planning and Coordination (WPC) Wing, spectrum licensing and equipment-approval guidance (consult current publications for RF-testing authorisation requirements).
14. European Space Agency, *GNSS User Technology Reports* and associated technical publications.

*Note: full bibliographic detail (edition, exact URL, access date) should be completed and verified against the live source before formal submission; this list identifies the reference family required by Section 9 of the governing research brief rather than providing final camera-ready citations.*

\newpage

## Appendix A — Condensed Communication-Systems Background (from the original Parts I–II, IV)

The original report's Parts I–II (UAV communication architecture, RF fundamentals, radio technologies and RC protocols) are retained here only as condensed reference material, since the governing brief directs their removal except where they directly support GNSS security. In summary: a UAV's C2, telemetry, video and GNSS links are functionally and often physically distinct; RF link budget (free-space path loss, SNR, link margin) and modulation choice (ASK/FSK/PSK/QAM, spread-spectrum techniques such as DSSS/FHSS) govern link robustness; common UAV bands are 2.4 GHz, 5.8 GHz and various sub-GHz ISM allocations (433/868/915 MHz) plus cellular/satellite for long-range links; common RC/telemetry protocols include PWM, PPM, SBUS, CRSF, ELRS and MAVLink. None of this material is GNSS-specific; readers needing the full original treatment should consult the prior (194-page) edition of this report.

## Appendix B — Condensed Non-GNSS Cybersecurity and Flight-Safety Background

The original report's Parts IV and VI (general UAV cybersecurity architecture, network threats, flight-controller security beyond GNSS, and general flight-safety/autonomous-recovery architecture) are likewise condensed. Relevant general principles retained: trust boundaries on every command and data path should be explicit and revocable; network-facing flight-controller interfaces should be minimised and authenticated; flight-safety architecture should define explicit, bounded degraded-mode behaviour for every sensor failure class, not only GNSS. Material specific to communication jamming/spoofing (non-GNSS) and general electronic-warfare history has been removed as out of scope for this GNSS-focused edition.

## Appendix C — Standard Experiment Worksheet Template

**Experiment ID / Title:** · **Objective:** · **Required equipment:** · **Software requirements:** · **Experimental configuration:** (receiver, firmware, antenna, simulator scenario, attenuation, shielding verification) · **Procedure:** (numbered steps) · **Expected observations:** · **Data to record:** · **Evaluation criteria:** · **Conclusions drawn:** · **Operator / date / shielding sign-off:**

## Appendix D — Validation Run Report Template

See Part VIII, Section 54.

## Appendix E — Receiver Quick-Reference Card (NEO-M8N / SE100 / NEO-M6N)

Reproduces Table 2.1 and Table 5.1 for bench use without needing to locate the full discussion in Parts II and V.

## Appendix F — Safety and Ethics Checklist

Reproduces the Part IV, Section 25 checklist for use as a standalone pre-experiment sign-off sheet.

## Appendix G — Glossary Cross-Reference

See Section 60 (Acronyms and Abbreviations) for all defined terms used in this report.

## Appendix H — Change Log from the Original 35-Chapter Edition

Parts I–II condensed to Appendix A; Part III (electronic warfare) restructured and GNSS-specific content substantially expanded into the new Parts III–VIII; Part IV (cybersecurity) condensed to Appendix B except flight-controller GNSS-handling content retained in Section 6.D; Part V (detection/monitoring) expanded into the new Part V and Part VII; Part VI (flight safety) condensed to Appendix B except GNSS-specific failsafe logic retained in Section 6.D; Part VII (software/hardware/experimental infrastructure) absorbed into the new Part IV; Part VIII (practical development) absorbed into the new Part VII; Part IX (standards/regulation/future research) condensed into Section 59 and reference entries.
