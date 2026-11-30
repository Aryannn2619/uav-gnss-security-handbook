# Part VII — GNSS Integrity Monitoring (GIM) System Development

This part specifies a practical, buildable GNSS Integrity Monitoring application for the NEO-M8N and SE100, synthesising the detection techniques of Part V and the sensor-fusion protection of Part VI.C into a single running system. It is presented as an implementation methodology and architecture, not as a certified or flight-proven product; every threshold given is a starting point for bench tuning against the baseline experiments of Part IV, not a validated operational limit **[Not independently tested in this report]**.

## 42. System Architecture

The GIM runs on a companion computer (e.g., a Raspberry Pi or similar SBC) attached to the GNSS module's UART and, where available, PPS line, and to an IMU, with a one-way advisory link to the flight controller (MAVLink `GPS_INPUT`/custom status message or a simple discrete "GNSS trust" output) so the flight controller's own safety logic (Section 6.D) remains the final authority over flight-mode decisions.

```
+-------------------+      UART/UBX,NMEA     +--------------------------+
| GNSS Module       | ---------------------> | Companion Computer (GIM) |
| (NEO-M8N / SE100)  | <--- config/poll ----  |                          |
+-------------------+                        |  Acquisition/Parsing     |
         | PPS (if available)                |  Signal-Quality Monitor  |
         v                                    |  Satellite-Level Analysis|
+-------------------+                        |  Anomaly Detectors       |
| IMU                | ---- I2C/SPI -------->  |  Sensor Fusion (EKF)    |
+-------------------+                        |  Spoofing-Probability    |
                                               |  Estimator              |
                                               |  Alert Generator        |
                                               |  Data Logger            |
                                               |  Real-time Visualisation|
                                               +-----------+--------------+
                                                           |
                                                MAVLink advisory message
                                                           v
                                               +--------------------------+
                                               | Flight Controller        |
                                               | (final-authority failsafe|
                                               |  logic, Section 6.D)     |
                                               +--------------------------+
```
*Figure 7.1 — GIM system block diagram (textual).*

![Figure 7.1(b) — GIM system block diagram (illustrated)](figs/fig7_1.png)

## 43. Hardware Architecture

Minimum bill of materials: companion SBC (UART + I²C/SPI capable), the DUT GNSS module, a low-cost MEMS IMU, wiring per each device's datasheet power and signal requirements, and (optional but recommended) a dedicated status LED/buzzer driven by the SBC's GPIO for an immediate local alert independent of the flight-controller telemetry link. Electrical integration must preserve the existing GNSS-to-flight-controller UART connection unmodified (the GIM taps/mirrors it, e.g., via a UART splitter or by having the SBC sit between module and flight controller and forward validated/annotated messages) so that a GIM software fault cannot, by itself, remove GNSS data the flight controller would otherwise have received — a design choice intended to fail toward "flight controller sees the raw data it always saw, plus an optional advisory," not toward "flight controller sees nothing if the companion computer crashes."

## 44. Software Architecture

Recommended module decomposition (language-agnostic; a Python prototype using `pyubx2`/`pynmea2` plus a lightweight EKF library is a reasonable starting stack for bench work):

1. **Acquisition/Parsing** — serial read, UBX/NMEA frame parsing, checksum validation (Section 6.B.1).
2. **Signal-Quality Monitor** — per-satellite and aggregate C/N0 tracking, AGC monitoring where exposed (Sections 4.3, 6.A.4).
3. **Satellite-Level Analysis** — satellite count, constellation mix, geometry (DOP), optional almanac cross-check (Sections 4.2, 4.9).
4. **Anomaly Detectors** — the position/velocity-jump, clock-bias/drift, time-anomaly and simplified-RAIM checks of Part V, each implemented as an independent function returning a bounded anomaly score.
5. **Sensor Fusion (EKF)** — inertial propagation with GNSS measurement updates and innovation gating (Section 6.C.1).
6. **Spoofing-Probability Estimator** — combines detector outputs into a single bounded score (Section 45).
7. **Alert Generator** — maps the score and its trend to the three-state model of Section 6.D.5 and issues local (LED/buzzer) and remote (MAVLink advisory) alerts.
8. **Data Logger** — timestamped raw and derived data, for post-flight/post-test analysis and for the validation experiments of Part VIII.
9. **Real-Time Visualisation** — a simple local dashboard (e.g., a lightweight web UI or terminal display) showing current C/N0 per satellite, fix state, EKF innovation, and current spoofing-probability score, primarily for bench development and ground-station monitoring rather than in-flight use.
10. **Flight-Controller Interface** — the one-way advisory link described in Section 42.

