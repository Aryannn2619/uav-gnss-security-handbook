---
title: "UAV GNSS Spoofing: Vulnerability, Detection and Protection"
---





**Focused Technical Study of the u-blox NEO-M8N, RadioLink SE100 and u-blox NEO-M6N GNSS Receivers**

*Revised, condensed and technically expanded edition, restructured from the original 35-chapter UAV Communication, Navigation & Cybersecurity report to prioritise GNSS spoofing vulnerability, experimental demonstration, detection and protection.*

REPORT CATEGORY: Engineering Research Report
PREPARED FOR: Senior Research and Technical Management
PREPARED BY: [Insert author name]
ORGANISATION: [Insert organisation name]
DOCUMENT VERSION: 2.0 (Condensed and GNSS-Security-Focused Edition)
DATE OF ISSUE: 25 November 2026


```{=openxml}
<w:p><w:r><w:br w:type="page"/></w:r></w:p>
```

## Document Control and Evidence Note {-}

This edition supersedes the general UAV communication, navigation and cybersecurity report of the same project. At the requester's direction it has been condensed from approximately 194 pages/35 chapters to approximately 100 pages, with material unrelated to GNSS security removed or summarised, and with substantially expanded coverage of GNSS spoofing vulnerability, experimentation, detection and protection for the **u-blox NEO-M8N**, **RadioLink SE100** and **u-blox NEO-M6N** receivers.

Every technical claim in this report is labelled using one of the following tags so the reader can judge its evidentiary basis:

- **[Verified — vendor datasheet/manual]**: taken from the manufacturer's published documentation for the named part or revision.
- **[Verified — public standard]**: taken from a published GNSS interface control document, standard or government technical resource (e.g., GPS.gov, IS-GPS-200, Galileo OS SIS ICD).
- **[Research-based]**: drawn from peer-reviewed or widely cited GNSS security literature (IEEE, ION GNSS+/ITM, academic groups such as the University of Texas at Austin radionavigation laboratory).
- **[Theoretical/engineering reasoning]**: a conclusion derived from first principles or system engineering logic, not from a specific test reported in the literature.
- **[Not independently tested in this report]**: this report describes a procedure or expected result but does not itself present new flight logs, RF captures or bench-test datasets; no experiment was run during its preparation.

No claim in this report should be read as asserting that a receiver has been bench-tested by the authors unless explicitly marked otherwise. Figures are schematic. Firmware-dependent behaviour (exact UBX message fields, default output rates, jamming/spoofing-indicator availability) must be re-verified against the exact firmware version in hand before it is relied upon, because u-blox and RadioLink revise these details across firmware and hardware revisions.

**Residual-risk notice (binding on the whole report):** no combination of receiver hardware, software validation, sensor fusion or flight-controller logic described in this report eliminates GNSS spoofing risk. Every countermeasure in Sections 5–7 reduces either the probability of being deceived or the severity of the consequence; none provides guaranteed immunity. This qualification applies even where a section does not repeat it explicitly.


```{=openxml}
<w:p><w:r><w:br w:type="page"/></w:r></w:p>
```

## Abstract {-}

Civilian GNSS signals are unauthenticated, arrive at the receiver at power levels far below the thermal noise floor, and are structured from a public interface specification. These three properties are what make GNSS spoofing possible against any standard-precision receiver, including the u-blox NEO-M8N and NEO-M6N and the RadioLink SE100 module commonly fitted to small UAVs. This report develops an engineering-level understanding of that vulnerability and uses it to build a layered defence.

The report first characterises the three receivers' architecture, signal processing stages and the diagnostic information each actually exposes over NMEA and UBX, since the practicality of every later detection method depends on what the receiver can report. It then analyses ten GNSS spoofing technique families — from simplistic signal generation through meaconing, carry-off, coherent multi-channel spoofing and software-level data injection — explaining the mechanism, required equipment, expected effect on the navigation solution, and a laboratory-safe, conducted-RF or simulation-based procedure for demonstrating the underlying vulnerability without transmitting deceptive signals over the air. A detection chapter evaluates fourteen spoofing-indicator classes (C/N0 monitoring, geometry and clock-consistency checks, multi-constellation and multi-frequency comparison, RAIM-type integrity monitoring, and IMU-aided cross-checks) against what the NEO-M8N and SE100 can realistically support. A protection chapter covers hardware, software, sensor-fusion and flight-controller-level countermeasures, including the documented limitations of ArduPilot's EKF-based GPS glitch protection and the absence of equivalent logic in Betaflight/INAV. The report then specifies a practical GNSS Integrity Monitoring (GIM) application — architecture, algorithms, spoofing-probability scoring, and flight-controller interface — that a research team could implement on a companion computer paired with these receivers, and a twelve-experiment validation framework built from free and open-source tools (GPS-SDR-SIM-style simulated RF files, modified u-center/pyubx2 logging and a Raspberry Pi/Pixhawk bench rig) for testing it.

Consistent with responsible-disclosure and safety practice, the report does not provide instructions for transmitting deceptive GNSS signals over the air, defeating an operational aircraft's navigation, or interfering with any live navigation system; all RF procedures described are conducted (cabled, attenuated, shielded) or purely simulation-based.


```{=openxml}
<w:p><w:r><w:br w:type="page"/></w:r></w:p>
```
