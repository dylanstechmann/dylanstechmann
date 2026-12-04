# Dylan Stechmann

Computational regenerative medicine, geroscience, robotics, and closed-loop habitat tooling.
These are personal hobby and learning projects, developed with substantial assistance from AI coding, search, and retrieval tools.

## Living Settlement Sim (3D Browser & Desktop Simulator)

**[Play Live in Your Browser (WebAssembly)](https://dylanstechmann.github.io/living-settlement-sim/)** · **[Source Repository (`living-settlement-sim`)](https://github.com/dylanstechmann/living-settlement-sim)**

An open-source, Fable-II-inspired 3D hidden underground Bell Labs–style research settlement and concealed surface parcel built in **Godot 4.7.2 + Jolt Physics** (100% client-side dual Multi-Threaded / Single-Threaded WebAssembly with automatic iPhone/iOS Safari fallback + native Linux/Windows/macOS builds):
- **1st / 3rd-Person Exploration & Parkour:** Walk, jump, climb ladders, mantle ledges, and explore the underground labs, hydroponic grow rooms, robot workshop, drone lab, bioprinting/regen wing, kitchen, and concealed surface yard.
- **Modular Humanoid Robots, Keyboard-Only Default & Voice / AI Pipeline (`STT → LLM + Tools → TTS`):** Command `Atlas-01` and `PocketPal-02` to follow you, report live lab, ECLSS, MuJoCo, and drone-fab telemetry, swap modular parts in the workshop, recharge, and tend labs or recreation zones — defaulting to **Keyboard Only** (`Offline Deterministic`) with independent client-side **STT Mic** and **TTS Voice** toggles plus pluggable **Browser WebGPU AI** (lazy self-hosted worker, zero external calls) and **Local Loopback LLM** (`127.0.0.1` OpenAI/Ollama-compatible) providers.
- **Deep Lab Benches, Multi-Day Weather & Surface Activities:** Operate Bioprinting, Regenerative Medicine (virtual-cell dry-run adapters), Artificial Womb failover/hysteresis, Diaper-Changing Machine prototype, and Kitchen consoles alongside 3-day Florida tropical storm & heatwave sequences, an Animal Training Pen (`Rover-01` & `Clover-02`), Jolt Soccer/Tennis Court, and Weightlifting Rack.
- **Tier-1 PBR Textures, AI-Generated Hero GLBs, Blender/CAD Modules & Pluggable MuJoCo 4.1.0 Soft-Contact Benches:** Includes 7 seamless `1024x1024` WebP PBR surface texture sets (`21` mipmapped albedo/normal/roughness maps, `3.32 MiB`) across underground labs and all 4 biomes; 29 Tier-1 PBR `.glb` modules (`5.26 MiB` total) featuring 7 Tripo H3.1 (`fal.ai`) AI-generated, headless-Blender-normalized hero assets (`Researcher`, `Atlas-01`, `PocketPal-02`, `Rover-01`, `Clover-02`, `43 kWe` Fission Reactor Pod, and perimeter Florida Pines — with `512px` Color/ORM/NormalGL PBR maps, live emissive visor/beacon slots, 3-tier LOD switching, and baked vertex AO) alongside 22 Blender/CAD lab benches & airlock structures and a live Tier-1/Tier-0 visual toggle; an automated local-GPU AI-3D drop-in pipeline (`Hunyuan3D-2.1`/`Hunyuan3D-2`, `TRELLIS`, `Hi3DGen` + headless Blender normalizer/LOD/AO ingester); and three MuJoCo `4.1.0` soft-contact focus benches (Bioprint Soft Gripper, Diaper M01 Soft Actuator, Drone R2 Fixture) running lazily inside a self-hosted Apache-2.0 `@mujoco/mujoco@4.1.0` WASM Web Worker in the browser (with an opt-in loopback Python sidecar and C++ GDExtension scaffold for desktop).
- **Off-World Biome Scenarios & Closed-Loop ECLSS (`habitat-resource-sandbox`):** Switch live between **Earth Underground FL (`1.0g`)**, **Lunar South Pole (`0.17g`)**, **Martian Lava Tube (`0.38g`)**, and **Orbital Spin-Ring (`0.65g`)** with biome-specific gravity, pressurized surface airlocks, `43 kWe` fission + SCRAM Li-ion failover, `290 K` passive radiator sizing, and closed-form O₂ pyrolysis / PPA / Bosch solvers (`r_O2 = 1 / (2 - α)`).
- **Closed-Loop Economy & Zero Safety Lockouts:** Fund satellite internet and hard-to-synthesize research consumables via remote freelance contracts or surface gigs while researching eternal-youth closed-loop milestones — with honest warning alerts and real simulated failure consequences rather than artificial player lockouts.

## Interactive Settlement-007 Portfolio & Virtual-Cell Explorer

**[Open the Live Interactive Playground](https://dylanstechmann.github.io/dylanstechmann/)** ([source `docs/index.html`](docs/index.html))

An offline-capable, zero-dependency explorer covering the 14-repository `settlement-007` wave (`checkpoint/settlement-007-2026-12-02`):
- **14-Repo Architecture Map** across habitat physics, robotics/aerial systems, virtual-cell/longevity/cosmetic labs, and STEM simulators.
- **Virtual-Cell Adapter & 36-Fixture Matrix** spanning 9 adapters (CellGemma, Arc State ST/SE, Arc Stack, Tahoe-x1, LUNA, C2S-Scale, OMTX, BioNeMo NIM) across regenerative/anti-aging, bioprinting, hair (`anagen`), iris (`iris-color-without-contacts`), and mouth/dental tracks.
- **Interactive Physics Trade Sliders** for deep-space >50% O₂ closure (`r_O2 = 1 / (2 - α)`), lunar/Martian hybrid fission storage, and rural Florida 3-day storm battery sizing.

*All simulations, virtual-cell dry-run fixtures, and trade models are synthetic/illustrative and agent-run pending manual owner review.*
