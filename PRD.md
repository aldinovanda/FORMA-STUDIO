# PRD — FORMA Studio

**Product Requirements Document** | v1.0 | 1 Januari 2027  
**Product:** Local-first AI Creative Production Studio | **Status:** Draft for implementation  
Baseline: `FORMA_STUDIO_IMPLEMENTATION_PLAN_v1.1.md`. Companion: `AGENTS.md`, `spec.md`.

## 1. Executive summary

FORMA Studio adalah website lokal untuk mengubah satu atau beberapa foto produk menjadi editable 3D, studio render dan Photoshop mockup. AI sudah tersedia dalam aplikasi tanpa akun, API key atau instalasi AI terpisah. Pengguna bekerja melalui browser; launcher menangani native runtime, model, Blender dan local services. AI membantu memahami referensi, mengusulkan model dan mengoperasikan Blender melalui official Blender Lab MCP yang dibatasi. Produksi menggunakan script teruji agar hasil dapat diulang, diperiksa dan diedit.

**Product promise:** satu project dari foto sampai paket aset kreatif, dengan pemrosesan lokal dan kontrol desainer. Full Offline Edition dapat digunakan tanpa internet sejak pertama dibuka setelah instalasi dari paket lokal. Photoshop native adalah opsi eksternal berlisensi, bukan syarat fitur inti.

## 2. Problem statement

Desainer produk menghabiskan waktu membuat ulang bentuk kemasan, membersihkan background, mengatur UV, material, pencahayaan, kamera, mask dan layer mockup. AI image generators biasanya mengeluarkan raster tanpa struktur yang dapat diedit. Banyak image-to-3D cloud services bergantung pada upload file klien, biaya generasi dan mesh sulit dikoreksi. Tool lokal yang ada sering mengharuskan setup Python, GPU, model, Blender addon atau workflow manual.

FORMA mengurangi friksi tersebut dengan installer terintegrasi, workflow terpandu, output editable dan assistant lokal. Untuk produk terstruktur, parametric reconstruction lebih praktis daripada memaksa seluruh objek masuk ke AI mesh generatif.

## 3. Goals, non-goals and positioning

| Goal | Outcome |
|---|---|
| G1 Offline by design | Tidak ada egress tersembunyi, akun atau biaya API pada core |
| G2 Zero separate AI setup | Built-in model/runtime dan MCP otomatis siap pada Full Offline Edition |
| G3 Editable source | BLEND, GLB preview, parameter, UV, PNG dan layered PSD + recipe |
| G4 Assisted reconstruction | Single/multiple photos, per-view QC, scale anchor, manual correction |
| G5 AI-controlled Blender | Official MCP basic inspect/edit/commit di MVP, aman dan versioned |
| G6 Repeatable production | Preset studio, job queue, provenance, revision dan batch di P1 |

Non-goals MVP: CAD/manufacturing accuracy, universal object reconstruction, complete Blender/Photoshop clone di browser, cloud collaboration, AI image generation umum, animation suite, native Smart Object untuk semua permukaan, dense photogrammetry di semua hardware, akses file seluruh komputer tanpa izin, dan model generatif berat sebagai dependency wajib. Tidak menjanjikan perfect reconstruction dari sisi yang tidak terlihat.

Positioning: **offline packaging & mockup studio**, berkembang ke general product reconstruction setelah engine scan/generative dan resource gates lulus. Bukan SaaS yang mengharuskan upload desain ke cloud.

## 4. Target audience and jobs to be done

| Persona | Job to be done | Pain point | Outcome |
|---|---|---|---|
| Packaging designer (utama) | Ubah referensi botol/box/can menjadi mockup | Modeling dan UV memakan waktu | Editable model dengan label dan render |
| Branding agency | Buat presentasi visual beberapa desain | Revisi dan aset klien tersebar | Reusable scene/recipe, versi terstruktur |
| Mockup creator | Produksi template untuk digunakan ulang | Layer/warp manual | Layered PSD; native Smart Object pada fixture P1 |
| 3D product artist | Mempercepat produksi dasar | Scene setup repetitif | AI Blender edits + deterministic pipeline |
| UMKM/e-commerce | Visual produk dengan setup sederhana | Tidak familiar Blender | Guided capture, presets, PNG |

Primary market awal: packaging designer dan branding agency yang memakai Mac Apple Silicon. Hardware/OS minimum belum dikunci; 16 GB adalah kandidat target pengujian, bukan jaminan. Gunakan onboarding diagnostics dan profil lite, bukan hard requirement tanpa hasil benchmark. Windows/Linux NVIDIA fase lanjutan.

