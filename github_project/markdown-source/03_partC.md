# Part III — GNSS Spoofing Techniques, Mechanisms and Laboratory-Safe Experimentation

This part is the most detailed in the report, consistent with the stated research priority. Each technique is presented with: principle, required hardware/software, interaction with the receiver, which receiver characteristic enables it, expected PVT effect, observable symptoms, a **laboratory-safe** experimental procedure, limitations, and success criteria. All procedures use conducted RF connections, RF-shielded enclosures, attenuators, or pure simulation/software injection — none involve over-the-air transmission of deceptive signals, and none are directed at any operational receiver outside the experimenter's own shielded bench setup.

**Standing safety requirement (applies to every experiment in this Part and in Part IV):** Any RF signal generation (including GPS-SDR-SIM-type simulators or SDR transmitters) must be connected to the receiver under test by coaxial cable through a fixed attenuator into a shielded enclosure or screened room, with no antenna radiating. Confirm with a spectrum analyzer or field strength meter at the enclosure boundary that no signal is detectable outside it before and during the test. Where local regulation requires a licence or notification for any RF generation above the noise floor even when conducted, obtain it first. If a shielded enclosure is not available, use the pure software/simulation variant of the procedure described for each technique instead of generating RF at all.

![Figure 3.1 — Spoofing techniques grouped by targeted receiver stage](figs/fig3_1.png)

## 9. Technique 1 — Simplistic Counterfeit Signal Generation

**Principle.** An attacker generates a GNSS-like signal (correct PRN code, carrier, and a self-consistent but false navigation message) without first synchronising to the genuine sky signal. This is the simplest and historically first-studied spoofing class, requiring no knowledge of the victim's current solution **[Research-based]**.

**Equipment.** A software-defined GNSS signal simulator (e.g., an open-source tool such as GPS-SDR-SIM feeding an SDR transmitter, or a commercial RF constellation simulator) and, for this report's safe variant, a coaxial/attenuated path into the receiver — never a radiating antenna.

**Receiver interaction and enabling characteristic.** Because none of the three receivers authenticates civil signals (Section 2.2), a well-formed counterfeit signal that is stronger than the genuine sky signal at the receiver's antenna input will be acquired preferentially, since acquisition simply searches for the strongest correlation peak above threshold.

**Expected effect.** If the counterfeit signal's broadcast position/time trajectory is set at the start to a false static or moving location, the receiver reports that false trajectory as if genuine, often with a discontinuous jump when the spoofed signal first overpowers the authentic one.

**Observable symptoms.** A sudden position/velocity jump; a brief loss-of-lock/reacquisition event at the moment of capture; C/N0 that may jump upward for all channels simultaneously if the counterfeit is broadcast at uniform high power (Section 4.3); satellite set composition that may change abruptly if the simulator does not reproduce the genuine constellation geometry.

**Laboratory-safe procedure.**
1. Connect the NEO-M8N or SE100 to the GNSS simulator output via coaxial cable and a fixed 10–20 dB attenuator, inside a shielded enclosure; confirm no antenna is connected to the simulator's transmit path.
2. Record 5 minutes of the simulator's own genuine-trajectory broadcast; log raw UBX/NMEA via u-center, `pyubx2` or equivalent.
3. At a known timestamp, switch the simulator's scenario file to a different static position 2 km away with unchanged signal power, and continue logging for 5 minutes.
4. Post-process the log for position discontinuity, C/N0 step changes and reacquisition events at the switch time.

**Limitations.** A conducted test at fixed attenuation does not reproduce the free-space power ratio an airborne attacker would need relative to the authentic sky signal; it demonstrates the *acquisition/tracking mechanism*, not the real-world power budget of an over-the-air attack, which this report deliberately does not address.

**Success criteria.** A clean, repeatable position/velocity discontinuity coincident with the scenario switch, visible in the logged UBX-NAV-PVT stream, constitutes a successful demonstration of receiver susceptibility to an un-synchronised counterfeit signal.

## 10. Technique 2 — Meaconing and GNSS Signal Replay

**Principle.** Rather than generating a synthetic signal, the attacker records genuine satellite signals at one place/time and re-broadcasts (or, here, re-injects by cable) them, with or without delay, causing the receiver to compute a position/time offset from the recording location/time rather than its own **[Research-based]**.

