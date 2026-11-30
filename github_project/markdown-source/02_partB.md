# Part II — Receiver Architecture: NEO-M8N, RadioLink SE100 and NEO-M6N

This part is the primary research priority of this report: it establishes, for each receiver, exactly what it tracks, what it outputs, and — critically — what it does *not* expose, because the gap between "what the receiver measures internally" and "what it reports over the interface" is what bounds every detection technique discussed in Section 4.

![Figure 2.1 — Generic GNSS receiver signal chain](figs/fig2_1.png)

## 4. u-blox NEO-M8N

**Architecture and constellations.** The NEO-M8N belongs to the u-blox M8 concurrent GNSS receiver generation. u-blox's M8 documentation describes concurrent reception of up to three GNSS systems (e.g., GPS/GLONASS/Galileo or GPS/GLONASS/BeiDou, configuration-dependent) on a single L1-band RF front end, with update rates up to 10 Hz for some configurations and a 72-channel tracking engine **[Verified — vendor datasheet/manual]**. It is a **single-frequency (L1-only)** receiver: it has no L2/L5/E5 front end, so it cannot form an ionosphere-free dual-frequency combination and cannot exploit the multi-frequency consistency check described in Section 4.10 **[Verified — vendor datasheet/manual]**.

**Signal processing stages.** Acquisition and tracking follow the generic model of Section 2.3: an RF front end down-converts and digitises the L1 band signal, a bank of correlators performs code/Doppler search and then DLL/PLL tracking per channel, and an ARM-based baseband processor runs the navigation Kalman filter and formats output. u-blox does not publish correlator-level implementation detail (this is proprietary), so statements about internal correlator spacing, multipath-rejection techniques or specific anti-spoofing correlator logic in the M8 generation are **[Theoretical/engineering reasoning]** unless a specific public datasheet statement is cited.

**Interfaces and data handling.** The module supports UART, USB, SPI and DDC (I²C) host interfaces and both the proprietary **UBX** binary protocol and **NMEA 0183** text sentences; UBX provides substantially more diagnostic granularity (e.g., per-satellite C/N0 in `UBX-NAV-SAT`, DOP values in `UBX-NAV-DOP`, and receiver status in `UBX-NAV-STATUS`/`UBX-NAV-PVT`) than the NMEA sentence set, which is limited mainly to GGA/RMC/GSA/GSV/VTG **[Verified — vendor datasheet/manual]**.

**Integrity and anti-spoofing capability.** Entry-level M8 modules such as the NEO-M8N do **not** implement u-blox's higher-tier "Spoofing Detection" and "Jamming/Interference Indicator" features that are documented for certain M8 variants used in timing and professional products; where an interference indicator is present at all on consumer M8 boards it is typically a basic front-end AGC/jamming flag rather than a spoofing-specific flag, and this must be confirmed against the exact ordering code and firmware in hand rather than assumed **[Verified — vendor datasheet/manual, receiver-specific; treat as absent unless confirmed present]**. There is no RAIM-type fault-detection-and-exclusion (FDE) algorithm running on the module itself.

**Practical implication.** Because the NEO-M8N exposes per-satellite C/N0, pseudorange-derived DOP, and (via UBX-NAV-PVT) position/velocity/accuracy estimates and time, but not raw carrier-phase-quality metrics, dual-frequency data, or a built-in spoofing flag, any spoofing-detection scheme built around this receiver must be implemented **external to the module**, in a companion computer or flight-controller firmware that consumes its UBX/NMEA stream (Sections 4 and 7).

## 5. RadioLink SE100

RadioLink markets the SE100 as a compass-and-GNSS combination module for the multirotor/FPV market. Published manufacturer material describes it as **u-blox M10-based** (not M8-based — this is a common point of confusion given the "u-blox-based" framing in project briefs, and the distinction matters because the M10 and M8 generations differ in receiver-engine design, power profile and constellation-combination logic) **[Verified — vendor datasheet/manual; cross-check exact revision before relying on this]**. Its documented capability set:

- GNSS: concurrent GPS (L1 C/A), Galileo (E1), GLONASS (L1OF) and BeiDou (B1I) reception, single L1-band front end (standard-precision, single-frequency) **[Verified — vendor datasheet/manual]**.
- Default output protocol: NMEA 0183 over UART **[Verified — vendor datasheet/manual]**.
- Integrated 3-axis compass (magnetometer) on an I²C bus separate from the GNSS data path **[Verified — vendor datasheet/manual]**.
- Published update rate and baud-rate figures vary between product-page and manual revisions; treat them as configuration- and firmware-revision-dependent rather than fixed **[Verified — vendor datasheet/manual, revision-dependent]**.