## 5. User journeys

### J1 — First run offline

User membuka DMG/app dari media lokal; launcher memverifikasi runtime dan model, menjalankan backend dan membuka browser. Diagnostics menunjukkan AI, Blender headless, official MCP dan PSD ready/unavailable sesuai hasil aktual. User memilih workspace, tanpa Terminal atau instalasi runtime terpisah. Photoshop tidak diminta kecuali user memilih fitur native. Jika integrity check gagal, tampilkan repair/import pack yang jelas, tanpa unduhan tersembunyi.

### J2 — Multi-photo packaging reconstruction

New Project → import 1–12 guided reference views → AI menganalisis kategori, view dan bentuk → user mengoreksi mask/view serta mengisi dimensi aktual bila ada → pilih Auto/Parametric/Hybrid/AI Blender MCP → preview plan → generate → browser 3D → compare silhouette → edit parameter atau chat → commit revision. User dapat melihat ukuran estimated, unknown surfaces dan quality warnings. BLEND merupakan master editable; GLB adalah preview/export.

### J3 — AI Blender edit

User memilih model, mengetik “buat tutup lebih pendek dan warna matte”. Assistant memberi rencana typed dengan objek dan perubahan; user menyetujui live edit; FORMA memeriksa session/revision, checkpoint, memanggil official Blender MCP melalui gateway, memvalidasi hasil dan refresh preview. Jika MCP disconnect, tampilkan status dan pemulihan; headless deterministic route tetap tersedia. Jangan menyembunyikan fallback.

### J4 — Render to mockup

User import artwork asli → tempatkan di UV slot → pilih scene, material, camera dan lighting → render preview → final PNG/EXR passes → generate layered PSD + recipe + preview. Pada P1 native-supported template, user dapat memilih embedded Smart Object via Photoshop/validated writer. Bila unsupported, output berlabel layered PSD dan edit artwork melalui FORMA + rerender. Jangan menjanjikan native replacement jika gagal.

### J5 — Scan / batch (P1)

Scan: upload 30–100+ foto overlap sebagai panduan, review QC → SfM/dense/texture jika tersedia → cleanup/scale → studio. Bila dense engine unavailable, jelaskan hasil sparse atau rekomendasikan metode lain. Batch: pilih desain × kamera × template, review jumlah output dan disk, jalankan queue, retry failed items, export manifest. Foto bebas atau karakter generatif P2 dengan hardware/license gate.

## 6. Functional requirements and acceptance criteria

P0 wajib MVP; P1 production extension; P2 advanced. F-ID sama dengan feature matrix implementation plan. Proof of concept untuk Smart Object dan scan wajib di Phase 0 meskipun shipping P1.

| ID | Priority | Requirement / user value | Acceptance criteria (user-visible) |
|---|---|---|---|
| F01 / FR-01 | P0 | Single installer + local AI | Fresh supported machine, offline, tanpa runtime terpisah; chat + image analysis berjalan; diagnostics jujur |
| F02 / FR-02 | P0 | Project library | Create, rename, archive, search, thumbnail, reopen, backup/export; original immutable; project tidak bercampur |
| F03 / FR-03 | P0 | Single/multi-photo intake | Upload 1–12 guided photos; assign front/back/left/right/top/detail/unknown, replace/remove view, QC warnings; mode scan separate |
| F04 / FR-04 | P0 | AI vision & chat | Analisis kategori/view/material/uncertainty, rekomendasi mode, manual override, streaming/stop; tidak menjalankan plan invalid |
| F05 / FR-05 | P0 | Parametric & assisted hybrid | Box/can/bottle/jar/tube; geometry editable, semantic parts, scale/UV; 5 presets × 3 sizes pass fixtures |
| F06 / FR-06 | P0 | Browser 3D editor | Orbit/pan/zoom, wireframe, selected part, dimensions, material, label, undo/redo via revisions, export GLB/BLEND |
| F07 / FR-07 | P0 | Studio render | Preset camera/lighting/background, preview and final, PNG alpha + EXR passes, cancel, output validation |
| F08 / FR-08 | P0 | Layered PSD | Named layers/masks, composite + recipe + preview; PSD opens without repair on target fixture; design replace via app |
| F09 / FR-09 | P1 gate | Native Smart Object | Embedded artwork, supported transforms survive replace/save/reopen/move in target Photoshop; unsupported types disabled |
| F10 / FR-10 | P1 | Multi-photo scan | Actual registered cameras, dense mesh + texture on fixture, QC, known-scale input, no sparse-as-mesh mislabel |
| F11 / FR-11 | P0 basic / P1 advanced | Official Blender Lab MCP | Bundled official provider, managed profile, offline inspect/approved edit/commit + GLB refresh; recovery and isolation tested |
| F12 / FR-12 | P1 | Photoshop UXP bridge | User pairing/revoke, inspect template, replace supported artwork, save copy, busy/disconnect recovery |
| F13 / FR-13 | P1 | Blank photo to mockup | Plane mask + four-corner warp, manual corrections, reusable recipe; curved surface limits visible |
| F14 / FR-14 | P1 | Batch mockup | 3 artworks × 4 cameras = 12 outputs/format, partial failure report and retry failed subset |
| F15 / FR-15 | P2 | Single-image generative | Compatible licensed local model pack, real output, speculative geometry warning |
| F16 / FR-16 | P2 | True multi-view generative | Model consumes real multiple views, role validation and license/hardware gate |
| F17 / FR-17 | P2 | Workflow builder | Typed DAG, no cycles, presets, cache, run per node and resume |
| F18 / FR-18 | P2 | Advanced production | Pouch cloth, complex glass, animation, supported per fixture; no blanket fidelity claim |