**Equipment.** An RF recorder/SDR capable of wideband L1 capture and coherent replay (e.g., a USRP or similar SDR with sufficient storage bandwidth), plus playback into the receiver via conducted RF.

**Receiver interaction.** Meaconing requires no understanding of the civil signal structure at all — it replays genuine, cryptographically "valid-looking" signals because they *are* genuine, just displaced in time/space. This makes it resistant to signal-structure-based authentication schemes that do not also bind time, making it a different and in some ways more fundamental threat than synthetic generation.

**Expected effect.** Receiver reports the recording location (if replayed with negligible delay, position error approximates the distance between recording and victim sites) and a time offset proportional to the record–replay delay.

**Observable symptoms.** A static-looking or slowly drifting position error if the recording location is fixed; a clock-bias/time anomaly consistent with the delay (Section 4.7); possible correlation-peak distortion if the replay path has multipath or bandwidth-limiting not present on the original capture.

**Laboratory-safe procedure.** Record 10 minutes of live-sky L1 signal with an SDR and antenna in an open-sky location (this is passive reception only — no transmission). In a separate shielded-enclosure session, play the recording back through a cable/attenuator into the receiver under test and log the resulting fix; compare to the known recording-site coordinates and record the position error as a function of known record–replay distance offsets introduced deliberately (e.g., record at site A, note its surveyed coordinates, replay at a bench elsewhere and show the reported fix matches site A, not the bench).

**Limitations.** A simple delay-and-replay rig at bench scale demonstrates the core "the receiver cannot tell replayed-genuine from live-genuine" vulnerability but does not reproduce a real carry-off (Technique 3), which requires the replay to track and gradually diverge from the live signal.

**Success criteria.** Receiver reports the recording site's coordinates/time rather than the bench's true coordinates/time, within ordinary standard-precision accuracy of the recording-site measurement.

## 11. Technique 3 — Carry-Off (Tracking-Point Capture and Drag)

**Principle.** The attacker first transmits (here: injects) a counterfeit signal precisely synchronised with the genuine one so the receiver's tracking loop briefly tracks both superimposed, then slowly increases the counterfeit's power and shifts its code/Doppler so the DLL/PLL "carries off" from the genuine correlation peak onto the counterfeit one, after which the counterfeit trajectory is walked away from truth gradually enough to stay within the loop's pull-in range at each step **[Research-based — this is the mechanism central to the widely cited academic GNSS spoofing demonstrations, e.g., Humphreys et al., Univ. of Texas at Austin radionavigation laboratory publications]**.

**Equipment.** A phase-coherent GNSS simulator capable of synchronising to a live or simulated reference signal and ramping code/Doppler offset slowly (software-configurable scenario), conducted into the receiver.

**Receiver interaction and enabling characteristic.** This attack exploits the fundamental design of closed-loop code/carrier tracking: a DLL/PLL will follow a *stronger, slowly diverging* correlation peak rather than re-acquire, because re-acquisition is not triggered while the loop remains in lock. The slower and smaller the per-step divergence relative to the loop's pull-in range, the less likely a naïve receiver is to show any discontinuity at all.

**Expected effect.** A smooth, gradual position drift to an attacker-chosen displaced trajectory, with no obvious jump — this is what makes carry-off qualitatively more dangerous than Technique 1.

**Observable symptoms.** Because there is no discontinuity, position/velocity-jump detectors (Section 4.6) will *not* trigger; the most promising observable symptoms are a C/N0 excursion during the brief dual-tracking/capture phase, subtle clock-bias drift inconsistent with a stationary high-quality oscillator (Section 4.7), and divergence from an independent (IMU/dead-reckoning) reference that accumulates only slowly (Section 4.15).

**Laboratory-safe procedure.** Using a scenario-capable simulator conducted into the receiver: (1) broadcast a stationary reference signal and let the receiver settle; (2) introduce a synchronised, slightly stronger counterfeit signal starting at zero offset; (3) ramp the counterfeit's simulated position away from truth at a slow, configurable rate (e.g., 0.5–2 m/s equivalent apparent displacement) over several minutes while logging UBX-NAV-PVT, UBX-NAV-SAT (per-channel C/N0) and raw pseudorange if available; (4) identify the capture point (loss of genuine-signal tracking) and the subsequent drift profile.