## 45. Spoofing-Probability Estimation

Each detector $d_i$ from Section 44.4 produces a normalised anomaly score $s_i \in [0,1]$ (0 = fully nominal, 1 = maximally anomalous for that detector), computed, for example for the C/N0-uniformity detector, as:

$$s_{\text{CN0}} = \mathrm{clip}\!\left(\frac{\sigma_{\text{baseline}} - \sigma_{\text{current}}}{\sigma_{\text{baseline}}},\ 0,\ 1\right)$$

where $\sigma_{\text{current}}$ is the current cross-satellite C/N0 standard deviation and $\sigma_{\text{baseline}}$ is the Experiment B1-derived nominal value — an unusually *low* cross-satellite variance (signals unnaturally uniform) drives this score toward 1, consistent with Section 26's reasoning. Analogous normalisations apply to the EKF-innovation score $s_{\text{EKF}}$ (innovation magnitude relative to its filter-predicted covariance, i.e., a normalised innovation squared/Mahalanobis-distance-style statistic), the clock-drift score $s_{\text{clk}}$, and the cross-constellation disagreement score $s_{\text{xcon}}$.

A simple, explainable combined score uses a weighted sum with persistence (to avoid single-epoch false triggers, per Section 6.C.6):

$$P_{\text{spoof}}(t) = \mathrm{clip}\!\left(\sum_i w_i\, s_i(t),\ 0,\ 1\right), \qquad w_i \ge 0,\ \sum_i w_i = 1$$

with the **alert state** determined not by $P_{\text{spoof}}(t)$ alone but by its value sustained over a persistence window $\tau$ (e.g., $N$ consecutive epochs above threshold), to satisfy the "no single-epoch trip" requirement of Section 6.C.6:

$$\text{State} = \begin{cases} \text{Trusted} & \text{if } P_{\text{spoof}}(t') < \theta_1 \text{ for all } t' \in [t-\tau, t] \\ \text{Degraded} & \text{if } \theta_1 \le P_{\text{spoof}}(t') < \theta_2 \text{ sustained} \\ \text{Untrusted} & \text{if } P_{\text{spoof}}(t') \ge \theta_2 \text{ sustained} \end{cases}$$

**Threshold limitations.** $\theta_1$, $\theta_2$, $\tau$ and the weights $w_i$ are not universal constants; they must be tuned per airframe, antenna, and operating environment against the baseline (Experiment B1/B2) and spoofing (Experiments S1–S9) data from Part IV, and re-validated whenever hardware, firmware or antenna placement changes. This weighted-sum model is a transparent, explainable starting point, not a claim of statistically optimal detection; a more rigorous implementation could replace it with a formal sequential-probability-ratio or Bayesian fusion scheme as future work (Section 60).

## 46. Pseudocode

```
loop at fixed rate (e.g., 5-10 Hz, matched to receiver update rate):
    msg = read_next_message(gnss_serial)
    if not checksum_valid(msg):
        log_and_discard(msg); continue

    pvt = parse(msg)                      # position, velocity, time, fix type
    sat_info = parse_satellite_info(msg)  # per-satellite C/N0, az/el if available

    if not plausible(pvt, last_pvt, dt):  # Section 6.B.2-B.3 kinematic bounds
        s_jump = 1.0
    else:
        s_jump = 0.0

    s_cn0   = cn0_uniformity_score(sat_info, baseline)
    s_clk   = clock_drift_score(pvt.clock_bias, clock_history)
    s_xcon  = cross_constellation_score(sat_info)          # 0 if single-constellation receiver
    s_time  = time_anomaly_score(pvt.utc_time, external_time_ref)

    ekf.predict(imu.read())
    innovation = ekf.position_innovation(pvt.position)
    s_ekf = innovation_score(innovation, ekf.innovation_covariance)

    P_spoof = weighted_sum([s_jump, s_cn0, s_clk, s_xcon, s_time, s_ekf], weights)
    state   = update_state_machine(P_spoof, theta1, theta2, tau)

    if accept_measurement(state):         # Trusted or Degraded-with-caution
        ekf.update(pvt.position, pvt.velocity)
    else:
        ekf.propagate_inertial_only()     # bounded-duration fallback, Section 6.C.4

    log(timestamp, pvt, sat_info, scores=[s_jump,s_cn0,s_clk,s_xcon,s_time,s_ekf],
        P_spoof, state)

    send_advisory_to_flight_controller(state, P_spoof)
    update_local_display(state, P_spoof, sat_info)
    last_pvt = pvt
```

## 47. Distinguishing Detection, Mitigation and Prevention

Consistent with the master requirement to keep these conceptually separate:

- **Detection** is everything in Sections 44.2–44.6: recognising that the current GNSS solution is suspect.
- **Mitigation** is Section 44.5's EKF fallback to inertial-only propagation and Section 44.7's alert-driven flight-mode response (Section 6.D.5) — acting to limit harm *once* an attack is suspected, without necessarily having prevented the attack from being attempted.
- **Prevention**, in the strict sense, is limited to the hardware measures of Section 6.A that raise the attacker's required capability (e.g., requiring multi-constellation coherent spoofing instead of single-constellation) — the GIM application itself is fundamentally a detection-and-mitigation system, not a prevention system, and this report does not claim otherwise.

## 48. Implementation Methodology

Recommended build order, each stage validated against the relevant Part IV experiment before proceeding: (1) acquisition/parsing and logging only, validated against Experiment B1; (2) signal-quality and satellite-level detectors, validated against B2 and S1/S4; (3) EKF sensor fusion without gating (log innovation only), validated for nominal-flight innovation statistics; (4) innovation gating and the combined spoofing-probability estimator, validated against S3/S9; (5) flight-controller advisory interface and alerting, validated end-to-end against the full S1–S9 battery (Part VIII).

## 49. Testing and Validation Procedures

See Part VIII for the full validation framework; at minimum, before any flight or field use, the GIM must be shown (bench-only, per the safety requirements of Part IV) to (a) correctly classify all baseline experiments as Trusted, (b) correctly classify Experiments S1, S4 and S8 as Untrusted within a documented detection latency, and (c) correctly classify Experiment S3 (carry-off) at least as Degraded (full Untrusted classification of a well-executed carry-off is not guaranteed by this design, and the report must say so rather than overstate performance — see Section 50).

## 50. Known Limitations of This GIM Design

- A sufficiently slow, well-coherent carry-off (Technique 3) executed within the EKF's innovation-gate tolerance and below the persistence window $\tau$ may not trigger Untrusted classification; this is the single most important residual risk to document for any reader of this report.
- All thresholds require site/airframe-specific tuning; a GIM tuned on one airframe/antenna combination should not be assumed valid on another without re-running Part IV's baseline experiments.
- The design assumes IMU and GNSS timestamps can be aligned to better than the detection system's required resolution; poor time alignment degrades every sensor-fusion-based detector.
- This is a bench-developed architecture; no claim is made here that it has been flight-tested, consistent with the evidence labelling convention of Section 0.

## 51. EKF Formulation Underlying Section 6.C.1 and Section 45

To make the "innovation" concept of Sections 6.C.1 and 45 concrete, a minimal strapdown EKF formulation suitable for this bench-scale GIM is sketched here (a full aerospace-grade EKF derivation is outside this report's scope and is available in standard inertial-navigation references).

**State vector** (minimal horizontal-position/velocity form for illustration):
$$\mathbf{x} = \begin{bmatrix} p_n & p_e & v_n & v_e & b_{clk} \end{bmatrix}^T$$
where $p_n, p_e$ are north/east position, $v_n, v_e$ are north/east velocity, and $b_{clk}$ is a receiver clock-bias-rate nuisance state retained for the clock-drift detector of Section 32/42.

**Prediction (time update)** uses IMU-derived specific force/attitude to propagate $\mathbf{x}$ and its covariance $\mathbf{P}$ forward by $\Delta t$ using the standard discrete EKF prediction equations $\mathbf{x}_{k|k-1} = f(\mathbf{x}_{k-1}, \mathbf{u}_k)$, $\mathbf{P}_{k|k-1} = \mathbf{F}_k \mathbf{P}_{k-1}\mathbf{F}_k^T + \mathbf{Q}_k$, with $\mathbf{F}_k$ the Jacobian of the propagation model and $\mathbf{Q}_k$ the process-noise covariance (dominated by IMU noise/bias characteristics).

**Measurement update (GNSS fusion)** forms the innovation:
$$\mathbf{y}_k = \mathbf{z}_k - \mathbf{H}\mathbf{x}_{k|k-1}$$
where $\mathbf{z}_k$ is the GNSS-reported position/velocity measurement and $\mathbf{H}$ maps the state to the measurement space. The innovation covariance is:
$$\mathbf{S}_k = \mathbf{H}\mathbf{P}_{k|k-1}\mathbf{H}^T + \mathbf{R}_k$$
with $\mathbf{R}_k$ the GNSS measurement-noise covariance (which should itself be scaled by the receiver's reported accuracy estimate and current DOP, not held fixed). The normalised innovation squared statistic used for $s_{\text{ekf}}$ in Section 45 is:
$$d_k^2 = \mathbf{y}_k^T \mathbf{S}_k^{-1} \mathbf{y}_k$$
which, under nominal Gaussian assumptions, follows a chi-squared distribution with degrees of freedom equal to the measurement dimension; $d_k^2$ exceeding a chosen chi-squared threshold is the formal basis for the innovation-gating decision of Section 44/45's pseudocode (`innovation_score`), and is the same general mechanism ArduPilot's documented EKF GPS-glitch rejection (Section 6.D.2) is understood to use, though ArduPilot's exact gate parameters and implementation details are proprietary to its codebase and must be read from the ArduPilot source/documentation directly rather than assumed identical to this illustrative formulation.

**Gating decision.** If $d_k^2$ exceeds the threshold, the measurement update is rejected for this epoch (Section 46 pseudocode's `ekf.propagate_inertial_only()` branch) rather than being allowed to pull the state estimate toward a potentially spoofed value; the state covariance $\mathbf{P}$ grows during any such rejection period, which is the mathematical expression of the bounded "trust window" discussed throughout Section 6.C.4 — the longer measurements are rejected, the larger $\mathbf{P}$ grows, and the less confident the system should be in its own inertial-only estimate, which should itself feed back into the alerting logic (a prolonged rejection period should itself raise, not lower, the alert state, even if no single epoch's $d_k^2$ looks extreme).

## 52. Data Structures

A practical log-record schema for the GIM (one record per processed epoch), sufficient to support both real-time alerting and the post-hoc validation analysis of Part VIII:

| Field | Type | Description |
|---|---|---|
| `t_utc` | timestamp | GNSS-reported UTC time |
| `t_host` | timestamp | Companion-computer local clock at receipt |
| `fix_type` | enum | No fix / 2D / 3D / DGPS, as reported |
| `lat, lon, alt` | float | Reported position |
| `vel_n, vel_e, vel_d` | float | Reported velocity components |
| `num_sats` | int | Total tracked satellites |
| `sat_cn0[]` | float array | Per-satellite C/N0 |
| `constellation_mix` | dict | Satellite count per constellation |
| `hdop, vdop, pdop` | float | Reported DOP values |
| `clock_bias, clock_drift` | float | Receiver clock state, where exposed |
| `s_jump, s_cn0, s_clk, s_xcon, s_time, s_ekf` | float [0,1] | Section 45 per-detector scores |
| `P_spoof` | float [0,1] | Combined score |
| `state` | enum | Trusted / Degraded / Untrusted |
| `ekf_innovation, ekf_innovation_cov` | float | Raw EKF diagnostic values |

*Table 7.1 — GIM log-record schema.*

## 53. Algorithm Flowchart (Textual)

```
[Receive message] -> [Checksum valid?] --No--> [Discard, log error]
        |Yes
        v
[Parse PVT + satellite info]
        v
[Compute s_jump, s_cn0, s_clk, s_xcon, s_time]  (Part V detectors)
        v
[EKF predict from IMU] -> [Compute innovation d^2] -> [Compute s_ekf]
        v
[Combine into P_spoof, apply persistence window tau]
        v
[State = Trusted?] --Yes--> [EKF update with GNSS] -> [Log] -> [Advisory: Trusted]
        |No
        v
[State = Degraded?] --Yes--> [EKF update with inflated R, cautious] -> [Log] -> [Advisory: Degraded]
        |No (Untrusted)
        v
[EKF inertial-only propagation, reject GNSS update] -> [Log] -> [Advisory: Untrusted]
```
*Figure 7.2 — GIM per-epoch algorithm flowchart, textual form (see Figure 7.1 for the corresponding system block diagram).*