Clarification: Phase 4 may develop planar/batch foundations in P0 code, but user-facing full blank-photo workflow and batch are P1. P0 demo may produce several camera renders; this is not the full batch matrix feature.

### 6.1 Required behavior by module

**Capture and analysis:** preserve originals, mask editing, duplicate/blur checks, missing angles advisory; view roles user-editable; dimensions have user_measurement/estimated/relative provenance. Explain engine choice and allow override only for available compatible engines.

**3D creation:** choose supported preset, fit visible silhouette from reference views, user corrections for body/cap/label, parameter validation, compare with reference. 1 photo useful but uncertainty higher; 5–8 guided views recommended when available, not guarantee. Dense scan needs adequate texture and overlap. Reflective/transparent objects favor assisted modeling.

**Assistant:** Indonesian and English text, selected image inputs, project-scoped context, action preview, approval for live mutations, revision history, tool timeline, warnings, stop generation. No shell/raw code or unsanctioned filesystem/network. Read-only inspection scoped; every executable plan validated.

**Mockup:** baseline 3D render-to-PSD. Artwork retains actual design, mask/UV and recipe. Distinguish layered PSD, native Smart Object PSD and flat PNG at export. If lighting/reflection depends on new artwork, require rerender rather than misleading Photoshop-only update.

**Projects and jobs:** recent gallery, search, job progress stages, cancel/retry, explicit unavailable/blocked reasons, reopen after crash, exports manifest and local path. Deletion/destructive actions require confirmation and original handling per spec.

## 7. Information architecture / UX

Desktop-first minimalist creative workspace: neutral dark/light, left navigation, center canvas, right inspector/AI, bottom job status. Mobile project gallery can be secondary; no remote LAN access by default. Proposed editor min width 1024 px; keyboard and accessible labels.

| Screen | Main controls | Key empty/error state |
|---|---|---|
| Dashboard `/` | New Project, gallery, engine status | Demo project/first-run readiness |
| Project overview | Assets, versions, exports, jobs | Recover interrupted project |
| Capture | Drag/drop, roles, mask, scale | Missing/poor photos, unsupported media |
| Reconstruct | Auto/parametric/hybrid/MCP; gated scan/AI | Unavailable engine reason/fallback |
| Model | 3D viewport, object tree, dimensions/material/UV | GLB failure, stale revision |
| Blender | Managed connection, plan approval, tool timeline | Disconnected/security blocked |
| Studio | Camera/lighting/preset/render | Render canceled/failed, disk warning |
| Mockup | Artwork, layer preview, fidelity choice | Native not available; layered option |
| Batch (P1) | Matrix, naming, queue/retry | Partial results manifest |
| Library | Local presets/assets/templates | No assets, invalid license/import |
| Jobs | Stage, logs, cancel, retry | Blocked prerequisite |
| Settings | Diagnostics, model packs, privacy, workspace | Repair/install from local pack |

Use visible state names, not fabricated progress. Assistant panel available on project routes. Show estimated vs measured dimensions, source views, engine/provenance and quality report. Destructive or costly operations show clear scope, resource estimate (if known), cancel affordance and expected outputs.

## 8. Non-functional requirements and success metrics

These are **proposed release targets**, not measured results. Benchmark Phase 0 on actual target Mac; adjust via ADR/PRD review, not silently.

