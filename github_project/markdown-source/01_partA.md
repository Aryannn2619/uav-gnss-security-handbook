# Part I — Introduction and GNSS Fundamentals

## 1. Why This Report Exists

A UAV's autopilot trusts its GNSS receiver to report where the aircraft is, how fast it is moving, and what time it is. GNSS spoofing attacks that trust directly: an attacker transmits (or, for safe laboratory study, conducts into the receiver) signals that mimic genuine satellite signals closely enough that the receiver's tracking loops lock onto them and compute a plausible but false position, velocity or time solution. Unlike jamming, which denies navigation and is usually detected quickly through loss of fix, a competent spoofing attack can leave the receiver reporting a valid-looking 3-D fix throughout — only the location is wrong.

This matters specifically for low-cost standard-precision receivers such as the **u-blox NEO-M8N**, **u-blox NEO-M6N** and the **RadioLink SE100** because they are the de-facto navigation sensor on the overwhelming majority of hobbyist and small research UAVs, and because — as Section 2 shows in detail — their exposed diagnostic information is more limited than that of survey-grade or military receivers, which narrows the set of detection techniques that can actually be implemented against them.

## 2. GNSS Fundamentals Needed for Spoofing Analysis

### 2.1 How a Position Fix Is Formed

Each GNSS satellite broadcasts a ranging code and a navigation message on one or more carrier frequencies. A receiver correlates a locally generated replica of the code against the incoming signal; the code delay that produces a correlation peak gives the **pseudorange** — the apparent range to the satellite, including receiver clock bias and propagation errors **[Verified — public standard]**:

$$\rho_i = \lVert \mathbf{r} - \mathbf{r}_i \rVert + c(\delta t_r - \delta t_i) + I_i + T_i + \varepsilon_i$$

where $\mathbf{r}$ and $\mathbf{r}_i$ are receiver and satellite position, $c$ is the speed of light, $\delta t_r$ and $\delta t_i$ are receiver and satellite clock offsets, $I_i$ and $T_i$ are ionospheric and tropospheric delay, and $\varepsilon_i$ groups noise, multipath and modelling residuals. With four or more such measurements the receiver solves simultaneously for its three position coordinates and clock bias by least-squares or a Kalman filter. **Every spoofing technique in Section 3 works by corrupting one or more of the terms on the right-hand side of this equation, or by substituting a counterfeit correlation peak for the genuine one.**

### 2.2 Civil Signal Structure Is Public — the Root Cause of Spoofability

GPS L1 C/A, Galileo E1-B/C, GLONASS L1OF and BeiDou B1I ranging codes, modulation and navigation-message formats are published in open interface control documents (IS-GPS-200 for GPS; the Galileo OS SIS ICD; ICD-GLONASS; BeiDou ICD) **[Verified — public standard]**. Any party can therefore generate a bit-correct replica of a civil signal; the codes themselves carry no cryptographic authentication in the legacy civil signal set. This is the structural reason civil GNSS spoofing is possible at all, and no amount of receiver firmware cleverness changes it — only (a) signal-level authentication such as Galileo's Open Service Navigation Message Authentication (OSNMA), (b) cross-checking against independent non-GNSS references, or (c) RF-domain techniques such as controlled-reception-pattern antennas can address the root cause, and each has its own limitations discussed in Section 6.

### 2.3 Acquisition, Tracking and the Navigation Engine

A receiver's signal chain has three stages relevant to every spoofing technique in this report:

1. **Acquisition** — a two-dimensional search over code delay and Doppler frequency to find and lock onto a signal above a detection threshold.
2. **Tracking** — delay-lock loops (DLL) and phase/frequency-lock loops (PLL/FLL) that keep the local replica aligned with the incoming signal and continuously output pseudorange, carrier-phase and Doppler observables.
3. **Navigation solution (PVT engine)** — combines observables across all tracked satellites with decoded ephemeris/clock data to compute position, velocity and time, and formats the result as NMEA and/or UBX output.

An attack can target any of these three stages, and the stage determines both the attacker's required capability and the symptoms a defender should look for (Sections 3 and 4).

### 2.4 Constellations, Frequencies and Why They Matter to Resilience

GPS, GLONASS, Galileo and BeiDou are the four global constellations; India's NavIC (IRNSS) provides regional coverage **[Verified — public standard]**. A receiver that can track more than one constellation and more than one frequency band is intrinsically harder to spoof convincingly, because the attacker must counterfeit every tracked constellation/frequency combination coherently or risk producing a cross-constellation inconsistency that a defender can detect (Section 4.9–4.10). This is one of the central reasons multi-constellation, multi-frequency receiver choice is treated as a hardware-level protection measure in Section 6.

### 2.5 Accuracy, Precision, Integrity and Availability

- **Accuracy** — closeness of the reported position to truth.
- **Precision** — repeatability of the solution.
- **Integrity** — the receiver's ability to detect, in a timely way, that its own solution should not be trusted, and to flag it.
- **Availability / continuity** — the fraction of time service is usable, and the probability it remains available once started.

Standard-precision modules such as the NEO-M8N and SE100 report an *estimated* horizontal/vertical accuracy figure, not a certified protection level in the sense used by aviation RAIM/ARAIM standards **[Verified — vendor datasheet/manual, discussed further in Section 2]**. Treating a "3-D fix" flag or a low reported accuracy figure as proof of authenticity is the single most common and most dangerous design error this report aims to correct.

## 3. Report Scope, Method and Editorial Approach

This edition follows the five-stage research progression requested for this project: (1) understand the receiver-level vulnerability, (2) study the attack techniques and their safe laboratory reproduction, (3) detect the attack, (4) prevent and mitigate it, and (5) verify the protection experimentally. Material from the original 35-chapter report that does not bear on this progression — general RF-engineering background, non-GNSS communication-link protocols, broad electronic-warfare history, and jurisdiction-specific regulatory detail — has been condensed to short reference summaries (Appendix A–B) rather than full chapters, consistent with the requested approximately-100-page target.

Every experimental procedure in this report is restricted to **conducted RF (cabled, attenuated), shielded-enclosure, or pure software/simulation methods**. No procedure instructs transmission of deceptive GNSS signals over the air, and no procedure is directed at an operational aircraft or a live navigation system. Where a technique's real-world effect can only be fully characterised by live-sky RF testing, this report says so explicitly and limits itself to the safe partial reproduction available on the bench.