**Limitations.** Reproducing carry-off faithfully requires a simulator capable of true phase coherence with the reference signal; a simple two-independent-source setup will show capture but not necessarily a *smooth* drift, understating how difficult carry-off is to detect in a well-executed real attack.

**Success criteria.** A measurable, smooth position drift following the capture event with no corresponding discontinuity in the PVT output — i.e., demonstrating that position-jump detection alone fails against this technique, which is the key finding this experiment is meant to illustrate for Section 4.

## 12. Technique 4 — Coherent vs Non-Coherent Multi-Channel Spoofing

**Principle.** A **non-coherent** spoofer broadcasts each counterfeit satellite signal independently, without matching the carrier-phase relationships a genuine receiver would see across channels from its own antenna geometry; a **coherent** spoofer matches phase relationships across all spoofed channels consistent with a single, physically plausible antenna position, making cross-channel consistency checks far less effective **[Research-based]**.

**Receiver interaction.** None of the three receivers studied performs carrier-phase cross-channel consistency checking as a built-in spoofing defence (Part II), so both coherent and non-coherent spoofing succeed against their PVT engines equally well in terms of producing a fix; the distinction matters chiefly for *defences that go beyond the receiver itself* (e.g., a dual-antenna or CRPA-style system, Section 6.A), which a coherent attack is specifically designed to defeat.

**Laboratory-safe procedure.** Compare receiver behaviour (fix validity, reported accuracy) between a single-antenna conducted-RF counterfeit feed (representative of non-coherent, single-reference-point spoofing as seen by a standard receiver) and note that, absent a second antenna/receiver on the test bench, the standard single-antenna NEO-M8N/SE100 configuration cannot distinguish the two cases at all — which is itself the demonstration: document this as a stated limitation of single-antenna receivers rather than attempting to reproduce dual-antenna detection without the necessary second RF chain (covered separately as an optional extension in Section 6.A.8).

**Success criteria.** Documented confirmation that the single-antenna receiver's PVT output and reported accuracy fields are indistinguishable between the two feed conditions.

## 13. Technique 5 — Multi-Constellation Spoofing

**Principle.** To defeat a cross-constellation consistency check (Section 4.9), an attacker must counterfeit GPS, GLONASS, Galileo and/or BeiDou signals *simultaneously and mutually consistently* with a single false trajectory — materially raising the complexity and cost of the attack relative to single-constellation spoofing **[Theoretical/engineering reasoning, consistent with Research-based multi-constellation-robustness literature]**.

**Receiver interaction and enabling characteristic.** The NEO-M8N and SE100 can each track multiple constellations concurrently (Part II); the NEO-M6N cannot. This technique is therefore a direct test of the resilience benefit multi-constellation tracking is claimed to provide.

**Laboratory-safe procedure.** Using a multi-constellation-capable simulator, run two conducted-RF trials against the NEO-M8N: (a) spoof GPS only, broadcasting genuine-looking GLONASS/Galileo/BeiDou unchanged (if the simulator can mix sources) or simply absent; (b) spoof all tracked constellations consistently. In trial (a), implement and log a simple cross-constellation position-comparison check (Section 4.9) and confirm it flags the inconsistency; in trial (b), confirm the same check does not flag anything, demonstrating that multi-constellation tracking alone is a necessary but not sufficient defence — it only helps when the attacker fails to spoof every tracked system coherently.

**Success criteria.** The cross-constellation check correctly discriminates trial (a) from genuine operation, and the report explicitly documents that trial (b) is, by construction, undetectable by this particular check, illustrating its limitation.

## 14. Technique 6 — Time and Position Manipulation (Targeted Offsets)

**Principle.** Rather than an arbitrary false trajectory, the attacker targets a specific, operationally meaningful offset — e.g., a small time-only shift (affecting PPS-timed systems without necessarily moving reported position much) or a small position offset below typical alerting thresholds (a "slow boil" attack) **[Research-based]**.

**Expected effect and symptoms.** A pure time attack can leave position nearly unchanged while corrupting PPS-referenced timestamps used for sensor fusion (Section 2.13); a small, below-threshold position offset may never trigger a gross discontinuity check but can still be operationally significant (e.g., shifting a return-to-home point).