**Diagnostic exposure.** Because the SE100's default and commonly used protocol is NMEA rather than the richer UBX binary set, a flight controller or companion computer talking to it in its default configuration typically has access only to GGA/RMC/GSA/GSV/VTG-level information (fix type, HDOP/VDOP/PDOP, satellite count, per-satellite C/N0 from GSV, course/speed). If the underlying M10 silicon's richer UBX interface is exposed and enabled on a given SE100 hardware revision, more detailed `UBX-NAV-*` messages may be obtainable, but this must be verified on the bench against the specific unit — it should not be assumed present from the chipset family alone **[Theoretical/engineering reasoning, pending hardware verification]**.

**Compass coupling as an attack and fault surface.** Because the SE100 packages a magnetometer with the GNSS engine, physical placement near motors, power wiring or ferrous structure can degrade heading independently of GNSS integrity; a naive sensor-fusion design that conflates "GNSS module health" with "heading health" can be misled by a magnetic disturbance that has nothing to do with GNSS spoofing, or can mask a genuine GNSS spoofing event behind an unrelated compass fault alarm. Section 6.C treats this coupling explicitly.

## 6. u-blox NEO-M6N

The NEO-M6N is the earliest of the three devices, from u-blox's 6-series. It is materially more limited than the M8/M10 generation: GPS-only (no concurrent GLONASS/Galileo/BeiDou reception in the standard NEO-6 configuration), lower maximum update rate, and an older UBX protocol version with a smaller diagnostic message set **[Verified — vendor datasheet/manual]**. Its inclusion in this report is for **comparative analysis**: it represents the lower bound of receiver capability still commonly found in legacy and clone hobby boards, and it illustrates how constellation count alone changes spoofing difficulty and detection feasibility — a single-constellation receiver has no cross-constellation consistency check available at all (Section 4.9), making it strictly easier to spoof convincingly than a multi-constellation M8/M10 device, all else equal **[Theoretical/engineering reasoning]**. Buyers should also be aware that NEO-6-labelled boards sold through hobbyist channels are frequently unlicensed clones with uncertain firmware provenance, antenna quality and backup-supply design; this report's statements apply to genuine u-blox hardware running stock firmware, not to unverified clones.

## 7. Comparative Summary

| Characteristic | NEO-M6N | NEO-M8N | SE100 (M10-based) |
|---|---|---|---|
| Constellations (concurrent) | GPS only | Up to 3 of GPS/GLONASS/Galileo/BeiDou | GPS/Galileo/GLONASS/BeiDou |
| Frequency bands | L1 only | L1 only | L1 only |
| Max update rate | Up to 5 Hz (config-dependent) | Up to 10 Hz (config-dependent) | Variant-dependent; verify on bench |
| Default protocol | NMEA / older UBX | NMEA + UBX | NMEA (UBX access hardware-dependent) |
| Per-satellite C/N0 exposed | Limited (older UBX/NMEA GSV) | Yes (UBX-NAV-SAT, NMEA GSV) | Via NMEA GSV; UBX richer if enabled |
| Vendor spoofing-indicator flag | Not present | Not present on consumer M8 (verify) | Not documented on public SE100 material |
| Cross-constellation check possible | No | Yes | Yes |
| Dual-frequency check possible | No | No | No |
| Integrated magnetometer | No (module-dependent) | No (module-dependent) | Yes (on-board) |

*Table 2.1 — Comparative receiver characteristics relevant to spoofing vulnerability and detection feasibility. Figures are drawn from published vendor material as cited in Sections 4–6; always confirm against the exact part/firmware revision before use in a safety-relevant design.*

## 8. Stage-by-Stage Vulnerability Summary (All Three Receivers)

| Processing stage | What an attacker can influence | Why these receivers cannot resist it unaided |
|---|---|---|
| Acquisition | Capture the correlator onto a counterfeit code/Doppler pair before or instead of the genuine signal | No authentication at acquisition; detection threshold logic cannot distinguish a well-formed counterfeit from a genuine weak signal |
| Tracking | Drag code/carrier tracking loops away from truth once locked (carry-off) | DLL/PLL loops are designed to follow the strongest coherent correlation peak; they have no notion of "this correlation peak is fraudulent" |
| Navigation message | Inject false ephemeris, clock or almanac data | Legacy civil navigation messages (GPS LNAV, GLONASS, BeiDou D1/D2) carry no cryptographic signature; only Galileo OSNMA offers message authentication, and none of these three receivers is documented to validate OSNMA |
| PVT/output | None directly — but a successful upstream attack is reported by the PVT engine as a normal, high-confidence fix | None of the three receivers runs a spoofing-specific integrity check on its own output; this is why external detection (Section 4) and sensor fusion (Section 6.C) are mandatory, not optional |

*Table 2.2 — Stage-by-stage summary used as the organising structure for Section 3.*
