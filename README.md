# Dylan Stechmann

Computational regenerative medicine, geroscience, robotics, and closed-loop habitat tooling.
These are personal hobby and learning projects, developed with substantial assistance from AI coding, search, and retrieval tools.

## Living Settlement Sim (3D Browser & Desktop Simulator)

**[Play Live in Your Browser (WebAssembly)](https://dylanstechmann.github.io/living-settlement-sim/)** · **[Source Repository (`living-settlement-sim`)](https://github.com/dylanstechmann/living-settlement-sim)**

An open-source, Fable-II-inspired 3D hidden underground Bell Labs–style research settlement and concealed surface parcel built in **Godot 4.7.2 + Jolt Physics** (100% client-side dual Multi-Threaded / Single-Threaded WebAssembly with automatic iPhone/iOS Safari fallback + native Linux/Windows/macOS builds):
- **1st / 3rd-Person Exploration & Parkour:** Walk, jump, climb ladders, mantle ledges, and explore the underground labs, hydroponic grow rooms, robot workshop, drone lab, bioprinting/regen wing, kitchen, and concealed surface yard.
- **Modular Humanoid Robots & Keyboard / Voice Toggles:** Command `Atlas-01` and `PocketPal-02` to follow you, report live lab & drone fabrication telemetry, swap modular parts in the workshop, recharge, and tend labs or recreation zones — defaulting to **Keyboard Only** with independent client-side **STT Mic** and **TTS Voice** toggles whenever you want voice interaction.
- **Deep Lab Benches, Multi-Day Weather & Surface Activities:** Operate Bioprinting, Regenerative Medicine (virtual-cell dry-run adapters), Artificial Womb failover/hysteresis, Diaper-Changing Machine prototype, and Kitchen consoles alongside 3-day Florida tropical storm & heatwave sequences, an Animal Training Pen (`Rover-01` & `Clover-02`), Jolt Soccer/Tennis Court, and Weightlifting Rack.
- **Tier-1 Blender/CAD PBR Assets & Pluggable MuJoCo 4.1.0 Soft-Contact Benches:** Includes 20 headless-Blender/CAD PBR `.glb` modules (`2.60 MiB` total) with baked vertex AO, 3-tier LOD switching (`Low`/`Medium`/`High`), and a live Tier-1/Tier-0 visual toggle, plus three MuJoCo `4.1.0` soft-contact focus benches (Bioprint Soft Gripper, Diaper M01 Soft Actuator, Drone R2 Fixture) running lazily inside a self-hosted Apache-2.0 `@mujoco/mujoco@4.1.0` WASM Web Worker in the browser (with an opt-in loopback Python sidecar and C++ GDExtension scaffold for desktop).
- **Closed-Loop Economy & Zero Safety Lockouts:** Fund satellite internet and hard-to-synthesize research consumables via remote freelance contracts or surface gigs while researching eternal-youth closed-loop milestones — with honest warning alerts and real simulated failure consequences rather than artificial player lockouts.

## Interactive Settlement-007 Portfolio & Virtual-Cell Explorer

**[Open the Live Interactive Playground](https://dylanstechmann.github.io/dylanstechmann/)** ([source `docs/index.html`](docs/index.html))

An offline-capable, zero-dependency explorer covering the 14-repository `settlement-007` wave (`checkpoint/settlement-007-2026-12-02`):
- **14-Repo Architecture Map** across habitat physics, robotics/aerial systems, virtual-cell/longevity/cosmetic labs, and STEM simulators.
- **Virtual-Cell Adapter & 36-Fixture Matrix** spanning 9 adapters (CellGemma, Arc State ST/SE, Arc Stack, Tahoe-x1, LUNA, C2S-Scale, OMTX, BioNeMo NIM) across regenerative/anti-aging, bioprinting, hair (`anagen`), iris (`iris-color-without-contacts`), and mouth/dental tracks.
- **Interactive Physics Trade Sliders** for deep-space >50% O₂ closure (`r_O2 = 1 / (2 - α)`), lunar/Martian hybrid fission storage, and rural Florida 3-day storm battery sizing.

*All simulations, virtual-cell dry-run fixtures, and trade models are synthetic/illustrative and agent-run pending manual owner review.*