**Laboratory-safe procedure.** Configure the simulator to hold position error constant at a small magnitude (e.g., 10–30 m, chosen below the test system's discontinuity-alert threshold) while varying the simulated clock offset independently; log PPS edge timing against UBX-NAV-TIMEUTC/UBX-TIM-TP where available, and position error, to show the two error channels can be manipulated semi-independently.

**Success criteria.** Demonstrated ability to produce a clock-only anomaly without a correspondingly large position anomaly (or vice versa), establishing why detection must monitor time and position **separately** (Section 4.7–4.8), not assume one implies the other is also fine.

## 15. Technique 7 — Acquisition-Stage Attacks

**Principle.** The attacker targets the receiver while it is still searching (cold start, after an outage, or after a dynamic-model violation forces re-acquisition), exploiting the fact that an acquiring receiver has no existing lock to defend and will accept the first sufficiently strong, correctly structured signal it finds **[Research-based]**.

**Receiver interaction.** This is the easiest stage to attack because it requires no synchronisation with a genuine signal at all (this is Technique 1 applied specifically at the acquisition moment); it is particularly relevant to the three study receivers because their cold-start/reacquisition behaviour after any outage (power cycle, antenna disconnect, tunnel/obstruction) creates a natural, recurring window of vulnerability on any UAV.

**Laboratory-safe procedure.** Power-cycle the receiver (or physically disconnect/reconnect the antenna) with the counterfeit simulator signal already present at the bench; log whether the resulting cold-start fix matches the counterfeit trajectory from the first valid fix, and measure the time-to-first-fix under spoofed vs. genuine-only conditions.

**Success criteria.** Confirmed acquisition onto the counterfeit signal with no indication (fix-quality flag, DOP, C/N0) distinguishing it from a genuine cold start.

## 16. Technique 8 — Tracking-Stage Attacks

This is the carry-off mechanism of Technique 3 viewed from the defender's perspective of "what changes once lock is already established." It is listed separately here because the master research plan calls it out explicitly as its own technique and because the detection implications differ: an acquisition-stage attack (Technique 7) can in principle be caught by delaying trust in any *newly acquired* fix (Section 6.B.7 "fix-age gating"), whereas a tracking-stage attack (carry-off) specifically defeats that defence by never losing lock in the first place. Procedure and success criteria are as specified under Technique 3.

## 17. Technique 9 — Navigation-Message Manipulation

**Principle.** Instead of (or in addition to) manipulating the ranging-code timing, the attacker transmits a counterfeit *navigation message* — false ephemeris, clock correction or almanac data — while leaving the ranging code itself close to authentic, corrupting the computed satellite position/clock used in the pseudorange equation (Section 2.1) rather than the pseudorange measurement itself **[Research-based]**.

**Receiver interaction and enabling characteristic.** None of the three receivers validates navigation-message content against an independent source or a cryptographic signature (civil GPS/GLONASS/BeiDou legacy messages carry none; Galileo OSNMA is not documented as supported on these consumer modules). A receiver that accepts a corrupted ephemeris set will compute an incorrect satellite position internally and therefore an incorrect receiver position even from otherwise-genuine-looking ranging measurements.

**Laboratory-safe procedure (software-level, no RF required).** Using a software GNSS data-injection approach (Technique 10) or a simulator capable of custom navigation-message content, broadcast/inject a scenario with deliberately altered ephemeris parameters (e.g., a modified orbital radius term) for one satellite while keeping all ranging-code timing nominal; log the resulting single-satellite pseudorange residual and overall position error, and confirm the error is attributable to the ephemeris change rather than a code-timing change by comparing against a Technique-1 trial with identical code timing but genuine ephemeris.

**Success criteria.** A measurable position error attributable solely to navigation-message content, demonstrating that ranging-code integrity alone is not a sufficient authenticity check.

## 18. Technique 10 — Software-Level GNSS Data Injection

**Principle.** Rather than attacking the RF front end at all, this technique targets the **data path** between the GNSS module and the consumer (flight controller or companion computer): injecting or modifying NMEA/UBX messages on the serial link itself (e.g., via a man-in-the-middle UART tap, a compromised companion-computer driver, or a malformed/crafted message sent to a misconfigured interface) **[Research-based framing: this is a data-integrity/cybersecurity attack adjacent to RF spoofing, not a radio-spectrum attack]**.

**Receiver interaction.** This technique does not require defeating the receiver's RF front end or tracking loops at all — it bypasses them, which means every RF-domain countermeasure in Section 6.A is irrelevant to it, and only data-path integrity measures (message checksums validated end-to-end, bus access control, physical security of the wiring harness, and plausibility/consistency checks applied to the *received* NMEA/UBX stream regardless of its true origin) are effective (Section 6.B).

**Laboratory-safe procedure.** On an isolated bench UART between the GNSS module and a test flight controller or companion computer, insert a serial pass-through (e.g., a microcontroller or SBC in the UART path) that forwards genuine traffic unmodified except for deliberately altering selected NMEA GGA latitude/longitude fields (with checksum recomputed so the message remains well-formed) at a controlled rate; observe whether the downstream consumer accepts the altered position without complaint.

**Limitations.** This is fundamentally a wired-access/cybersecurity scenario requiring physical or firmware-level access to the data path, not a radio-propagation attack; its laboratory reproduction is straightforward and low-risk compared to the RF techniques above, but it is equally important operationally because it requires no RF equipment at all.

**Success criteria.** Demonstrated acceptance of a checksum-valid but factually altered position by the downstream consumer, establishing the need for plausibility checking independent of message well-formedness (Section 6.B.1–6.B.3).

## 19. Summary Table — Techniques, Stage, Detectability

| # | Technique | Stage targeted | RF needed? | Discontinuity visible? | Primary realistic detector (Sec. 4) |
|---|---|---|---|---|---|
| 1 | Simplistic counterfeit generation | Acquisition | Yes (conducted) | Usually yes | Position/velocity jump; C/N0 step |
| 2 | Meaconing/replay | Acquisition/PVT | Yes (conducted) | Varies | Clock-bias anomaly; plausibility vs. known location |
| 3 | Carry-off | Tracking | Yes (conducted, coherent) | No (by design) | IMU cross-check; subtle C/N0/clock drift |
| 4 | Coherent vs non-coherent | Tracking | Yes (conducted) | No | Dual-antenna/CRPA only (beyond these receivers) |
| 5 | Multi-constellation | Acquisition/Tracking | Yes (conducted) | Depends on completeness | Cross-constellation comparison |
| 6 | Time/position targeted offset | PVT | Yes (conducted) | No (by design) | Separate time- and position-anomaly monitoring |
| 7 | Acquisition-stage | Acquisition | Yes (conducted) | No initial reference to compare | Fix-age gating; cold-start scrutiny |
| 8 | Tracking-stage (carry-off) | Tracking | Yes (conducted) | No | Same as Technique 3 |
| 9 | Navigation-message manipulation | PVT (via ephemeris) | Yes/software | Possibly | Residual/consistency checks; satellite-level analysis |
| 10 | Software-level data injection | Data path (post-receiver) | No | Possibly | Checksum + plausibility checks on consumed stream |

*Table 3.1 — Spoofing technique summary cross-referenced to detection mechanisms developed in Part V.*

## 20. Signal-Structure Background Needed to Understand Technique Feasibility

Before comparing techniques quantitatively, it is useful to make the GPS L1 C/A signal structure concrete, since several design choices in Sections 9–18 depend on it directly.

**L1 C/A code.** Each GPS satellite transmits a unique 1023-chip Gold code at a 1.023 Mchip/s chipping rate, repeating every 1 ms, modulated by binary phase-shift keying (BPSK) onto the L1 carrier at 1575.42 MHz, together with the 50 bps navigation message **[Verified — public standard, IS-GPS-200]**. The code's autocorrelation properties are what allow a receiver to separate one satellite's signal from another's and from noise using a matched-filter correlator; the same public structure is what allows a spoofer to generate a bit-correct replica, since generating a Gold code of known polynomial taps requires no secret information.

**Carrier-to-noise density and link budget.** At the Earth's surface, the nominal minimum received GPS L1 C/A power is specified at approximately −130 dBm **[Verified — public standard, IS-GPS-200 minimum received power specification]**, tens of decibels below the thermal noise floor in the signal's bandwidth; this is normally overcome only through the processing gain of code correlation. The practical consequence for spoofing is that an attacker's counterfeit signal does not need to be strong in an absolute sense — only strong enough, at the victim antenna, to win the correlation competition against the genuine signal of comparable or lower power. This is why even a very low-power, close-range or conducted (bench) counterfeit source can capture a receiver, and why this report's conducted-RF laboratory methodology (Part IV) is realistic and representative of the physical mechanism even though it does not reproduce a long-range over-the-air power budget.

**Code/Doppler search space.** Acquisition searches a two-dimensional space of code-phase (0–1022 chips) and Doppler frequency (typically ±5–10 kHz for a stationary or slow-moving receiver, wider for a dynamic platform); a spoofer must know, or sweep to find, the victim's approximate current code-phase/Doppler to achieve a *synchronised* capture (needed for Technique 3 carry-off) but does not need this for an *un-synchronised* capture (Technique 1), which only needs to be acquired first or strongest, not matched to the genuine signal's existing state.

## 21. Why GNSS Receivers Cannot "Just Check" the Signal Is Real

A recurring misconception is that a receiver could simply verify a signal's authenticity through signal processing alone. Three structural reasons this does not work with the signal types used by the NEO-M8N, SE100 and NEO-M6N are worth stating explicitly, since they explain why Section 6 relies on cross-domain checks (RF front-end, software, sensor fusion) rather than a purely receiver-internal fix:

1. **No cryptographic signature in the ranging code or legacy navigation message.** GPS L1 C/A, GLONASS L1OF, BeiDou B1I and legacy navigation message content (LNAV, D1/D2) were designed before civil signal authentication was standard practice; there is nothing in the bitstream a receiver can validate against a secret key **[Verified — public standard]**. Only Galileo's OSNMA, layered on the E1 civil signal, adds message-level authentication, and as noted in Part II, none of the three study receivers is documented to implement OSNMA validation.
2. **Signal "looking right" is necessary, not sufficient, to prove origin.** A correctly formed Gold code with a valid navigation message checksum tells the receiver only that the signal is *well-formed*, which is exactly what a competent spoofer also produces — well-formedness and authenticity are different properties, and only the latter matters for security.
3. **Single-antenna geometry cannot distinguish source direction.** A single patch/helical antenna with no array processing has no way to determine that multiple "satellites" are, in physical fact, arriving from the same terrestrial point — this is precisely the gap that CRPA/multi-antenna techniques (Section 6.A.5/6.A.7) exist to close, at a cost and complexity well beyond the three receivers studied here.

## 22. Documented and Publicly Reported Spoofing Incidents (Context, Not Instruction)

The following are included strictly as documented context establishing that these techniques are not hypothetical; none of the detail below is operational or instructional, and sources are public, already-published accounts.

- **University of Texas at Austin Radionavigation Laboratory demonstrations.** Humphreys and colleagues publicly demonstrated portable civil GPS spoofers capturing a receiver and, in a widely reported 2013 test, influencing the track of a yacht and separately a small UAV under controlled, authorised conditions, as peer-reviewed and conference-published research **[Research-based]**. These are the most frequently cited, methodologically documented academic demonstrations of carry-off-style spoofing and are the basis for Technique 3's description in this report.
- **Disputed military claims.** Public reporting has included claims that GNSS spoofing or a related navigation deception contributed to the 2011 loss of a US RQ-170 drone over Iran; these claims have been publicly disputed and are not independently verified in open peer-reviewed literature **[Theoretical/engineering reasoning — this is a disputed, not confirmed, incident, included only to note it exists in the public discourse; no technical reliance is placed on it anywhere else in this report]**.
- **Maritime AIS/GNSS spoofing reports.** Multiple maritime security researchers and news organisations have reported clusters of vessels with GNSS-derived positions apparently displaced to false locations (commonly discussed in relation to the Black Sea and parts of the Eastern Mediterranean in recent years), consistent in signature with wide-area spoofing or meaconing rather than vessel-specific attacks **[Research-based/press-reported; treated as context, not as a technically verified case study with primary RF evidence available to this report's authors]**.

These incidents collectively motivate Sections 4 and 6's emphasis on detection and sensor fusion as the practical, available response for a civil receiver operator, since none of the above incidents was prevented by the affected receiver's own design.