| ID | Metric / requirement | Target / method |
|---|---|---|
| NFR-01 | Offline core | 100% required P0 workflow from clean install with all egress denied; no unexpected DNS/HTTP |
| NFR-02 | AI setup | 0 separate runtime/model/MCP installs in Full Offline Edition |
| NFR-03 | Executable plans | 100% schema/scope/permission validated; invalid plans never mutate |
| NFR-04 | AI quality | ≥90% category accuracy on defined in-scope fixture; abstain supported |
| NFR-05 | Guided model accuracy | Target median silhouette IoU ≥0.90 on controlled orthographic matte fixtures; report per-view metrics |
| NFR-06 | PSD fidelity | All supported core fixtures parse/open without repair; planar composite SSIM target ≥0.98 vs reference |
| NFR-07 | Recovery | No original loss or partial artifact publication on cancel/crash/restart test |
| NFR-08 | Security | No successful unauthorized path/session/raw code/direct MCP access in required suites |
| NFR-09 | Accessibility | Keyboard operation, focus, contrast, labels, reduced motion for core screens |
| NFR-10 | Performance | Baseline time/RAM/disk for first launch, chat, model, preview, render, PSD on real devices; ship tested limits; no invented timings |
| NFR-11 | Distribution | Signed/notarized macOS candidate, verified checksums, license inventory and SBOM |

Business validation after prototype (opt-in user research, not automatic telemetry): time to first usable mockup, number of manual corrections, completion rate, export fidelity, satisfaction with offline setup, and time saved against manual workflow. Record actual observations before setting conversion/retention KPIs. Pricing/monetization unspecified; no recurring API charge is a product constraint, not a promise that the app is free.

## 9. Release roadmap and gates

| Phase | Deliverable | Exit gate |
|---|---|---|
| 0 | Real spikes: AI, headless Blender, official MCP, PSD, scan | Evidence + ADRs, license/hardware/security feasibility |
| 1 | Launcher, projects, storage, queue, UI | Persistence, recovery, authenticated loopback |
| 2 | Built-in AI, capture, QC | Offline inference, schema tests, manual corrections |
| 3 | Parametric, UV, studio, MCP | Editable model, real MCP inspect/edit/commit, valid preview/render |
| 4 | Layered PSD and recipe | Independent parse + actual Photoshop fixture open; native gate separate |
| 5 | Full Offline MVP | Clean machine end-to-end, security, signed installer, documentation |
| 6 | P1 scan, native UXP, batch, advanced MCP | Actual dense output/native round-trip/batch tests |
| 7 | P2 generative, workflows, animation, other OS | Approved pack licenses, hardware and quality gates |

MVP demo: install offline → analyze 3–6 bottle photos → set height → generate model → approved MCP edit → apply label → render three views → layered PSD + recipe → restart and reopen → cancel/retry a job without corrupting project. If any P0 gate fails, mark candidate not release-ready. Time estimates must be recalculated after Phase 0.

## 10. Risks, dependencies and open decisions

| Risk | Product response |
|---|---|
| Mac generative 3D unsupported or memory-heavy | P0 procedural/hybrid; compatible optional pack only |
| Official MCP upstream experimental or unsafe transport | Pin/audit; enforce gateway and isolation; headless fallback; P0 release blocked until safe MCP works |
| Complex curved PSD cannot retain native Smart Object transform | Layered PSD + recipe; native feature only on verified templates |
| Missing photo sides or bad lighting | Capture guidance, uncertainty, manual corrections |
| Installer size/model licensing | Full offline plus optional compact; verify disk and redistribution |
| Adobe proprietary dependency | Optional licensed Photoshop pairing; no bundled host |
| GPL/AGPL/custom license | Legal review, source notices, alternatives before distribution |

Open decisions: target Mac chip/RAM/OS, actual product name, commercial license/distribution model, supported Photoshop versions, desired scan quality, installer size tolerance, preferred design presets, team/budget. Defaults selected from previous implementation plan: Apple Silicon first, single-user localhost, no cloud, P0 packaging-first, official Blender Lab MCP, built-in local AI, layered PSD baseline. These are planning assumptions, not user hardware confirmation or tested capability.

## 11. Reference and sign-off

Implementation plan v1.1 §1–20 supplies detailed engineering rationale and upstream research. Official Blender Lab links: https://www.blender.org/lab/mcp-server/ and https://projects.blender.org/lab/blender_mcp. The prior research is not a new upstream source audit. Product owner approves scope; engineering signs off real-engine evidence; QA signs off offline/security/recovery; license review approves redistributable components. All sign-offs pending until implementation.
